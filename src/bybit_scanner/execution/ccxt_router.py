"""Asynchronous CCXT multi-exchange execution router with paper fallback and idempotency."""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime, timezone
import inspect
import logging
from typing import Any, Callable, Dict, List, Optional, Sequence
import uuid

import ccxt
import ccxt.async_support as ccxt_async

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core.events import get_event_bus
from bybit_scanner.domain.schemas import (
    ExecutionStatusResponse,
    FlattenPositionsRequest,
    OrderExecutionRequest,
    OrderExecutionResponse,
)
from bybit_scanner.execution.paper_ledger import (
    PaperLedger,
    build_position_key,
    resolve_order_side,
)
from bybit_scanner.execution.profiles import (
    ExchangeProfile,
    list_featured_profiles,
    normalize_compact_symbol,
    resolve_exchange_profile,
    to_ccxt_symbol,
)
from bybit_scanner.execution.risk_guard import (
    RiskGuard,
    RiskViolationError,
    _has_valid_credentials,
    resolve_risk_config,
)

logger = logging.getLogger("bybit_scanner.execution.router")

ExchangeFactory = Callable[[str, str, Dict[str, Any]], Any]


def _to_precision_float(client: Any, method_name: str, symbol: str, value: float) -> float:
    """Apply CCXT precision formatting if supported by the client and return float."""
    formatter = getattr(client, method_name, None)
    if callable(formatter):
        formatted = formatter(symbol, value)
        return float(formatted)
    return float(value)


def _extract_ticker_price(ticker: Any) -> Optional[float]:
    if not isinstance(ticker, dict):
        return None
    for key in ("last", "close", "mark", "ask", "bid"):
        val = ticker.get(key)
        if val is not None:
            try:
                num = float(val)
                if num > 0:
                    return num
            except (TypeError, ValueError):
                continue
    return None


def _extract_order_fill(
    order_resp: Any,
    fallback_price: Optional[float],
    fallback_qty: float,
) -> tuple[Optional[str], str, Optional[float], float]:
    if not isinstance(order_resp, dict):
        return None, "submitted", fallback_price, fallback_qty
    order_id = order_resp.get("id")
    status = str(order_resp.get("status") or "open").lower()
    raw_px = order_resp.get("average") or order_resp.get("price") or fallback_price
    raw_qty = order_resp.get("filled") or order_resp.get("amount") or fallback_qty
    try:
        exec_px = float(raw_px) if raw_px is not None else None
    except (TypeError, ValueError):
        exec_px = fallback_price
    try:
        exec_qty = float(raw_qty) if raw_qty is not None else fallback_qty
    except (TypeError, ValueError):
        exec_qty = fallback_qty
    return (str(order_id) if order_id is not None else None), status, exec_px, exec_qty


def _extract_free_base_balance(balance: Any, base_ccy: str) -> Optional[float]:
    if not isinstance(balance, dict):
        return None
    free_map = balance.get("free")
    if isinstance(free_map, dict) and base_ccy in free_map:
        try:
            return float(free_map[base_ccy])
        except (TypeError, ValueError):
            return None
    ccy_entry = balance.get(base_ccy)
    if isinstance(ccy_entry, dict) and "free" in ccy_entry:
        try:
            return float(ccy_entry["free"])
        except (TypeError, ValueError):
            return None
    return None


class MultiExchangeOrderRouter:
    """Routes validated trading orders to paper ledger or live CCXT exchanges."""

    def __init__(
        self,
        exchange_factory: Optional[ExchangeFactory] = None,
        db_path: Optional[str] = None,
    ) -> None:
        self._exchange_factory = exchange_factory
        self._db_path = db_path
        self._risk_guard = RiskGuard(db_path=db_path)
        self._paper_ledger = PaperLedger(db_path=db_path)

    async def _build_client(
        self,
        ccxt_exchange_id: str,
        market_type: str,
        profile: ExchangeProfile,
        credentials: Dict[str, Optional[str]],
    ) -> Any:
        config_dict: Dict[str, Any] = {
            "enableRateLimit": True,
            "options": {"defaultType": profile.default_type_for(market_type)},
        }
        if credentials.get("api_key"):
            config_dict["apiKey"] = credentials["api_key"]
        if credentials.get("api_secret"):
            config_dict["secret"] = credentials["api_secret"]
        if credentials.get("password"):
            config_dict["password"] = credentials["password"]
        if credentials.get("wallet_address"):
            config_dict["walletAddress"] = credentials["wallet_address"]
        if credentials.get("private_key"):
            config_dict["privateKey"] = credentials["private_key"]

        if self._exchange_factory is not None:
            client = self._exchange_factory(ccxt_exchange_id, market_type, config_dict)
            if inspect.isawaitable(client):
                client = await client
        else:
            exchange_cls = getattr(ccxt_async, ccxt_exchange_id, None)
            if exchange_cls is None:
                raise ValueError(
                    f"Async CCXT exchange class not found for {ccxt_exchange_id!r}."
                )
            client = exchange_cls(config_dict)

        sandbox_raw = (credentials.get("sandbox") or "").strip().lower()
        if sandbox_raw in ("1", "true", "yes", "on") and hasattr(client, "set_sandbox_mode"):
            try:
                res = client.set_sandbox_mode(True)
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:
                logger.warning(
                    "Unable to enable sandbox mode for %s: %s", ccxt_exchange_id, exc
                )
        return client

    @staticmethod
    async def _close_client(client: Any) -> None:
        if client is None:
            return
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            res = close_fn()
            if inspect.isawaitable(res):
                await res

    @staticmethod
    def _order_dict_to_response(
        order_row: Dict[str, Any],
        *,
        idempotent_replay: bool,
        message: Optional[str] = None,
    ) -> OrderExecutionResponse:
        return OrderExecutionResponse(
            client_order_id=order_row["client_order_id"],
            exchange_order_id=order_row.get("exchange_order_id"),
            exchange=order_row["exchange"],
            ccxt_exchange_id=order_row.get("ccxt_exchange_id") or order_row["exchange"],
            market_type=order_row["market_type"],
            mode=order_row["mode"],
            symbol=order_row["symbol"],
            ccxt_symbol=order_row.get("ccxt_symbol") or order_row["symbol"],
            direction=order_row["direction"],
            side=order_row["side"],
            order_type=order_row["order_type"],
            status=order_row["status"],
            quantity=float(order_row["quantity"]),
            entry_price=order_row.get("entry_price"),
            executed_price=order_row.get("executed_price"),
            notional_usd=order_row.get("notional_usd"),
            stop_loss=order_row.get("stop_loss"),
            take_profit=order_row.get("take_profit"),
            leverage=order_row.get("leverage"),
            sl_order_id=order_row.get("sl_order_id"),
            tp_order_id=order_row.get("tp_order_id"),
            idempotent_replay=idempotent_replay,
            message=message,
            created_at=order_row["created_at"],
        )

    @staticmethod
    def _publish_order_event(response: OrderExecutionResponse) -> None:
        """Emit order_filled or order_submitted onto the process EventBus."""
        norm_status = str(response.status or "").strip().lower()
        event_name = "order_filled" if norm_status in ("filled", "closed") else "order_submitted"
        with suppress(Exception):
            get_event_bus().publish(event_name, response.model_dump())

    @staticmethod
    def _publish_flatten_event(
        *,
        mode: str,
        exchange: Optional[str],
        market_type: Optional[str],
        symbol: Optional[str],
        closed_items: List[Dict[str, Any]],
    ) -> None:
        """Emit positions_flattened onto the process EventBus when positions were closed."""
        if not closed_items:
            return
        with suppress(Exception):
            get_event_bus().publish(
                "positions_flattened",
                {
                    "mode": mode,
                    "exchange": exchange,
                    "market_type": market_type,
                    "symbol": symbol,
                    "closed_count": len(closed_items),
                    "closed_positions": closed_items,
                },
            )

    @staticmethod
    async def _call_exchange_list_fn(fn: Any, *args: Any) -> List[Dict[str, Any]]:
        """Invoke an async or sync CCXT list method safely and normalize dict entries."""
        res = fn(*args)
        if inspect.isawaitable(res):
            res = await res
        if isinstance(res, list):
            return [item for item in res if isinstance(item, dict)]
        return []

    async def fetch_remote_state(
        self,
        exchange_id: str,
        market_type: str = "swap",
        symbols: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Fetch live open/closed orders, positions, and balances for reconciliation."""
        profile = resolve_exchange_profile(exchange_id)
        norm_market = "spot" if str(market_type or "swap").strip().lower() == "spot" else "swap"
        ccxt_exchange_id = profile.ccxt_id_for(norm_market)
        creds = core_config.get_exchange_credentials(ccxt_exchange_id)
        if not _has_valid_credentials(profile.exchange, creds) and ccxt_exchange_id != profile.exchange:
            creds = core_config.get_exchange_credentials(profile.exchange)

        fetched_at = datetime.now(timezone.utc).isoformat()
        if not _has_valid_credentials(profile.exchange, creds):
            return {
                "exchange": profile.exchange,
                "ccxt_exchange_id": ccxt_exchange_id,
                "market_type": norm_market,
                "configured": False,
                "symbols": [],
                "open_orders": [],
                "closed_orders": [],
                "positions": [],
                "balances": {},
                "fetched_at": fetched_at,
            }

        ccxt_symbols: List[str] = []
        seen_symbols: set[str] = set()
        for sym in symbols or ():
            if not sym:
                continue
            ccxt_sym = to_ccxt_symbol(str(sym), market_type=norm_market, quote=profile.default_quote)
            if ccxt_sym not in seen_symbols:
                seen_symbols.add(ccxt_sym)
                ccxt_symbols.append(ccxt_sym)

        open_orders: List[Dict[str, Any]] = []
        closed_orders: List[Dict[str, Any]] = []
        positions: List[Dict[str, Any]] = []
        balances: Dict[str, Any] = {}
        client: Any = None

        try:
            client = await self._build_client(
                ccxt_exchange_id=ccxt_exchange_id,
                market_type=norm_market,
                profile=profile,
                credentials=creds,
            )
            if hasattr(client, "load_markets"):
                load_res = client.load_markets()
                if inspect.isawaitable(load_res):
                    await load_res

            if hasattr(client, "fetch_open_orders"):
                if ccxt_symbols:
                    for ccxt_sym in ccxt_symbols:
                        with suppress(Exception):
                            open_orders.extend(
                                await self._call_exchange_list_fn(client.fetch_open_orders, ccxt_sym)
                            )
                else:
                    with suppress(Exception):
                        open_orders.extend(await self._call_exchange_list_fn(client.fetch_open_orders))

            if hasattr(client, "fetch_closed_orders"):
                if ccxt_symbols:
                    for ccxt_sym in ccxt_symbols:
                        with suppress(Exception):
                            closed_orders.extend(
                                await self._call_exchange_list_fn(client.fetch_closed_orders, ccxt_sym)
                            )
                else:
                    with suppress(Exception):
                        closed_orders.extend(await self._call_exchange_list_fn(client.fetch_closed_orders))

            if norm_market == "swap" and hasattr(client, "fetch_positions"):
                fetched_pos = False
                if ccxt_symbols:
                    try:
                        positions.extend(
                            await self._call_exchange_list_fn(client.fetch_positions, ccxt_symbols)
                        )
                        fetched_pos = True
                    except TypeError:
                        fetched_pos = False
                    except Exception:
                        fetched_pos = True
                if not fetched_pos:
                    with suppress(Exception):
                        positions.extend(await self._call_exchange_list_fn(client.fetch_positions))

            if hasattr(client, "fetch_balance"):
                with suppress(Exception):
                    bal_res = client.fetch_balance()
                    if inspect.isawaitable(bal_res):
                        bal_res = await bal_res
                    if isinstance(bal_res, dict):
                        balances = bal_res

            return {
                "exchange": profile.exchange,
                "ccxt_exchange_id": ccxt_exchange_id,
                "market_type": norm_market,
                "configured": True,
                "symbols": ccxt_symbols,
                "open_orders": open_orders,
                "closed_orders": closed_orders,
                "positions": positions,
                "balances": balances,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            await self._close_client(client)

    async def execute_order(self, request: OrderExecutionRequest) -> OrderExecutionResponse:
        """Validate, size, and execute an order idempotently in paper or live mode."""
        risk_cfg = resolve_risk_config()
        profile = resolve_exchange_profile(request.exchange)
        ccxt_exchange_id = profile.ccxt_id_for(request.market_type)
        compact_symbol = normalize_compact_symbol(request.symbol)
        ccxt_symbol = to_ccxt_symbol(
            request.symbol,
            market_type=request.market_type,
            quote=profile.default_quote,
        )
        mode = (request.mode or risk_cfg.execution_mode).strip().lower()
        client_order_id = request.client_order_id or f"bsb-{uuid.uuid4().hex[:16]}"

        existing_order = db.get_order_by_client_id(client_order_id, db_path=self._db_path)
        if existing_order is not None:
            return self._order_dict_to_response(
                existing_order,
                idempotent_replay=True,
                message="Idempotent replay: returning previously persisted order.",
            )

        evaluation = self._risk_guard.validate_and_size(
            request=request,
            mode=mode,
            profile=profile,
            risk_cfg=risk_cfg,
            allow_deferred_price=(mode == "live"),
        )

        if mode == "paper":
            response = self._paper_ledger.execute_order(
                request=request,
                profile=profile,
                compact_symbol=compact_symbol,
                ccxt_symbol=ccxt_symbol,
                client_order_id=client_order_id,
                evaluation=evaluation,
            )
            self._publish_order_event(response)
            return response

        return await self._execute_live_order(
            request=request,
            profile=profile,
            ccxt_exchange_id=ccxt_exchange_id,
            compact_symbol=compact_symbol,
            ccxt_symbol=ccxt_symbol,
            client_order_id=client_order_id,
            credentials=evaluation.credentials,
            risk_cfg=risk_cfg,
        )

    async def _execute_live_order(
        self,
        *,
        request: OrderExecutionRequest,
        profile: ExchangeProfile,
        ccxt_exchange_id: str,
        compact_symbol: str,
        ccxt_symbol: str,
        client_order_id: str,
        credentials: Dict[str, Optional[str]],
        risk_cfg: Any,
    ) -> OrderExecutionResponse:
        client: Any = None
        warnings: List[str] = []

        try:
            client = await self._build_client(
                ccxt_exchange_id=ccxt_exchange_id,
                market_type=request.market_type,
                profile=profile,
                credentials=credentials,
            )
            await client.load_markets()

            resolved_price = request.entry_price
            if resolved_price is None and hasattr(client, "fetch_ticker"):
                ticker = await client.fetch_ticker(ccxt_symbol)
                resolved_price = _extract_ticker_price(ticker)

            if request.order_type == "limit" and resolved_price is None:
                raise RiskViolationError("limit orders require an explicit entry_price.")

            final_eval = self._risk_guard.validate_and_size(
                request=request,
                mode="live",
                profile=profile,
                resolved_price=resolved_price,
                risk_cfg=risk_cfg,
                allow_deferred_price=False,
            )

            raw_qty = float(final_eval.quantity or 0.0)
            formatted_qty = _to_precision_float(client, "amount_to_precision", ccxt_symbol, raw_qty)
            if formatted_qty <= 0:
                raise RiskViolationError("Precision-rounded quantity must be strictly positive.")

            formatted_price: Optional[float] = None
            if request.order_type == "limit" and resolved_price is not None:
                formatted_price = _to_precision_float(
                    client, "price_to_precision", ccxt_symbol, float(resolved_price)
                )

            if (
                request.market_type == "swap"
                and request.leverage is not None
                and not request.reduce_only
                and hasattr(client, "set_leverage")
            ):
                try:
                    lev_res = client.set_leverage(int(request.leverage), ccxt_symbol)
                    if inspect.isawaitable(lev_res):
                        await lev_res
                except Exception as exc:
                    warnings.append(f"set_leverage skipped: {exc}")

            side = resolve_order_side(request.direction, request.reduce_only)
            entry_params: Dict[str, Any] = {"clientOrderId": client_order_id}
            if request.reduce_only and request.market_type == "swap":
                entry_params["reduceOnly"] = True

            primary_resp = await client.create_order(
                ccxt_symbol,
                request.order_type,
                side,
                formatted_qty,
                formatted_price,
                entry_params,
            )
            exchange_order_id, status, exec_px, exec_qty = _extract_order_fill(
                primary_resp, resolved_price, formatted_qty
            )
            effective_px = exec_px or resolved_price
            notional = (exec_qty * effective_px) if effective_px is not None else final_eval.notional_usd

            sl_order_id: Optional[str] = None
            tp_order_id: Optional[str] = None
            protective_responses: Dict[str, Any] = {}

            if not request.reduce_only and (
                request.stop_loss is not None or request.take_profit is not None
            ):
                sl_order_id, tp_order_id, protective_responses, protective_warnings = (
                    await self._place_protective_orders(
                        client=client,
                        market_type=request.market_type,
                        direction=request.direction,
                        ccxt_symbol=ccxt_symbol,
                        filled_qty=exec_qty,
                        stop_loss=request.stop_loss,
                        take_profit=request.take_profit,
                    )
                )
                warnings.extend(protective_warnings)

            position_key = build_position_key(
                mode="live",
                exchange=profile.exchange,
                market_type=request.market_type,
                symbol=compact_symbol,
                direction=request.direction,
            )

            order_realized_pnl = 0.0
            if request.reduce_only:
                open_matches = [
                    pos
                    for pos in db.list_execution_positions(
                        status="OPEN",
                        exchange=profile.exchange,
                        market_type=request.market_type,
                        mode="live",
                        symbol=compact_symbol,
                        limit=100,
                        db_path=self._db_path,
                    )
                    if pos["position_key"] == position_key
                ]
                if open_matches:
                    existing_pos = open_matches[0]
                    existing_qty = float(existing_pos["quantity"])
                    existing_entry = float(existing_pos["entry_price"])
                    close_px = effective_px or existing_entry
                    if exec_qty >= existing_qty - 1e-12:
                        db.close_execution_position(
                            position_key=position_key,
                            exit_price=close_px,
                            db_path=self._db_path,
                        )
                    else:
                        rem_qty = existing_qty - exec_qty
                        order_realized_pnl = (
                            (existing_entry - close_px) * exec_qty
                            if request.direction == "SHORT"
                            else (close_px - existing_entry) * exec_qty
                        )
                        db.upsert_execution_position(
                            position_key=position_key,
                            exchange=profile.exchange,
                            ccxt_exchange_id=ccxt_exchange_id,
                            market_type=request.market_type,
                            mode="live",
                            symbol=compact_symbol,
                            ccxt_symbol=ccxt_symbol,
                            direction=request.direction,
                            status="OPEN",
                            quantity=rem_qty,
                            entry_price=existing_entry,
                            notional_usd=rem_qty * existing_entry,
                            stop_loss=existing_pos.get("stop_loss"),
                            take_profit=existing_pos.get("take_profit"),
                            leverage=existing_pos.get("leverage"),
                            client_order_id=existing_pos.get("client_order_id"),
                            db_path=self._db_path,
                        )
            elif effective_px is not None:
                db.upsert_execution_position(
                    position_key=position_key,
                    exchange=profile.exchange,
                    ccxt_exchange_id=ccxt_exchange_id,
                    market_type=request.market_type,
                    mode="live",
                    symbol=compact_symbol,
                    ccxt_symbol=ccxt_symbol,
                    direction=request.direction,
                    status="OPEN",
                    quantity=exec_qty,
                    entry_price=effective_px,
                    notional_usd=float(notional or (exec_qty * effective_px)),
                    stop_loss=request.stop_loss,
                    take_profit=request.take_profit,
                    leverage=request.leverage,
                    client_order_id=client_order_id,
                    db_path=self._db_path,
                )

            saved = db.save_or_update_order(
                client_order_id=client_order_id,
                exchange_order_id=exchange_order_id,
                exchange=profile.exchange,
                ccxt_exchange_id=ccxt_exchange_id,
                market_type=request.market_type,
                mode="live",
                symbol=compact_symbol,
                ccxt_symbol=ccxt_symbol,
                direction=request.direction,
                side=side,
                order_type=request.order_type,
                status=status,
                quantity=exec_qty,
                entry_price=resolved_price,
                executed_price=effective_px,
                notional_usd=notional,
                stop_loss=request.stop_loss,
                take_profit=request.take_profit,
                leverage=request.leverage,
                sl_order_id=sl_order_id,
                tp_order_id=tp_order_id,
                realized_pnl_usd=order_realized_pnl,
                reason=request.reason,
                raw_response={
                    "entry": primary_resp,
                    "protective": protective_responses,
                    "warnings": warnings,
                },
                db_path=self._db_path,
            )

            msg = (
                "; ".join(warnings)
                if warnings
                else f"Live order routed via CCXT ({ccxt_exchange_id})."
            )
            response = self._order_dict_to_response(saved, idempotent_replay=False, message=msg)
            self._publish_order_event(response)
            return response
        finally:
            await self._close_client(client)

    async def _place_protective_orders(
        self,
        *,
        client: Any,
        market_type: str,
        direction: str,
        ccxt_symbol: str,
        filled_qty: float,
        stop_loss: Optional[float],
        take_profit: Optional[float],
    ) -> tuple[Optional[str], Optional[str], Dict[str, Any], List[str]]:
        close_side = resolve_order_side(direction, reduce_only=True)
        sl_order_id: Optional[str] = None
        tp_order_id: Optional[str] = None
        responses: Dict[str, Any] = {}
        warnings: List[str] = []

        if market_type == "swap":
            qty = _to_precision_float(client, "amount_to_precision", ccxt_symbol, filled_qty)
            if stop_loss is not None:
                sl_px = _to_precision_float(client, "price_to_precision", ccxt_symbol, stop_loss)
                sl_resp = await client.create_order(
                    ccxt_symbol,
                    "market",
                    close_side,
                    qty,
                    None,
                    {"reduceOnly": True, "triggerPrice": sl_px},
                )
                responses["stop_loss"] = sl_resp
                sl_order_id = str(sl_resp.get("id")) if isinstance(sl_resp, dict) and sl_resp.get("id") else None

            if take_profit is not None:
                tp_px = _to_precision_float(client, "price_to_precision", ccxt_symbol, take_profit)
                tp_resp = await client.create_order(
                    ccxt_symbol,
                    "market",
                    close_side,
                    qty,
                    None,
                    {"reduceOnly": True, "triggerPrice": tp_px},
                )
                responses["take_profit"] = tp_resp
                tp_order_id = str(tp_resp.get("id")) if isinstance(tp_resp, dict) and tp_resp.get("id") else None
            return sl_order_id, tp_order_id, responses, warnings

        # Spot market: never send reduceOnly; clamp protective size to free base balance.
        spot_qty = filled_qty
        if hasattr(client, "fetch_balance"):
            try:
                balance = await client.fetch_balance()
                base_ccy = ccxt_symbol.split("/", 1)[0]
                free_base = _extract_free_base_balance(balance, base_ccy)
                if free_base is not None and free_base > 0:
                    spot_qty = min(filled_qty, free_base)
            except Exception as exc:
                warnings.append(f"spot fetch_balance skipped: {exc}")

        qty = _to_precision_float(client, "amount_to_precision", ccxt_symbol, spot_qty)

        supports_oco = bool(getattr(client, "has", {}).get("createOCOOrder")) and callable(
            getattr(client, "create_oco_order", None)
        )
        if supports_oco and stop_loss is not None and take_profit is not None:
            sl_px = _to_precision_float(client, "price_to_precision", ccxt_symbol, stop_loss)
            tp_px = _to_precision_float(client, "price_to_precision", ccxt_symbol, take_profit)
            try:
                oco_resp = await client.create_oco_order(
                    ccxt_symbol, close_side, qty, tp_px, sl_px, sl_px
                )
                responses["oco"] = oco_resp
                if isinstance(oco_resp, dict) and oco_resp.get("id"):
                    oco_id = str(oco_resp["id"])
                    sl_order_id = oco_id
                    tp_order_id = oco_id
                return sl_order_id, tp_order_id, responses, warnings
            except Exception as exc:
                warnings.append(f"spot OCO fallback to separate protective orders: {exc}")

        if stop_loss is not None:
            sl_px = _to_precision_float(client, "price_to_precision", ccxt_symbol, stop_loss)
            sl_resp = await client.create_order(
                ccxt_symbol,
                "market",
                close_side,
                qty,
                None,
                {"triggerPrice": sl_px},
            )
            responses["stop_loss"] = sl_resp
            sl_order_id = str(sl_resp.get("id")) if isinstance(sl_resp, dict) and sl_resp.get("id") else None

        if take_profit is not None:
            tp_px = _to_precision_float(client, "price_to_precision", ccxt_symbol, take_profit)
            try:
                tp_resp = await client.create_order(
                    ccxt_symbol,
                    "limit",
                    close_side,
                    qty,
                    tp_px,
                    {},
                )
                responses["take_profit"] = tp_resp
                tp_order_id = str(tp_resp.get("id")) if isinstance(tp_resp, dict) and tp_resp.get("id") else None
            except Exception as exc:
                warnings.append(f"spot take_profit skipped due to balance/exchange constraint: {exc}")

        return sl_order_id, tp_order_id, responses, warnings

    async def flatten_positions(
        self,
        request: Optional[FlattenPositionsRequest] = None,
    ) -> List[Dict[str, Any]]:
        """Close all matching open positions in paper or live mode."""
        req = request or FlattenPositionsRequest()
        risk_cfg = resolve_risk_config()
        mode = (req.mode or risk_cfg.execution_mode).strip().lower()
        norm_exchange = resolve_exchange_profile(req.exchange).exchange if req.exchange else None
        norm_symbol = normalize_compact_symbol(req.symbol) if req.symbol else None

        if mode == "paper":
            closed_items = self._paper_ledger.flatten_positions(
                exchange=norm_exchange,
                market_type=req.market_type,
                symbol=norm_symbol,
                exit_price=req.exit_price,
            )
            self._publish_flatten_event(
                mode="paper",
                exchange=norm_exchange,
                market_type=req.market_type,
                symbol=norm_symbol,
                closed_items=closed_items,
            )
            return closed_items

        if mode != "live":
            raise RiskViolationError(f"Unsupported execution mode: {mode!r}.")

        open_positions = db.list_execution_positions(
            status="OPEN",
            exchange=norm_exchange,
            market_type=req.market_type,
            mode="live",
            symbol=norm_symbol,
            limit=1000,
            db_path=self._db_path,
        )
        closed_items: List[Dict[str, Any]] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        for pos in open_positions:
            profile = resolve_exchange_profile(pos["exchange"])
            ccxt_exchange_id = profile.ccxt_id_for(pos["market_type"])
            creds = self._risk_guard.validate_live_gate(
                exchange=profile.exchange,
                ccxt_exchange_id=ccxt_exchange_id,
                mode="live",
                risk_cfg=risk_cfg,
            )
            ccxt_symbol = pos.get("ccxt_symbol") or to_ccxt_symbol(
                pos["symbol"],
                market_type=pos["market_type"],
                quote=profile.default_quote,
            )
            close_cid = f"flatten-{uuid.uuid4().hex[:14]}"
            close_side = resolve_order_side(pos["direction"], reduce_only=True)
            client: Any = None
            try:
                client = await self._build_client(
                    ccxt_exchange_id=ccxt_exchange_id,
                    market_type=pos["market_type"],
                    profile=profile,
                    credentials=creds,
                )
                await client.load_markets()
                qty = _to_precision_float(
                    client, "amount_to_precision", ccxt_symbol, float(pos["quantity"])
                )
                params: Dict[str, Any] = {"clientOrderId": close_cid}
                if pos["market_type"] == "swap":
                    params["reduceOnly"] = True

                close_resp = await client.create_order(
                    ccxt_symbol,
                    "market",
                    close_side,
                    qty,
                    None,
                    params,
                )
                ex_id, status, exec_px, exec_qty = _extract_order_fill(
                    close_resp, req.exit_price or float(pos["entry_price"]), qty
                )
                close_px = exec_px or req.exit_price or float(pos["entry_price"])
                closed = db.close_execution_position(
                    position_key=pos["position_key"],
                    exit_price=close_px,
                    closed_at=now_iso,
                    db_path=self._db_path,
                )
                db.save_or_update_order(
                    client_order_id=close_cid,
                    exchange_order_id=ex_id,
                    exchange=profile.exchange,
                    ccxt_exchange_id=ccxt_exchange_id,
                    market_type=pos["market_type"],
                    mode="live",
                    symbol=pos["symbol"],
                    ccxt_symbol=ccxt_symbol,
                    direction=pos["direction"],
                    side=close_side,
                    order_type="market",
                    status=status,
                    quantity=exec_qty,
                    entry_price=close_px,
                    executed_price=close_px,
                    notional_usd=exec_qty * close_px,
                    reason="flatten_positions",
                    raw_response=close_resp,
                    db_path=self._db_path,
                )
                if closed is not None:
                    closed_items.append(closed)
            finally:
                await self._close_client(client)

        self._publish_flatten_event(
            mode="live",
            exchange=norm_exchange,
            market_type=req.market_type,
            symbol=norm_symbol,
            closed_items=closed_items,
        )
        return closed_items

    def get_status(self) -> ExecutionStatusResponse:
        """Return live execution router state, risk guard thresholds, and ledger summary."""
        cfg = resolve_risk_config()
        settings = core_config.get_settings()
        with suppress(Exception):
            scanner_settings = core_config.get_scanner_settings()
            default_exchange = str(scanner_settings.get("default_exchange") or settings.default_exchange)
            default_market = str(scanner_settings.get("default_market_type") or settings.default_market_type)
        if "default_exchange" not in locals():
            default_exchange = settings.default_exchange
            default_market = settings.default_market_type

        if default_market not in ("swap", "spot"):
            default_market = "swap"

        open_positions = db.list_execution_positions(
            status="OPEN",
            mode=cfg.execution_mode,
            limit=100,
            db_path=self._db_path,
        )
        recent_orders = db.list_execution_orders(
            limit=50,
            mode=cfg.execution_mode,
            db_path=self._db_path,
        )
        daily_pnl = db.get_daily_realized_pnl_usd(
            mode=cfg.execution_mode,
            db_path=self._db_path,
        )
        tripped = cfg.max_daily_loss_usd > 0 and daily_pnl <= -abs(cfg.max_daily_loss_usd)

        return ExecutionStatusResponse(
            execution_mode=cfg.execution_mode,  # type: ignore[arg-type]
            live_trading_confirmed=cfg.live_trading_confirmed,
            default_exchange=default_exchange,
            default_market_type=default_market,  # type: ignore[arg-type]
            open_positions_count=len(open_positions),
            daily_realized_pnl_usd=daily_pnl,
            max_open_positions=cfg.max_open_positions,
            max_notional_usd=cfg.max_notional_usd,
            max_risk_per_trade_pct=cfg.max_risk_per_trade_pct,
            max_daily_loss_usd=cfg.max_daily_loss_usd,
            circuit_breaker_tripped=tripped,
            supported_ccxt_exchanges_count=len(ccxt.exchanges),
            featured_exchanges=list_featured_profiles(),
            open_positions=open_positions,
            recent_orders=recent_orders,
        )


_execution_router: Optional[MultiExchangeOrderRouter] = None


def get_execution_router() -> MultiExchangeOrderRouter:
    """Return the process-wide singleton MultiExchangeOrderRouter."""
    global _execution_router
    if _execution_router is None:
        _execution_router = MultiExchangeOrderRouter()
    return _execution_router


def reset_execution_router() -> None:
    """Reset the singleton MultiExchangeOrderRouter instance (primarily for tests)."""
    global _execution_router
    _execution_router = None
