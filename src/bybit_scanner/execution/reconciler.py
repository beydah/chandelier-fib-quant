"""Background and on-demand order/position reconciliation service."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime, timezone
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core.events import get_event_bus
from bybit_scanner.execution.ccxt_router import MultiExchangeOrderRouter, get_execution_router
from bybit_scanner.execution.paper_ledger import build_position_key, resolve_order_side
from bybit_scanner.execution.profiles import normalize_compact_symbol, resolve_exchange_profile
from bybit_scanner.execution.risk_guard import resolve_risk_config

logger = logging.getLogger("bybit_scanner.execution.reconciler")

MIN_RECONCILIATION_INTERVAL_SECONDS = 5.0
DEFAULT_RECONCILIATION_INTERVAL_SECONDS = 30.0

_ACTIVE_ORDER_STATUSES = frozenset({"open", "submitted", "new", "partially_filled", "pending"})
_FILLED_ORDER_STATUSES = frozenset({"filled", "closed"})
_CANCELED_ORDER_STATUSES = frozenset({"canceled", "cancelled", "expired", "rejected"})


def resolve_reconciliation_interval(interval_seconds: Optional[float] = None) -> float:
    """Resolve the reconciliation interval from argument or env, clamped to >= 5.0s."""
    if interval_seconds is not None:
        return max(MIN_RECONCILIATION_INTERVAL_SECONDS, float(interval_seconds))

    raw_env = os.getenv("BYBIT_RECONCILIATION_INTERVAL_SECONDS")
    if raw_env is not None and raw_env.strip():
        try:
            return max(MIN_RECONCILIATION_INTERVAL_SECONDS, float(raw_env.strip()))
        except ValueError:
            logger.warning(
                "Invalid BYBIT_RECONCILIATION_INTERVAL_SECONDS=%r; falling back to %.1fs",
                raw_env,
                DEFAULT_RECONCILIATION_INTERVAL_SECONDS,
            )
    return DEFAULT_RECONCILIATION_INTERVAL_SECONDS


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _extract_remote_order_ids(order: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    ex_id = order.get("id") or order.get("order_id") or order.get("exchange_order_id")
    cid = order.get("clientOrderId") or order.get("client_order_id")
    return (
        str(ex_id) if ex_id is not None and str(ex_id).strip() else None,
        str(cid) if cid is not None and str(cid).strip() else None,
    )


def _extract_remote_order_symbol(order: Dict[str, Any]) -> Optional[str]:
    raw = order.get("symbol") or (order.get("info") or {}).get("symbol")
    if not raw:
        return None
    try:
        return normalize_compact_symbol(str(raw))
    except ValueError:
        return str(raw).strip().upper() or None


def _extract_remote_position(
    raw_pos: Dict[str, Any],
    *,
    exchange: str,
    market_type: str,
) -> Optional[Dict[str, Any]]:
    """Normalize a CCXT or mock remote position dict into canonical form."""
    raw_sym = raw_pos.get("symbol") or (raw_pos.get("info") or {}).get("symbol")
    if not raw_sym:
        return None
    try:
        compact_symbol = normalize_compact_symbol(str(raw_sym))
    except ValueError:
        return None

    qty: Optional[float] = None
    for key in ("contracts", "quantity", "amount", "size", "positionAmt"):
        val = raw_pos.get(key)
        if val is not None:
            parsed = abs(_safe_float(val, 0.0))
            qty = parsed
            break
    if qty is None or qty <= 1e-12:
        return None

    raw_side = str(raw_pos.get("side") or raw_pos.get("direction") or "").strip().lower()
    if raw_side in ("short", "sell"):
        direction = "SHORT"
    elif raw_side in ("long", "buy"):
        direction = "LONG"
    else:
        raw_amt = _safe_float(raw_pos.get("positionAmt"), 0.0)
        direction = "SHORT" if raw_amt < 0 else "LONG"

    entry_price = 0.0
    for key in ("entryPrice", "entry_price", "avgPrice", "markPrice", "price"):
        val = _safe_float(raw_pos.get(key), 0.0)
        if val > 0:
            entry_price = val
            break

    notional = 0.0
    for key in ("notional", "notional_usd"):
        val = abs(_safe_float(raw_pos.get(key), 0.0))
        if val > 0:
            notional = val
            break
    if notional <= 0.0 and entry_price > 0.0:
        notional = qty * entry_price

    position_key = build_position_key(
        mode="live",
        exchange=exchange,
        market_type=market_type,
        symbol=compact_symbol,
        direction=direction,
    )
    return {
        "position_key": position_key,
        "exchange": exchange,
        "market_type": market_type,
        "symbol": compact_symbol,
        "ccxt_symbol": str(raw_sym),
        "direction": direction,
        "quantity": qty,
        "entry_price": entry_price,
        "notional_usd": notional,
        "leverage": int(raw_pos["leverage"]) if raw_pos.get("leverage") is not None else None,
        "stop_loss": _safe_float(raw_pos.get("stopLoss") or raw_pos.get("stop_loss"), 0.0) or None,
        "take_profit": _safe_float(raw_pos.get("takeProfit") or raw_pos.get("take_profit"), 0.0) or None,
    }


class OrderReconciliationService:
    """Reconciles local SQLite execution orders/positions against paper or live exchange state."""

    def __init__(
        self,
        router: Optional[MultiExchangeOrderRouter] = None,
        interval_seconds: Optional[float] = None,
        db_path: Optional[str] = None,
    ) -> None:
        self._router = router
        if db_path is not None:
            self._db_path: Optional[str] = db_path
        elif router is not None:
            self._db_path = getattr(router, "_db_path", None)
        else:
            self._db_path = None
        self.interval_seconds = resolve_reconciliation_interval(interval_seconds)

        self._lock = threading.RLock()
        self._task: Optional[asyncio.Task[None]] = None
        self._async_stop_event: Optional[asyncio.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._thread_stop_event: Optional[threading.Event] = None
        self._running = False

        self._total_runs = 0
        self._last_run_at: Optional[str] = None
        self._last_result: Optional[Dict[str, Any]] = None
        self._last_error: Optional[str] = None
        self._orders_checked = 0
        self._orders_updated = 0
        self._positions_checked = 0
        self._positions_closed = 0
        self._discrepancies_found = 0
        self._totals: Dict[str, int] = {
            "matched": 0,
            "external_fills": 0,
            "orphan_canceled": 0,
            "drift_healed": 0,
            "skipped_unconfigured": 0,
        }

    def _get_router(self) -> MultiExchangeOrderRouter:
        if self._router is not None:
            return self._router
        if self._db_path is not None:
            self._router = MultiExchangeOrderRouter(db_path=self._db_path)
            return self._router
        return get_execution_router()

    def _resolve_db_path(self) -> Optional[str]:
        if self._db_path is not None:
            return self._db_path
        if self._router is not None:
            return getattr(self._router, "_db_path", None)
        return None

    def _is_running(self) -> bool:
        with self._lock:
            task_alive = self._task is not None and not self._task.done()
            thread_alive = self._thread is not None and self._thread.is_alive()
            return bool(self._running and (task_alive or thread_alive))

    def get_status(self) -> Dict[str, Any]:
        """Return a thread-safe snapshot of reconciliation loop state and cumulative counters."""
        with self._lock:
            task_alive = self._task is not None and not self._task.done()
            thread_alive = self._thread is not None and self._thread.is_alive()
            running = bool(self._running and (task_alive or thread_alive))
            return {
                "running": running,
                "interval_seconds": self.interval_seconds,
                "total_runs": self._total_runs,
                "runs_total": self._total_runs,
                "last_run_at": self._last_run_at,
                "orders_checked": self._orders_checked,
                "orders_updated": self._orders_updated,
                "positions_checked": self._positions_checked,
                "positions_closed": self._positions_closed,
                "discrepancies_found": self._discrepancies_found,
                "last_result": dict(self._last_result) if self._last_result is not None else None,
                "last_error": self._last_error,
                "totals": dict(self._totals),
            }

    async def reconcile_once(
        self,
        exchange_id: Optional[str] = None,
        mode: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Execute a single reconciliation pass for paper or live mode and publish results."""
        start_mono = time.perf_counter()
        risk_cfg = resolve_risk_config()
        active_mode = str(mode or risk_cfg.execution_mode or "paper").strip().lower()
        if active_mode not in ("paper", "live"):
            raise ValueError(f"Unsupported reconciliation mode: {active_mode!r}.")

        norm_exchange = resolve_exchange_profile(exchange_id).exchange if exchange_id else None
        effective_db_path = self._resolve_db_path()

        if active_mode == "paper":
            summary = self._reconcile_paper(
                norm_exchange=norm_exchange,
                db_path=effective_db_path,
                dry_run=bool(dry_run),
            )
        else:
            summary = await self._reconcile_live(
                norm_exchange=norm_exchange,
                db_path=effective_db_path,
                dry_run=bool(dry_run),
            )

        elapsed_ms = round((time.perf_counter() - start_mono) * 1000.0, 2)
        summary["duration_ms"] = elapsed_ms

        with self._lock:
            self._total_runs += 1
            self._last_run_at = summary["checked_at"]
            self._last_result = dict(summary)
            self._last_error = summary["errors"][0] if summary["errors"] else None
            self._orders_checked += int(summary.get("orders_checked", 0))
            self._orders_updated += int(summary.get("orders_updated", 0))
            self._positions_checked += int(summary.get("positions_checked", 0))
            self._positions_closed += int(summary.get("positions_closed", 0))
            self._discrepancies_found += int(summary.get("discrepancies_found", 0))
            self._totals["matched"] += int(summary["matched"])
            self._totals["external_fills"] += int(summary["external_fills"])
            self._totals["orphan_canceled"] += int(summary["orphan_canceled"])
            self._totals["drift_healed"] += int(summary["drift_healed"])
            self._totals["skipped_unconfigured"] += int(summary["skipped_unconfigured"])

        with suppress(Exception):
            get_event_bus().publish("reconciliation_completed", dict(summary))

        return summary

    def _reconcile_paper(
        self,
        *,
        norm_exchange: Optional[str],
        db_path: Optional[str],
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        local_orders = db.list_execution_orders(
            limit=1000,
            exchange=norm_exchange,
            mode="paper",
            db_path=db_path,
        )
        local_positions = db.list_execution_positions(
            status="OPEN",
            exchange=norm_exchange,
            mode="paper",
            limit=1000,
            db_path=db_path,
        )

        order_upserts: List[Dict[str, Any]] = []
        position_upserts: List[Dict[str, Any]] = []
        position_closes: List[Dict[str, Any]] = []
        actions: List[Dict[str, Any]] = []

        matched_count = 0
        orphan_canceled_count = 0
        drift_healed_count = 0

        orders_by_cid = {ord_row["client_order_id"]: ord_row for ord_row in local_orders}
        filled_opening_keys: set[Tuple[str, str, str, str]] = set()
        for ord_row in local_orders:
            ord_status = str(ord_row.get("status") or "").strip().lower()
            if ord_status in _ACTIVE_ORDER_STATUSES:
                updated_order = dict(ord_row)
                updated_order["status"] = "canceled"
                updated_order["reason"] = ord_row.get("reason") or "reconciler_orphan_canceled"
                updated_order["updated_at"] = now_iso
                order_upserts.append(updated_order)
                orphan_canceled_count += 1
                actions.append(
                    {
                        "kind": "ORPHAN_CANCELED",
                        "status": "ORPHAN_CANCELED",
                        "exchange": ord_row["exchange"],
                        "market_type": ord_row["market_type"],
                        "symbol": ord_row["symbol"],
                        "client_order_id": ord_row["client_order_id"],
                        "detail": "Canceled orphaned open paper order with no resting book.",
                    }
                )
            elif ord_status in _FILLED_ORDER_STATUSES:
                expected_open_side = resolve_order_side(ord_row["direction"], reduce_only=False)
                if str(ord_row.get("side") or "").strip().lower() == expected_open_side:
                    filled_opening_keys.add(
                        (
                            str(ord_row["exchange"]).lower(),
                            str(ord_row["market_type"]).lower(),
                            str(ord_row["symbol"]).upper(),
                            str(ord_row["direction"]).upper(),
                        )
                    )

        for pos in local_positions:
            qty = _safe_float(pos.get("quantity"), 0.0)
            entry_px = _safe_float(pos.get("entry_price"), 0.0)
            notional = _safe_float(pos.get("notional_usd"), 0.0)
            pos_cid = pos.get("client_order_id")
            pos_tuple = (
                str(pos["exchange"]).lower(),
                str(pos["market_type"]).lower(),
                str(pos["symbol"]).upper(),
                str(pos["direction"]).upper(),
            )

            if qty <= 0.0 or entry_px <= 0.0:
                position_closes.append(
                    {
                        "position_key": pos["position_key"],
                        "exit_price": entry_px if entry_px > 0 else 0.0,
                        "realized_pnl_usd": _safe_float(pos.get("realized_pnl_usd"), 0.0),
                        "closed_at": now_iso,
                    }
                )
                drift_healed_count += 1
                actions.append(
                    {
                        "kind": "DRIFT_HEALED",
                        "status": "DRIFT_HEALED",
                        "exchange": pos["exchange"],
                        "market_type": pos["market_type"],
                        "symbol": pos["symbol"],
                        "position_key": pos["position_key"],
                        "detail": "Closed paper position with non-positive quantity or entry price.",
                    }
                )
                continue

            linked_order = orders_by_cid.get(pos_cid) if pos_cid else None
            if (
                linked_order is not None
                and str(linked_order.get("status") or "").strip().lower() in _CANCELED_ORDER_STATUSES
                and pos_tuple not in filled_opening_keys
            ):
                position_closes.append(
                    {
                        "position_key": pos["position_key"],
                        "exit_price": entry_px,
                        "realized_pnl_usd": 0.0,
                        "closed_at": now_iso,
                    }
                )
                drift_healed_count += 1
                actions.append(
                    {
                        "kind": "DRIFT_HEALED",
                        "status": "DRIFT_HEALED",
                        "exchange": pos["exchange"],
                        "market_type": pos["market_type"],
                        "symbol": pos["symbol"],
                        "position_key": pos["position_key"],
                        "detail": "Closed paper position linked to canceled order.",
                    }
                )
                continue

            expected_notional = qty * entry_px
            tol = max(1e-4, expected_notional * 1e-4)
            if abs(notional - expected_notional) > tol:
                healed_pos = dict(pos)
                healed_pos["notional_usd"] = round(expected_notional, 8)
                healed_pos["updated_at"] = now_iso
                position_upserts.append(healed_pos)
                drift_healed_count += 1
                actions.append(
                    {
                        "kind": "DRIFT_HEALED",
                        "status": "DRIFT_HEALED",
                        "exchange": pos["exchange"],
                        "market_type": pos["market_type"],
                        "symbol": pos["symbol"],
                        "position_key": pos["position_key"],
                        "detail": "Recalculated drifted paper position notional_usd.",
                    }
                )
            else:
                matched_count += 1
                actions.append(
                    {
                        "kind": "MATCHED",
                        "status": "MATCHED",
                        "exchange": pos["exchange"],
                        "market_type": pos["market_type"],
                        "symbol": pos["symbol"],
                        "position_key": pos["position_key"],
                    }
                )

        if not dry_run:
            db.apply_reconciliation_updates(
                order_upserts=order_upserts,
                position_upserts=position_upserts,
                position_closes=position_closes,
                db_path=db_path,
            )

        checked_exchanges = sorted(
            {pos["exchange"] for pos in local_positions} | {ord_row["exchange"] for ord_row in local_orders}
        )
        return self._build_summary(
            mode="paper",
            norm_exchange=norm_exchange,
            checked_at=now_iso,
            dry_run=dry_run,
            orders_checked=len(local_orders),
            orders_updated=0 if dry_run else len(order_upserts),
            positions_checked=len(local_positions),
            positions_closed=0 if dry_run else len(position_closes),
            matched=matched_count,
            external_fills=0,
            orphan_canceled=orphan_canceled_count,
            drift_healed=drift_healed_count,
            skipped_unconfigured=0,
            skipped_exchanges=[],
            checked_exchanges=checked_exchanges,
            actions=actions,
            errors=[],
        )

    async def _reconcile_live(
        self,
        *,
        norm_exchange: Optional[str],
        db_path: Optional[str],
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        router = self._get_router()
        settings = core_config.get_settings()
        default_exchange = str(settings.default_exchange or "bybit").strip().lower()
        default_market = str(settings.default_market_type or "swap").strip().lower()
        if default_market not in ("swap", "spot"):
            default_market = "swap"
        with suppress(Exception):
            scanner_cfg = core_config.get_scanner_settings()
            default_exchange = str(scanner_cfg.get("default_exchange") or default_exchange).strip().lower()
            cand_market = str(scanner_cfg.get("default_market_type") or default_market).strip().lower()
            if cand_market in ("swap", "spot"):
                default_market = cand_market

        local_orders = db.list_execution_orders(
            limit=1000,
            exchange=norm_exchange,
            mode="live",
            db_path=db_path,
        )
        local_positions = db.list_execution_positions(
            status="OPEN",
            exchange=norm_exchange,
            mode="live",
            limit=1000,
            db_path=db_path,
        )

        # Group active orders and open positions by (exchange, market_type).
        targets: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for ord_row in local_orders:
            ord_status = str(ord_row.get("status") or "").strip().lower()
            if ord_status not in _ACTIVE_ORDER_STATUSES:
                continue
            key = (str(ord_row["exchange"]).lower(), str(ord_row["market_type"]).lower())
            bucket = targets.setdefault(key, {"orders": [], "positions": [], "symbols": set()})
            bucket["orders"].append(ord_row)
            bucket["symbols"].add(str(ord_row["symbol"]).upper())

        for pos in local_positions:
            key = (str(pos["exchange"]).lower(), str(pos["market_type"]).lower())
            bucket = targets.setdefault(key, {"orders": [], "positions": [], "symbols": set()})
            bucket["positions"].append(pos)
            bucket["symbols"].add(str(pos["symbol"]).upper())

        if not targets:
            target_exchange = norm_exchange or default_exchange
            targets[(target_exchange, default_market)] = {
                "orders": [],
                "positions": [],
                "symbols": set(),
            }

        order_upserts: List[Dict[str, Any]] = []
        position_upserts: List[Dict[str, Any]] = []
        position_closes: List[Dict[str, Any]] = []
        actions: List[Dict[str, Any]] = []
        errors: List[str] = []
        skipped_exchanges: List[str] = []
        checked_exchanges: List[str] = []

        matched_count = 0
        external_fill_count = 0
        orphan_canceled_count = 0
        drift_healed_count = 0
        skipped_unconfigured_count = 0

        known_order_ex_ids = {
            str(o["exchange_order_id"]) for o in local_orders if o.get("exchange_order_id")
        }
        known_order_cids = {str(o["client_order_id"]) for o in local_orders if o.get("client_order_id")}

        for (exch, mkt_type), bucket in sorted(targets.items()):
            symbols = sorted(bucket["symbols"])
            try:
                remote = await router.fetch_remote_state(exch, mkt_type, symbols)
            except Exception as exc:
                msg = f"{exch}:{mkt_type} fetch_remote_state failed: {exc}"
                logger.warning(msg)
                errors.append(msg)
                continue

            if remote.get("configured") is False:
                skipped_unconfigured_count += 1
                if exch not in skipped_exchanges:
                    skipped_exchanges.append(exch)
                actions.append(
                    {
                        "kind": "skipped_unconfigured",
                        "status": "skipped_unconfigured",
                        "exchange": exch,
                        "market_type": mkt_type,
                        "detail": "Exchange API credentials are not configured.",
                    }
                )
                continue

            if exch not in checked_exchanges:
                checked_exchanges.append(exch)

            remote_open_orders = list(remote.get("open_orders") or [])
            remote_closed_orders = list(remote.get("closed_orders") or [])
            remote_raw_positions = list(remote.get("positions") or [])

            remote_open_by_ex_id: Dict[str, Dict[str, Any]] = {}
            remote_open_by_cid: Dict[str, Dict[str, Any]] = {}
            for r_ord in remote_open_orders:
                ex_id, cid = _extract_remote_order_ids(r_ord)
                if ex_id:
                    remote_open_by_ex_id[ex_id] = r_ord
                if cid:
                    remote_open_by_cid[cid] = r_ord

            remote_closed_by_ex_id: Dict[str, Dict[str, Any]] = {}
            remote_closed_by_cid: Dict[str, Dict[str, Any]] = {}
            for r_ord in remote_closed_orders:
                ex_id, cid = _extract_remote_order_ids(r_ord)
                if ex_id:
                    remote_closed_by_ex_id[ex_id] = r_ord
                if cid:
                    remote_closed_by_cid[cid] = r_ord

            profile = resolve_exchange_profile(exch)
            ccxt_exchange_id = profile.ccxt_id_for(mkt_type)
            filled_symbol_dirs: set[Tuple[str, str]] = set()
            closing_fills: Dict[Tuple[str, str], Dict[str, Any]] = {}
            handled_remote_closed_ids: set[int] = set()

            # 1. Reconcile local active/open orders against remote open/closed orders.
            for l_ord in bucket["orders"]:
                l_ex_id = str(l_ord["exchange_order_id"]) if l_ord.get("exchange_order_id") else None
                l_cid = str(l_ord["client_order_id"])

                matched_open = (
                    (remote_open_by_ex_id.get(l_ex_id) if l_ex_id else None)
                    or remote_open_by_cid.get(l_cid)
                )
                if matched_open is not None:
                    r_status = str(matched_open.get("status") or "open").strip().lower()
                    if r_status != str(l_ord["status"]).strip().lower():
                        updated_ord = dict(l_ord)
                        updated_ord["status"] = r_status
                        updated_ord["updated_at"] = now_iso
                        order_upserts.append(updated_ord)
                    matched_count += 1
                    actions.append(
                        {
                            "kind": "MATCHED",
                            "status": "MATCHED",
                            "exchange": exch,
                            "market_type": mkt_type,
                            "symbol": l_ord["symbol"],
                            "client_order_id": l_cid,
                        }
                    )
                    continue

                matched_closed = (
                    (remote_closed_by_ex_id.get(l_ex_id) if l_ex_id else None)
                    or remote_closed_by_cid.get(l_cid)
                )
                if matched_closed is not None:
                    handled_remote_closed_ids.add(id(matched_closed))
                    r_status = str(matched_closed.get("status") or "").strip().lower()
                    if r_status in _FILLED_ORDER_STATUSES:
                        exec_px = _safe_float(
                            matched_closed.get("average") or matched_closed.get("price"),
                            _safe_float(l_ord.get("entry_price"), 0.0),
                        )
                        exec_qty = _safe_float(
                            matched_closed.get("filled") or matched_closed.get("amount"),
                            _safe_float(l_ord.get("quantity"), 0.0),
                        )
                        updated_ord = dict(l_ord)
                        updated_ord["status"] = "filled"
                        updated_ord["executed_price"] = exec_px if exec_px > 0 else l_ord.get("executed_price")
                        if exec_qty > 0:
                            updated_ord["quantity"] = exec_qty
                            if exec_px > 0:
                                updated_ord["notional_usd"] = exec_qty * exec_px
                        updated_ord["raw_response"] = matched_closed
                        updated_ord["updated_at"] = now_iso
                        order_upserts.append(updated_ord)

                        external_fill_count += 1
                        sym_dir = (str(l_ord["symbol"]).upper(), str(l_ord["direction"]).upper())
                        filled_symbol_dirs.add(sym_dir)
                        expected_open_side = resolve_order_side(l_ord["direction"], reduce_only=False)
                        if str(l_ord.get("side") or "").strip().lower() != expected_open_side:
                            closing_fills[sym_dir] = {"price": exec_px, "qty": exec_qty}

                        actions.append(
                            {
                                "kind": "EXTERNAL_FILL",
                                "status": "EXTERNAL_FILL",
                                "exchange": exch,
                                "market_type": mkt_type,
                                "symbol": l_ord["symbol"],
                                "client_order_id": l_cid,
                                "exchange_order_id": l_ex_id,
                            }
                        )
                    else:
                        updated_ord = dict(l_ord)
                        updated_ord["status"] = "canceled"
                        updated_ord["raw_response"] = matched_closed
                        updated_ord["updated_at"] = now_iso
                        order_upserts.append(updated_ord)
                        orphan_canceled_count += 1
                        actions.append(
                            {
                                "kind": "ORPHAN_CANCELED",
                                "status": "ORPHAN_CANCELED",
                                "exchange": exch,
                                "market_type": mkt_type,
                                "symbol": l_ord["symbol"],
                                "client_order_id": l_cid,
                                "exchange_order_id": l_ex_id,
                            }
                        )
                    continue

                # Missing from both remote open and remote closed -> orphan canceled locally.
                updated_ord = dict(l_ord)
                updated_ord["status"] = "canceled"
                updated_ord["reason"] = l_ord.get("reason") or "reconciler_orphan_canceled"
                updated_ord["updated_at"] = now_iso
                order_upserts.append(updated_ord)
                orphan_canceled_count += 1
                actions.append(
                    {
                        "kind": "ORPHAN_CANCELED",
                        "status": "ORPHAN_CANCELED",
                        "exchange": exch,
                        "market_type": mkt_type,
                        "symbol": l_ord["symbol"],
                        "client_order_id": l_cid,
                        "exchange_order_id": l_ex_id,
                    }
                )

            # 2. Detect external fills from remote_closed_orders not yet tracked locally.
            for r_ord in remote_closed_orders:
                if id(r_ord) in handled_remote_closed_ids:
                    continue
                r_ex_id, r_cid = _extract_remote_order_ids(r_ord)
                if (r_ex_id and r_ex_id in known_order_ex_ids) or (r_cid and r_cid in known_order_cids):
                    continue
                r_status = str(r_ord.get("status") or "").strip().lower()
                if r_status not in _FILLED_ORDER_STATUSES:
                    continue
                compact_sym = _extract_remote_order_symbol(r_ord)
                if not compact_sym:
                    continue

                r_side = str(r_ord.get("side") or "buy").strip().lower()
                raw_dir = str(r_ord.get("direction") or "").strip().upper()
                if raw_dir in ("LONG", "SHORT"):
                    direction = raw_dir
                else:
                    direction = "SHORT" if r_side == "sell" else "LONG"

                exec_px = _safe_float(r_ord.get("average") or r_ord.get("price"), 0.0)
                exec_qty = _safe_float(r_ord.get("filled") or r_ord.get("amount"), 0.0)
                if exec_qty <= 0.0:
                    continue

                new_cid = r_cid or f"ext-{r_ex_id or uuid.uuid4().hex[:12]}"
                known_order_cids.add(new_cid)
                if r_ex_id:
                    known_order_ex_ids.add(r_ex_id)

                order_upserts.append(
                    {
                        "client_order_id": new_cid,
                        "exchange_order_id": r_ex_id,
                        "exchange": exch,
                        "ccxt_exchange_id": ccxt_exchange_id,
                        "market_type": mkt_type,
                        "mode": "live",
                        "symbol": compact_sym,
                        "ccxt_symbol": r_ord.get("symbol") or compact_sym,
                        "direction": direction,
                        "side": r_side if r_side in ("buy", "sell") else resolve_order_side(direction, False),
                        "order_type": str(r_ord.get("type") or "market").lower(),
                        "status": "filled",
                        "quantity": exec_qty,
                        "entry_price": exec_px if exec_px > 0 else None,
                        "executed_price": exec_px if exec_px > 0 else None,
                        "notional_usd": exec_qty * exec_px if exec_px > 0 else None,
                        "reason": "external_fill",
                        "raw_response": r_ord,
                        "created_at": now_iso,
                        "updated_at": now_iso,
                    }
                )
                external_fill_count += 1
                sym_dir = (compact_sym, direction)
                filled_symbol_dirs.add(sym_dir)
                if bool(r_ord.get("reduceOnly") or r_ord.get("reduce_only")):
                    closing_fills[sym_dir] = {"price": exec_px, "qty": exec_qty}
                else:
                    # Also handle closing orders whose side opposes an existing open position.
                    opposite_dir = "SHORT" if direction == "LONG" else "LONG"
                    closing_fills[(compact_sym, opposite_dir)] = {"price": exec_px, "qty": exec_qty}

                actions.append(
                    {
                        "kind": "EXTERNAL_FILL",
                        "status": "EXTERNAL_FILL",
                        "exchange": exch,
                        "market_type": mkt_type,
                        "symbol": compact_sym,
                        "client_order_id": new_cid,
                        "exchange_order_id": r_ex_id,
                    }
                )

            # 3. Reconcile positions (local OPEN vs remote OPEN).
            remote_positions_by_key: Dict[str, Dict[str, Any]] = {}
            for raw_pos in remote_raw_positions:
                parsed_pos = _extract_remote_position(
                    raw_pos,
                    exchange=exch,
                    market_type=mkt_type,
                )
                if parsed_pos is not None:
                    remote_positions_by_key[parsed_pos["position_key"]] = parsed_pos

            local_positions_by_key: Dict[str, Dict[str, Any]] = {
                pos["position_key"]: pos for pos in bucket["positions"]
            }

            for pkey, l_pos in local_positions_by_key.items():
                r_pos = remote_positions_by_key.get(pkey)
                sym_dir = (str(l_pos["symbol"]).upper(), str(l_pos["direction"]).upper())
                if r_pos is None:
                    close_info = closing_fills.get(sym_dir)
                    exit_px = (
                        close_info["price"]
                        if close_info and close_info.get("price", 0.0) > 0
                        else _safe_float(l_pos.get("entry_price"), 0.0)
                    )
                    position_closes.append(
                        {
                            "position_key": pkey,
                            "exit_price": exit_px,
                            "closed_at": now_iso,
                        }
                    )
                    if close_info is None:
                        drift_healed_count += 1
                        actions.append(
                            {
                                "kind": "DRIFT_HEALED",
                                "status": "DRIFT_HEALED",
                                "exchange": exch,
                                "market_type": mkt_type,
                                "symbol": l_pos["symbol"],
                                "position_key": pkey,
                                "detail": "Closed local live position absent from remote exchange.",
                            }
                        )
                    continue

                l_qty = _safe_float(l_pos.get("quantity"), 0.0)
                r_qty = _safe_float(r_pos.get("quantity"), 0.0)
                l_entry = _safe_float(l_pos.get("entry_price"), 0.0)
                r_entry = _safe_float(r_pos.get("entry_price"), 0.0) or l_entry
                qty_tol = max(1e-8, max(l_qty, r_qty) * 1e-4)
                px_tol = max(1e-6, max(l_entry, r_entry) * 1e-4)

                if abs(l_qty - r_qty) > qty_tol or abs(l_entry - r_entry) > px_tol:
                    healed_pos = dict(l_pos)
                    healed_pos["quantity"] = r_qty
                    healed_pos["entry_price"] = r_entry
                    healed_pos["notional_usd"] = r_pos["notional_usd"] or (r_qty * r_entry)
                    healed_pos["updated_at"] = now_iso
                    position_upserts.append(healed_pos)
                    drift_healed_count += 1
                    actions.append(
                        {
                            "kind": "DRIFT_HEALED",
                            "status": "DRIFT_HEALED",
                            "exchange": exch,
                            "market_type": mkt_type,
                            "symbol": l_pos["symbol"],
                            "position_key": pkey,
                            "detail": f"Synced live position quantity {l_qty}->{r_qty}, entry {l_entry}->{r_entry}.",
                        }
                    )
                else:
                    matched_count += 1
                    actions.append(
                        {
                            "kind": "MATCHED",
                            "status": "MATCHED",
                            "exchange": exch,
                            "market_type": mkt_type,
                            "symbol": l_pos["symbol"],
                            "position_key": pkey,
                        }
                    )

            # 4. Sync remote open positions missing locally.
            for pkey, r_pos in remote_positions_by_key.items():
                if pkey in local_positions_by_key:
                    continue
                position_upserts.append(
                    {
                        "position_key": pkey,
                        "exchange": exch,
                        "ccxt_exchange_id": ccxt_exchange_id,
                        "market_type": mkt_type,
                        "mode": "live",
                        "symbol": r_pos["symbol"],
                        "ccxt_symbol": r_pos["ccxt_symbol"],
                        "direction": r_pos["direction"],
                        "status": "OPEN",
                        "quantity": r_pos["quantity"],
                        "entry_price": r_pos["entry_price"],
                        "notional_usd": r_pos["notional_usd"],
                        "stop_loss": r_pos.get("stop_loss"),
                        "take_profit": r_pos.get("take_profit"),
                        "leverage": r_pos.get("leverage"),
                        "opened_at": now_iso,
                        "updated_at": now_iso,
                    }
                )
                sym_dir = (r_pos["symbol"], r_pos["direction"])
                if sym_dir not in filled_symbol_dirs:
                    external_fill_count += 1
                    actions.append(
                        {
                            "kind": "EXTERNAL_FILL",
                            "status": "EXTERNAL_FILL",
                            "exchange": exch,
                            "market_type": mkt_type,
                            "symbol": r_pos["symbol"],
                            "position_key": pkey,
                            "detail": "Synced remote open position absent from local SQLite.",
                        }
                    )

        if not dry_run:
            db.apply_reconciliation_updates(
                order_upserts=order_upserts,
                position_upserts=position_upserts,
                position_closes=position_closes,
                db_path=db_path,
            )

        return self._build_summary(
            mode="live",
            norm_exchange=norm_exchange,
            checked_at=now_iso,
            dry_run=dry_run,
            orders_checked=len(local_orders),
            orders_updated=0 if dry_run else len(order_upserts),
            positions_checked=len(local_positions),
            positions_closed=0 if dry_run else len(position_closes),
            matched=matched_count,
            external_fills=external_fill_count,
            orphan_canceled=orphan_canceled_count,
            drift_healed=drift_healed_count,
            skipped_unconfigured=skipped_unconfigured_count,
            skipped_exchanges=skipped_exchanges,
            checked_exchanges=checked_exchanges,
            actions=actions,
            errors=errors,
        )

    @staticmethod
    def _build_summary(
        *,
        mode: str,
        norm_exchange: Optional[str],
        checked_at: str,
        dry_run: bool,
        orders_checked: int,
        orders_updated: int,
        positions_checked: int,
        positions_closed: int,
        matched: int,
        external_fills: int,
        orphan_canceled: int,
        drift_healed: int,
        skipped_unconfigured: int,
        skipped_exchanges: List[str],
        checked_exchanges: List[str],
        actions: List[Dict[str, Any]],
        errors: List[str],
    ) -> Dict[str, Any]:
        discrepancies = external_fills + orphan_canceled + drift_healed
        return {
            "run_id": f"rec-{uuid.uuid4().hex[:12]}",
            "status": "error" if errors else "ok",
            "mode": mode,
            "dry_run": dry_run,
            "exchange_filter": norm_exchange,
            "checked_at": checked_at,
            "duration_ms": 0.0,
            "orders_checked": orders_checked,
            "orders_updated": orders_updated,
            "positions_checked": positions_checked,
            "positions_closed": positions_closed,
            "discrepancies_found": discrepancies,
            "matched": matched,
            "external_fills": external_fills,
            "orphan_canceled": orphan_canceled,
            "drift_healed": drift_healed,
            "skipped_unconfigured": skipped_unconfigured,
            "skipped_exchanges": skipped_exchanges,
            "checked_exchanges": checked_exchanges,
            "counts": {
                "MATCHED": matched,
                "EXTERNAL_FILL": external_fills,
                "ORPHAN_CANCELED": orphan_canceled,
                "DRIFT_HEALED": drift_healed,
                "skipped_unconfigured": skipped_unconfigured,
            },
            "actions": actions,
            "errors": errors,
        }

    async def _run_loop_async(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            try:
                await self.reconcile_once()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Reconciliation loop pass failed: %s", exc)
                with self._lock:
                    self._last_error = str(exc)

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break

        with self._lock:
            self._running = False

    def _run_loop_thread(self, stop_event: threading.Event) -> None:
        async def _runner() -> None:
            while not stop_event.is_set():
                try:
                    await self.reconcile_once()
                except Exception as exc:
                    logger.warning("Reconciliation thread pass failed: %s", exc)
                    with self._lock:
                        self._last_error = str(exc)
                if stop_event.wait(timeout=self.interval_seconds):
                    break

        try:
            asyncio.run(_runner())
        finally:
            with self._lock:
                self._running = False

    def start_background_loop(self) -> Dict[str, Any]:
        """Start the periodic background reconciliation loop idempotently."""
        with self._lock:
            task_alive = self._task is not None and not self._task.done()
            thread_alive = self._thread is not None and self._thread.is_alive()
            if self._running and (task_alive or thread_alive):
                return self.get_status()

            try:
                running_loop = asyncio.get_running_loop()
            except RuntimeError:
                running_loop = None

            self._running = True
            if running_loop is not None:
                stop_ev = asyncio.Event()
                self._async_stop_event = stop_ev
                self._thread_stop_event = None
                self._thread = None
                self._task = running_loop.create_task(self._run_loop_async(stop_ev))
            else:
                stop_th_ev = threading.Event()
                self._thread_stop_event = stop_th_ev
                self._async_stop_event = None
                self._task = None
                self._thread = threading.Thread(
                    target=self._run_loop_thread,
                    args=(stop_th_ev,),
                    name="OrderReconciliationService",
                    daemon=True,
                )
                self._thread.start()

        return self.get_status()

    def stop_background_loop(self) -> Dict[str, Any]:
        """Stop the periodic background reconciliation loop gracefully."""
        with self._lock:
            if self._async_stop_event is not None:
                self._async_stop_event.set()
            if self._thread_stop_event is not None:
                self._thread_stop_event.set()
            task = self._task
            thread = self._thread
            self._running = False

        if task is not None and not task.done():
            with suppress(Exception):
                task.cancel()

        if thread is not None and thread.is_alive():
            thread.join(timeout=5.0)

        with self._lock:
            self._task = None
            self._async_stop_event = None
            self._thread = None
            self._thread_stop_event = None

        return self.get_status()


_reconciler_lock = threading.Lock()
_reconciliation_service: Optional[OrderReconciliationService] = None


def get_reconciliation_service(
    router: Optional[MultiExchangeOrderRouter] = None,
    db_path: Optional[str] = None,
) -> OrderReconciliationService:
    """Return the process-wide OrderReconciliationService singleton (or update when args supplied)."""
    global _reconciliation_service
    with _reconciler_lock:
        if _reconciliation_service is None:
            _reconciliation_service = OrderReconciliationService(router=router, db_path=db_path)
        elif router is not None or db_path is not None:
            _reconciliation_service.stop_background_loop()
            _reconciliation_service = OrderReconciliationService(router=router, db_path=db_path)
        return _reconciliation_service


def reset_reconciliation_service() -> None:
    """Stop and clear the singleton OrderReconciliationService (primarily for tests)."""
    global _reconciliation_service
    with _reconciler_lock:
        svc = _reconciliation_service
        _reconciliation_service = None
    if svc is not None:
        svc.stop_background_loop()


__all__ = [
    "DEFAULT_RECONCILIATION_INTERVAL_SECONDS",
    "MIN_RECONCILIATION_INTERVAL_SECONDS",
    "OrderReconciliationService",
    "get_reconciliation_service",
    "reset_reconciliation_service",
    "resolve_reconciliation_interval",
]
