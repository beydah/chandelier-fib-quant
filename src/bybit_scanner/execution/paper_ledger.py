"""SQLite-backed paper execution ledger for simulated multi-exchange trading."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from bybit_scanner.core import database as db
from bybit_scanner.domain.schemas import OrderExecutionRequest, OrderExecutionResponse
from bybit_scanner.execution.profiles import ExchangeProfile
from bybit_scanner.execution.risk_guard import RiskEvaluation, RiskViolationError


def build_position_key(
    mode: str,
    exchange: str,
    market_type: str,
    symbol: str,
    direction: str,
) -> str:
    """Build canonical unique key for an execution position."""
    return (
        f"{mode.strip().lower()}:{exchange.strip().lower()}:"
        f"{market_type.strip().lower()}:{symbol.strip().upper()}:{direction.strip().upper()}"
    )


def resolve_order_side(direction: str, reduce_only: bool) -> str:
    """Map position direction and reduce_only flag to CCXT buy/sell side."""
    norm_dir = str(direction).strip().upper()
    if reduce_only:
        return "sell" if norm_dir == "LONG" else "buy"
    return "buy" if norm_dir == "LONG" else "sell"


class PaperLedger:
    """Persists simulated paper orders and positions in SQLite with zero network I/O."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._db_path = db_path

    def execute_order(
        self,
        *,
        request: OrderExecutionRequest,
        profile: ExchangeProfile,
        compact_symbol: str,
        ccxt_symbol: str,
        client_order_id: str,
        evaluation: RiskEvaluation,
    ) -> OrderExecutionResponse:
        """Simulate order fill and update SQLite paper ledger state."""
        qty = float(evaluation.quantity or 0.0)
        if qty <= 0:
            raise RiskViolationError("Paper order quantity must be strictly positive.")

        executed_price = evaluation.entry_price
        if executed_price is None or executed_price <= 0:
            raise RiskViolationError(
                "entry_price is required for paper execution when price cannot be derived."
            )

        notional = float(evaluation.notional_usd or (qty * executed_price))
        side = resolve_order_side(request.direction, request.reduce_only)
        ccxt_exchange_id = profile.ccxt_id_for(request.market_type)
        exchange_order_id = f"paper-{uuid.uuid4().hex[:12]}"
        sl_order_id = (
            f"paper-sl-{uuid.uuid4().hex[:10]}"
            if request.stop_loss is not None and not request.reduce_only
            else None
        )
        tp_order_id = (
            f"paper-tp-{uuid.uuid4().hex[:10]}"
            if request.take_profit is not None and not request.reduce_only
            else None
        )

        position_key = build_position_key(
            mode="paper",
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
                    mode="paper",
                    symbol=compact_symbol,
                    limit=100,
                    db_path=self._db_path,
                )
                if pos["position_key"] == position_key
            ]
            if not open_matches:
                raise RiskViolationError(
                    f"No open paper position found to reduce for {position_key}."
                )
            existing_pos = open_matches[0]
            existing_qty = float(existing_pos["quantity"])
            existing_entry = float(existing_pos["entry_price"])
            if qty >= existing_qty - 1e-12:
                db.close_execution_position(
                    position_key=position_key,
                    exit_price=executed_price,
                    db_path=self._db_path,
                )
            else:
                remaining_qty = existing_qty - qty
                if request.direction == "SHORT":
                    order_realized_pnl = (existing_entry - executed_price) * qty
                else:
                    order_realized_pnl = (executed_price - existing_entry) * qty
                db.upsert_execution_position(
                    position_key=position_key,
                    exchange=profile.exchange,
                    ccxt_exchange_id=ccxt_exchange_id,
                    market_type=request.market_type,
                    mode="paper",
                    symbol=compact_symbol,
                    ccxt_symbol=ccxt_symbol,
                    direction=request.direction,
                    status="OPEN",
                    quantity=remaining_qty,
                    entry_price=existing_entry,
                    notional_usd=remaining_qty * existing_entry,
                    stop_loss=existing_pos.get("stop_loss"),
                    take_profit=existing_pos.get("take_profit"),
                    leverage=existing_pos.get("leverage"),
                    client_order_id=existing_pos.get("client_order_id"),
                    db_path=self._db_path,
                )
        else:
            existing_open = [
                pos
                for pos in db.list_execution_positions(
                    status="OPEN",
                    exchange=profile.exchange,
                    market_type=request.market_type,
                    mode="paper",
                    symbol=compact_symbol,
                    limit=100,
                    db_path=self._db_path,
                )
                if pos["position_key"] == position_key
            ]
            if existing_open:
                prev = existing_open[0]
                prev_qty = float(prev["quantity"])
                prev_notional = float(prev["notional_usd"])
                combined_qty = prev_qty + qty
                combined_notional = prev_notional + notional
                avg_entry = combined_notional / combined_qty if combined_qty > 0 else executed_price
                db.upsert_execution_position(
                    position_key=position_key,
                    exchange=profile.exchange,
                    ccxt_exchange_id=ccxt_exchange_id,
                    market_type=request.market_type,
                    mode="paper",
                    symbol=compact_symbol,
                    ccxt_symbol=ccxt_symbol,
                    direction=request.direction,
                    status="OPEN",
                    quantity=combined_qty,
                    entry_price=avg_entry,
                    notional_usd=combined_notional,
                    stop_loss=request.stop_loss if request.stop_loss is not None else prev.get("stop_loss"),
                    take_profit=request.take_profit if request.take_profit is not None else prev.get("take_profit"),
                    leverage=request.leverage if request.leverage is not None else prev.get("leverage"),
                    client_order_id=client_order_id,
                    db_path=self._db_path,
                )
            else:
                db.upsert_execution_position(
                    position_key=position_key,
                    exchange=profile.exchange,
                    ccxt_exchange_id=ccxt_exchange_id,
                    market_type=request.market_type,
                    mode="paper",
                    symbol=compact_symbol,
                    ccxt_symbol=ccxt_symbol,
                    direction=request.direction,
                    status="OPEN",
                    quantity=qty,
                    entry_price=executed_price,
                    notional_usd=notional,
                    stop_loss=request.stop_loss,
                    take_profit=request.take_profit,
                    leverage=request.leverage,
                    client_order_id=client_order_id,
                    db_path=self._db_path,
                )

        saved_order = db.save_or_update_order(
            client_order_id=client_order_id,
            exchange_order_id=exchange_order_id,
            exchange=profile.exchange,
            ccxt_exchange_id=ccxt_exchange_id,
            market_type=request.market_type,
            mode="paper",
            symbol=compact_symbol,
            ccxt_symbol=ccxt_symbol,
            direction=request.direction,
            side=side,
            order_type=request.order_type,
            status="filled",
            quantity=qty,
            entry_price=executed_price,
            executed_price=executed_price,
            notional_usd=notional,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            leverage=request.leverage,
            sl_order_id=sl_order_id,
            tp_order_id=tp_order_id,
            realized_pnl_usd=order_realized_pnl,
            reason=request.reason,
            raw_response={
                "paper": True,
                "exchange_order_id": exchange_order_id,
                "sl_order_id": sl_order_id,
                "tp_order_id": tp_order_id,
            },
            db_path=self._db_path,
        )

        return OrderExecutionResponse(
            client_order_id=saved_order["client_order_id"],
            exchange_order_id=saved_order["exchange_order_id"],
            exchange=saved_order["exchange"],
            ccxt_exchange_id=saved_order["ccxt_exchange_id"] or ccxt_exchange_id,
            market_type=saved_order["market_type"],
            mode="paper",
            symbol=saved_order["symbol"],
            ccxt_symbol=saved_order["ccxt_symbol"] or ccxt_symbol,
            direction=saved_order["direction"],
            side=saved_order["side"],
            order_type=saved_order["order_type"],
            status=saved_order["status"],
            quantity=float(saved_order["quantity"]),
            entry_price=saved_order["entry_price"],
            executed_price=saved_order["executed_price"],
            notional_usd=saved_order["notional_usd"],
            stop_loss=saved_order["stop_loss"],
            take_profit=saved_order["take_profit"],
            leverage=saved_order["leverage"],
            sl_order_id=saved_order["sl_order_id"],
            tp_order_id=saved_order["tp_order_id"],
            idempotent_replay=False,
            message="Paper order executed in local SQLite ledger.",
            created_at=saved_order["created_at"],
        )

    def flatten_positions(
        self,
        *,
        exchange: Optional[str] = None,
        market_type: Optional[str] = None,
        symbol: Optional[str] = None,
        exit_price: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Close all matching open paper positions and log closing orders."""
        open_positions = db.list_execution_positions(
            status="OPEN",
            exchange=exchange,
            market_type=market_type,
            mode="paper",
            symbol=symbol,
            limit=1000,
            db_path=self._db_path,
        )
        closed_items: List[Dict[str, Any]] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        for pos in open_positions:
            close_px = float(exit_price) if exit_price is not None else float(pos["entry_price"])
            closed = db.close_execution_position(
                position_key=pos["position_key"],
                exit_price=close_px,
                closed_at=now_iso,
                db_path=self._db_path,
            )
            if closed is None:
                continue

            close_cid = f"flatten-{uuid.uuid4().hex[:14]}"
            close_side = resolve_order_side(pos["direction"], reduce_only=True)
            db.save_or_update_order(
                client_order_id=close_cid,
                exchange_order_id=f"paper-close-{uuid.uuid4().hex[:10]}",
                exchange=pos["exchange"],
                ccxt_exchange_id=pos.get("ccxt_exchange_id"),
                market_type=pos["market_type"],
                mode="paper",
                symbol=pos["symbol"],
                ccxt_symbol=pos.get("ccxt_symbol"),
                direction=pos["direction"],
                side=close_side,
                order_type="market",
                status="filled",
                quantity=float(pos["quantity"]),
                entry_price=close_px,
                executed_price=close_px,
                notional_usd=float(pos["quantity"]) * close_px,
                reason="flatten_positions",
                raw_response={"flatten": True, "position_key": pos["position_key"]},
                db_path=self._db_path,
            )
            closed_items.append(closed)

        return closed_items
