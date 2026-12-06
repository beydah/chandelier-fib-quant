"""Pre-trade risk guardrails, live-trading safety gate, and position sizing engine."""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any, Dict, Optional

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.domain.schemas import OrderExecutionRequest
from bybit_scanner.execution.profiles import ExchangeProfile


class RiskViolationError(ValueError):
    """Raised when an execution request violates any pre-trade safety or risk rule."""


@dataclass(frozen=True)
class RuntimeRiskConfig:
    """Resolved runtime execution mode and risk thresholds."""

    execution_mode: str
    live_trading_confirmed: bool
    max_open_positions: int
    max_notional_usd: float
    max_risk_per_trade_pct: float
    max_daily_loss_usd: float


@dataclass(frozen=True)
class RiskEvaluation:
    """Validated and sized execution parameters approved by RiskGuard."""

    mode: str
    quantity: Optional[float]
    entry_price: Optional[float]
    notional_usd: Optional[float]
    risk_usd: Optional[float]
    open_positions_count: int
    daily_realized_pnl_usd: float
    credentials: Dict[str, Optional[str]]


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return bool(default)
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _parse_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return int(default)
    return int(raw.strip())


def _parse_float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return float(default)
    return float(raw.strip())


def resolve_risk_config() -> RuntimeRiskConfig:
    """Resolve active execution and risk settings, honoring live env overrides."""
    settings = core_config.get_settings()
    env_mode = os.getenv("EXECUTION_MODE")
    exec_mode = (env_mode if env_mode is not None else settings.execution_mode).strip().lower()
    if exec_mode not in ("paper", "live"):
        exec_mode = "paper"

    return RuntimeRiskConfig(
        execution_mode=exec_mode,
        live_trading_confirmed=_parse_bool_env(
            "LIVE_TRADING_CONFIRMED", settings.live_trading_confirmed
        ),
        max_open_positions=max(1, _parse_int_env("MAX_OPEN_POSITIONS", settings.max_open_positions)),
        max_notional_usd=max(0.0, _parse_float_env("MAX_NOTIONAL_USD", settings.max_notional_usd)),
        max_risk_per_trade_pct=max(
            0.0, _parse_float_env("MAX_RISK_PER_TRADE_PCT", settings.max_risk_per_trade_pct)
        ),
        max_daily_loss_usd=max(
            0.0, _parse_float_env("MAX_DAILY_LOSS_USD", settings.max_daily_loss_usd)
        ),
    )


def _has_valid_credentials(exchange: str, creds: Dict[str, Optional[str]]) -> bool:
    if exchange == "hyperliquid":
        return bool(
            (creds.get("wallet_address") and creds.get("private_key"))
            or (creds.get("api_key") and creds.get("api_secret"))
        )
    return bool(creds.get("api_key") and creds.get("api_secret"))


class RiskGuard:
    """Enforces live safety gates, market constraints, circuit breakers, and sizing."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._db_path = db_path

    def validate_live_gate(
        self,
        exchange: str,
        ccxt_exchange_id: str,
        mode: str,
        risk_cfg: Optional[RuntimeRiskConfig] = None,
    ) -> Dict[str, Optional[str]]:
        """Verify triple live-trading gate: EXECUTION_MODE=live, LIVE_TRADING_CONFIRMED=true, credentials."""
        cfg = risk_cfg or resolve_risk_config()
        creds = core_config.get_exchange_credentials(ccxt_exchange_id)
        if not _has_valid_credentials(exchange, creds) and ccxt_exchange_id != exchange:
            creds = core_config.get_exchange_credentials(exchange)

        if mode != "live":
            return creds

        if cfg.execution_mode != "live":
            raise RiskViolationError(
                "Live execution blocked: EXECUTION_MODE must be set to 'live'."
            )
        if not cfg.live_trading_confirmed:
            raise RiskViolationError(
                "Live execution blocked: LIVE_TRADING_CONFIRMED must be set to true."
            )
        if not _has_valid_credentials(exchange, creds):
            raise RiskViolationError(
                f"Live execution blocked: missing API credentials for exchange {exchange!r} "
                f"(CCXT id {ccxt_exchange_id!r})."
            )
        return creds

    @staticmethod
    def validate_sl_tp(
        direction: str,
        entry_price: Optional[float],
        stop_loss: Optional[float],
        take_profit: Optional[float],
    ) -> None:
        """Validate stop-loss and take-profit ordering relative to entry_price and direction."""
        norm_dir = str(direction).strip().upper()
        if stop_loss is not None and stop_loss <= 0:
            raise RiskViolationError("stop_loss must be strictly positive.")
        if take_profit is not None and take_profit <= 0:
            raise RiskViolationError("take_profit must be strictly positive.")

        if norm_dir == "LONG":
            if entry_price is not None and stop_loss is not None and stop_loss >= entry_price:
                raise RiskViolationError(
                    f"LONG stop_loss ({stop_loss}) must be strictly below entry_price ({entry_price})."
                )
            if entry_price is not None and take_profit is not None and take_profit <= entry_price:
                raise RiskViolationError(
                    f"LONG take_profit ({take_profit}) must be strictly above entry_price ({entry_price})."
                )
            if stop_loss is not None and take_profit is not None and stop_loss >= take_profit:
                raise RiskViolationError(
                    f"LONG stop_loss ({stop_loss}) must be strictly below take_profit ({take_profit})."
                )
        elif norm_dir == "SHORT":
            if entry_price is not None and stop_loss is not None and stop_loss <= entry_price:
                raise RiskViolationError(
                    f"SHORT stop_loss ({stop_loss}) must be strictly above entry_price ({entry_price})."
                )
            if entry_price is not None and take_profit is not None and take_profit >= entry_price:
                raise RiskViolationError(
                    f"SHORT take_profit ({take_profit}) must be strictly below entry_price ({entry_price})."
                )
            if stop_loss is not None and take_profit is not None and stop_loss <= take_profit:
                raise RiskViolationError(
                    f"SHORT stop_loss ({stop_loss}) must be strictly above take_profit ({take_profit})."
                )
        else:
            raise RiskViolationError(f"Unsupported direction: {direction!r}.")

    @staticmethod
    def compute_position_sizing(
        *,
        entry_price: Optional[float],
        stop_loss: Optional[float],
        quantity: Optional[float],
        notional_usd: Optional[float],
        account_equity_usd: Optional[float],
        max_notional_usd: float,
        max_risk_per_trade_pct: float,
        reduce_only: bool = False,
    ) -> tuple[Optional[float], Optional[float], Optional[float]]:
        """Compute and enforce position quantity, notional_usd, and per-trade risk."""
        resolved_qty = float(quantity) if quantity is not None else None
        resolved_notional = float(notional_usd) if notional_usd is not None else None

        if resolved_qty is not None and resolved_qty <= 0:
            raise RiskViolationError("quantity must be strictly positive.")
        if resolved_notional is not None and resolved_notional <= 0:
            raise RiskViolationError("notional_usd must be strictly positive.")

        if reduce_only:
            if resolved_qty is None and resolved_notional is not None and entry_price is not None:
                resolved_qty = resolved_notional / entry_price
            if resolved_notional is None and resolved_qty is not None and entry_price is not None:
                resolved_notional = resolved_qty * entry_price
            return resolved_qty, resolved_notional, None

        if resolved_qty is not None:
            if entry_price is not None:
                resolved_notional = resolved_qty * entry_price
                if max_notional_usd > 0 and resolved_notional > max_notional_usd * 1.0001:
                    raise RiskViolationError(
                        f"Order notional ${resolved_notional:.2f} exceeds max_notional_usd "
                        f"(${max_notional_usd:.2f})."
                    )
        elif resolved_notional is not None:
            if max_notional_usd > 0 and resolved_notional > max_notional_usd * 1.0001:
                raise RiskViolationError(
                    f"Order notional ${resolved_notional:.2f} exceeds max_notional_usd "
                    f"(${max_notional_usd:.2f})."
                )
            if entry_price is not None and entry_price > 0:
                resolved_qty = resolved_notional / entry_price
        else:
            if entry_price is None or stop_loss is None:
                raise RiskViolationError(
                    "Risk-based sizing requires entry_price and stop_loss when quantity and "
                    "notional_usd are omitted."
                )
            stop_distance = abs(entry_price - stop_loss)
            if stop_distance <= 0:
                raise RiskViolationError("stop_loss must differ from entry_price for risk sizing.")
            equity = float(account_equity_usd) if account_equity_usd is not None else 10_000.0
            risk_budget = equity * (max_risk_per_trade_pct / 100.0)
            if risk_budget <= 0:
                raise RiskViolationError("Computed risk budget must be strictly positive.")
            resolved_qty = risk_budget / stop_distance
            resolved_notional = resolved_qty * entry_price
            if max_notional_usd > 0 and resolved_notional > max_notional_usd:
                resolved_notional = max_notional_usd
                resolved_qty = resolved_notional / entry_price

        risk_usd: Optional[float] = None
        if resolved_qty is not None and entry_price is not None and stop_loss is not None:
            risk_usd = resolved_qty * abs(entry_price - stop_loss)
            if account_equity_usd is not None and max_risk_per_trade_pct > 0:
                max_risk_usd = float(account_equity_usd) * (max_risk_per_trade_pct / 100.0)
                if risk_usd > max_risk_usd * 1.0001:
                    raise RiskViolationError(
                        f"Trade risk ${risk_usd:.2f} exceeds {max_risk_per_trade_pct:.2f}% "
                        f"of equity (${max_risk_usd:.2f})."
                    )

        return resolved_qty, resolved_notional, risk_usd

    def validate_and_size(
        self,
        request: OrderExecutionRequest,
        mode: str,
        profile: ExchangeProfile,
        resolved_price: Optional[float] = None,
        risk_cfg: Optional[RuntimeRiskConfig] = None,
        allow_deferred_price: bool = False,
    ) -> RiskEvaluation:
        """Run all pre-trade safety gates, circuit breakers, and sizing checks."""
        cfg = risk_cfg or resolve_risk_config()
        norm_mode = str(mode).strip().lower()
        if norm_mode not in ("paper", "live"):
            raise RiskViolationError(f"Unsupported execution mode: {mode!r}.")

        ccxt_exchange_id = profile.ccxt_id_for(request.market_type)
        creds = self.validate_live_gate(
            exchange=profile.exchange,
            ccxt_exchange_id=ccxt_exchange_id,
            mode=norm_mode,
            risk_cfg=cfg,
        )

        if request.market_type == "spot" and request.direction == "SHORT":
            raise RiskViolationError(
                "SHORT positions are blocked on spot markets; use market_type='swap' for shorts."
            )

        effective_price = resolved_price if resolved_price is not None else request.entry_price
        if (
            effective_price is None
            and request.quantity is not None
            and request.notional_usd is not None
        ):
            effective_price = float(request.notional_usd) / float(request.quantity)

        self.validate_sl_tp(
            direction=request.direction,
            entry_price=effective_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
        )

        open_positions = db.list_execution_positions(
            status="OPEN",
            mode=norm_mode,
            limit=1000,
            db_path=self._db_path,
        )
        open_count = len(open_positions)
        daily_pnl = db.get_daily_realized_pnl_usd(mode=norm_mode, db_path=self._db_path)

        if not request.reduce_only:
            if cfg.max_daily_loss_usd > 0 and daily_pnl <= -abs(cfg.max_daily_loss_usd):
                raise RiskViolationError(
                    f"Daily loss circuit breaker tripped: realized PnL ${daily_pnl:.2f} "
                    f"<= -${abs(cfg.max_daily_loss_usd):.2f}."
                )

            if open_count >= cfg.max_open_positions:
                raise RiskViolationError(
                    f"Maximum open positions reached ({open_count}/{cfg.max_open_positions})."
                )

        if (
            allow_deferred_price
            and effective_price is None
            and request.quantity is None
        ):
            if request.notional_usd is not None and cfg.max_notional_usd > 0:
                if request.notional_usd > cfg.max_notional_usd * 1.0001:
                    raise RiskViolationError(
                        f"Order notional ${request.notional_usd:.2f} exceeds max_notional_usd "
                        f"(${cfg.max_notional_usd:.2f})."
                    )
            elif request.notional_usd is None and request.stop_loss is None:
                raise RiskViolationError(
                    "Risk-based sizing requires stop_loss when quantity and notional_usd are omitted."
                )
            return RiskEvaluation(
                mode=norm_mode,
                quantity=None,
                entry_price=None,
                notional_usd=request.notional_usd,
                risk_usd=None,
                open_positions_count=open_count,
                daily_realized_pnl_usd=daily_pnl,
                credentials=creds,
            )

        qty, notional, risk_usd = self.compute_position_sizing(
            entry_price=effective_price,
            stop_loss=request.stop_loss,
            quantity=request.quantity,
            notional_usd=request.notional_usd,
            account_equity_usd=request.account_equity_usd,
            max_notional_usd=cfg.max_notional_usd,
            max_risk_per_trade_pct=cfg.max_risk_per_trade_pct,
            reduce_only=request.reduce_only,
        )

        if qty is None or qty <= 0:
            raise RiskViolationError("Resolved order quantity must be strictly positive.")

        return RiskEvaluation(
            mode=norm_mode,
            quantity=float(qty),
            entry_price=float(effective_price) if effective_price is not None else None,
            notional_usd=float(notional) if notional is not None else None,
            risk_usd=float(risk_usd) if risk_usd is not None else None,
            open_positions_count=open_count,
            daily_realized_pnl_usd=daily_pnl,
            credentials=creds,
        )

    @staticmethod
    def summarize_circuit_breaker(
        mode: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return current daily PnL and circuit-breaker status without raising."""
        cfg = resolve_risk_config()
        active_mode = (mode or cfg.execution_mode).strip().lower()
        daily_pnl = db.get_daily_realized_pnl_usd(mode=active_mode, db_path=db_path)
        tripped = cfg.max_daily_loss_usd > 0 and daily_pnl <= -abs(cfg.max_daily_loss_usd)
        return {
            "mode": active_mode,
            "daily_realized_pnl_usd": daily_pnl,
            "max_daily_loss_usd": cfg.max_daily_loss_usd,
            "circuit_breaker_tripped": tripped,
        }
