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
    strategy_version: Optional[Literal["v1", "v2"]] = None
    trailing_stop_enabled: Optional[bool] = None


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
    strategy_version: Literal["v1", "v2"] = "v2"
    trailing_stop_enabled: bool = True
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
    strategy_version: Literal["v1", "v2"] = "v2"
    trailing_stop_enabled: bool = True
    candles: Optional[Any] = None


class StreamStartRequest(BaseModel):
    """Optional configuration for starting Bybit WebSocket streams."""

    topics: Optional[List[str]] = None
    testnet: Optional[bool] = None
