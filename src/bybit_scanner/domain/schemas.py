"""Pydantic v2 domain and API payload schemas."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class SignalEvaluation(BaseModel):
    """Structured AI or deterministic confluence assessment for a trading signal."""

    symbol: str
    direction: Literal["LONG", "SHORT"]
    pattern: str
    confidence: float = Field(ge=0.0, le=1.0)
    structural_verdict: Literal["CONFIRMED", "WATCH", "REJECTED"]
    summary: str
    risk_note: str
    model: str = "gemini-3.8-flash"
    mode: Literal["live", "deterministic_fallback"] = "deterministic_fallback"


class SettingsUpdateRequest(BaseModel):
    """Payload for updating persistent scanner settings."""

    model_config = ConfigDict(extra="ignore")

    parity: Optional[str] = None
    min_leverage: Optional[int] = Field(default=None, ge=1, le=200)
    min_volume: Optional[int] = Field(default=None, ge=0)
    max_volume: Optional[int] = Field(default=None, ge=0)
    zigzag_period: Optional[int] = Field(default=None, ge=2, le=100)
    period_1: Optional[str] = None
    period_2: Optional[str] = None
    wait_time: Optional[int] = Field(default=None, ge=1, le=86400)
    mtf_enabled: Optional[bool] = None
    ws_trigger_enabled: Optional[bool] = None
    strategy_version: Optional[Literal["v1", "v2", "v3"]] = None
    trailing_stop_enabled: Optional[bool] = None
    auto_execute_signals: Optional[bool] = None
    default_exchange: Optional[str] = None
    default_market_type: Optional[Literal["swap", "spot"]] = None


class EvaluateSignalRequest(BaseModel):
    """Payload for Gemini 3.8 Flash signal confluence evaluation."""

    model_config = ConfigDict(extra="allow")

    symbol: str
    direction: Literal["LONG", "SHORT"] = "LONG"
    period: str = "15m"
    price: Optional[float] = Field(default=None, gt=0)
    stop_loss: Optional[float] = Field(default=None, gt=0)
    take_profit: Optional[float] = Field(default=None, gt=0)
    risk_reward: Optional[float] = Field(default=None, ge=0)
    pattern: Optional[str] = None
    reason: Optional[str] = None
    fib_levels: Optional[Dict[str, Any]] = None


class BacktestRequest(BaseModel):
    """Payload for running a non-repainting ZigZag-Fibonacci backtest."""

    symbol: Optional[str] = "BTCUSDT"
    period: str = "15m"
    htf_period: Optional[str] = None
    zigzag_period: int = Field(default=10, ge=2, le=100)
    initial_capital: float = Field(default=10_000.0, gt=0)
    position_size_pct: float = Field(default=1.0, gt=0, le=1.0)
    fee_bps: float = Field(default=5.5, ge=0.0, le=500.0)
    slippage_bps: float = Field(default=2.0, ge=0.0, le=500.0)
    allow_long: bool = True
    allow_short: bool = True
    max_bars_in_trade: Optional[int] = Field(default=None, ge=1, le=5000)
    candle_count: int = Field(default=300, ge=30, le=5000)
    seed: int = 42
    use_synthetic: bool = True
    strategy_version: Literal["v1", "v2", "v3"] = "v3"
    trailing_stop_enabled: bool = True
    breakeven_r: Optional[float] = Field(default=None, ge=0.0, le=20.0)
    chandelier_atr_mult: Optional[float] = Field(default=None, gt=0.0, le=20.0)
    delayed_entry: Optional[bool] = None
    trailing_entry_offset_pct: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    entry_delay_bars: Optional[int] = Field(default=None, ge=0, le=50)
    macro_regime_enabled: Optional[bool] = None
    adx_min: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    candles: Optional[Any] = None


class WalkForwardRequest(BaseModel):
    """Payload for running out-of-sample walk-forward validation."""

    symbol: Optional[str] = "BTCUSDT"
    period: str = "15m"
    htf_period: Optional[str] = None
    zigzag_period: int = Field(default=10, ge=2, le=100)
    zigzag_candidates: Optional[List[int]] = None
    initial_capital: float = Field(default=10_000.0, gt=0)
    position_size_pct: float = Field(default=1.0, gt=0, le=1.0)
    fee_bps: float = Field(default=5.5, ge=0.0, le=500.0)
    slippage_bps: float = Field(default=2.0, ge=0.0, le=500.0)
    train_bars: int = Field(default=180, ge=30, le=5000)
    test_bars: int = Field(default=60, ge=15, le=2000)
    step_bars: Optional[int] = Field(default=None, ge=10, le=2000)
    candle_count: int = Field(default=600, ge=60, le=5000)
    seed: int = 42
    use_synthetic: bool = True
    strategy_version: Literal["v1", "v2", "v3"] = "v3"
    trailing_stop_enabled: bool = True
    breakeven_r: Optional[float] = Field(default=None, ge=0.0, le=20.0)
    chandelier_atr_mult: Optional[float] = Field(default=None, gt=0.0, le=20.0)
    delayed_entry: Optional[bool] = None
    trailing_entry_offset_pct: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    entry_delay_bars: Optional[int] = Field(default=None, ge=0, le=50)
    macro_regime_enabled: Optional[bool] = None
    adx_min: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    candles: Optional[Any] = None


class StreamStartRequest(BaseModel):
    """Optional configuration for starting Bybit WebSocket streams."""

    topics: Optional[List[str]] = None
    testnet: Optional[bool] = None


class OrderExecutionRequest(BaseModel):
    """Payload for routing an order through the multi-exchange execution engine."""

    model_config = ConfigDict(extra="ignore")

    symbol: str
    direction: Literal["LONG", "SHORT"]
    exchange: str = "bybit"
    market_type: Literal["swap", "spot"] = "swap"
    order_type: Literal["market", "limit"] = "market"
    quantity: Optional[float] = Field(default=None, gt=0)
    notional_usd: Optional[float] = Field(default=None, gt=0)
    entry_price: Optional[float] = Field(default=None, gt=0)
    stop_loss: Optional[float] = Field(default=None, gt=0)
    take_profit: Optional[float] = Field(default=None, gt=0)
    leverage: Optional[int] = Field(default=None, ge=1, le=200)
    account_equity_usd: Optional[float] = Field(default=None, gt=0)
    client_order_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    mode: Optional[Literal["paper", "live"]] = None
    reduce_only: bool = False
    reason: Optional[str] = None


class OrderExecutionResponse(BaseModel):
    """Structured execution result returned by the order router."""

    client_order_id: str
    exchange_order_id: Optional[str] = None
    exchange: str
    ccxt_exchange_id: str
    market_type: Literal["swap", "spot"]
    mode: Literal["paper", "live"]
    symbol: str
    ccxt_symbol: str
    direction: Literal["LONG", "SHORT"]
    side: Literal["buy", "sell"]
    order_type: Literal["market", "limit"]
    status: str
    quantity: float
    entry_price: Optional[float] = None
    executed_price: Optional[float] = None
    notional_usd: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    leverage: Optional[int] = None
    sl_order_id: Optional[str] = None
    tp_order_id: Optional[str] = None
    idempotent_replay: bool = False
    message: Optional[str] = None
    created_at: str


class ExchangeProfileInfo(BaseModel):
    """Metadata describing a supported CCXT exchange execution profile."""

    exchange: str
    display_name: str
    featured: bool = False
    swap_ccxt_id: Optional[str] = None
    spot_ccxt_id: Optional[str] = None
    supports_swap: bool = True
    supports_spot: bool = True
    requires_password: bool = False
    credentials_configured: bool = False
    sandbox_configured: bool = False
    default_quote: str = "USDT"


class ExecutionStatusResponse(BaseModel):
    """Live execution router posture, risk guardrails, and open positions summary."""

    execution_mode: Literal["paper", "live"]
    live_trading_confirmed: bool
    default_exchange: str
    default_market_type: Literal["swap", "spot"]
    open_positions_count: int = 0
    daily_realized_pnl_usd: float = 0.0
    max_open_positions: int
    max_notional_usd: float
    max_risk_per_trade_pct: float
    max_daily_loss_usd: float
    circuit_breaker_tripped: bool = False
    supported_ccxt_exchanges_count: int
    featured_exchanges: List[ExchangeProfileInfo] = Field(default_factory=list)
    open_positions: List[Dict[str, Any]] = Field(default_factory=list)
    recent_orders: List[Dict[str, Any]] = Field(default_factory=list)


class FlattenPositionsRequest(BaseModel):
    """Payload for flattening open execution positions matching optional filters."""

    model_config = ConfigDict(extra="ignore")

    exchange: Optional[str] = None
    market_type: Optional[Literal["swap", "spot"]] = None
    symbol: Optional[str] = None
    mode: Optional[Literal["paper", "live"]] = None
    exit_price: Optional[float] = Field(default=None, gt=0)


class ReconcileRequest(BaseModel):
    """Optional scope filters for triggering execution state reconciliation."""

    model_config = ConfigDict(extra="ignore")

    exchange: Optional[str] = None
    mode: Optional[Literal["paper", "live"]] = None
    symbol: Optional[str] = None
    dry_run: bool = False


class PrivateStreamActionRequest(BaseModel):
    """Optional payload for controlling the Bybit V5 private WebSocket stream."""

    model_config = ConfigDict(extra="ignore")

    topics: Optional[List[str]] = None
    testnet: Optional[bool] = None


class V3SymbolProfileUpdateRequest(BaseModel):
    """Payload for updating dynamic per-symbol Strategy v3 tuning parameters."""

    model_config = ConfigDict(extra="ignore")

    zigzag_period: Optional[int] = Field(default=None, ge=2, le=100)
    breakeven_r: Optional[float] = Field(default=None, ge=0.0, le=20.0)
    chandelier_atr_mult: Optional[float] = Field(default=None, gt=0.0, le=20.0)
    delayed_entry: Optional[bool] = None
    trailing_entry_offset_pct: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    entry_delay_bars: Optional[int] = Field(default=None, ge=0, le=50)
    macro_regime_enabled: Optional[bool] = None
    adx_min: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    min_risk_reward: Optional[float] = Field(default=None, ge=0.5, le=20.0)
    atr_sl_pad: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    tp_fib_extension: Optional[float] = Field(default=None, gt=0.0, le=10.0)
    enabled: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=256)
