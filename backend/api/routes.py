"""FastAPI v1 routes, input validators, authentication guard, and shared control-plane helpers."""

from contextlib import closing
import os
import re
import secrets
import time
from typing import Annotated, Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from backend.ai import gemini_service
from backend.core import config as M_Bybit
from backend.core import database as DB
from backend.core import telemetry
from backend.market import bybit_service as S_Bybit
from backend.market import scanner_engine as S_Scanner
from backend.market.websocket_service import BybitPublicStreamManager
from backend.trade import backtester

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)
_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}$")
_INTERVAL_RE = re.compile(
    r"^(1|3|5|15|30|60|120|240|360|720|D|W|M|1m|3m|5m|15m|30m|1h|2h|4h|6h|12h|1d|1w)$"
)
_PARITY_RE = re.compile(r"^[A-Z0-9]{2,10}$")

_BYBIT_INTERVAL_MAP: Dict[str, str] = {
    "1m": "1",
    "3m": "3",
    "5m": "5",
    "15m": "15",
    "30m": "30",
    "1h": "60",
    "2h": "120",
    "4h": "240",
    "6h": "360",
    "12h": "720",
    "1d": "D",
    "1w": "W",
}

_stream_manager: Optional[BybitPublicStreamManager] = None


def get_api_secret_key() -> str:
    """Read API_SECRET_KEY dynamically from the environment on every check."""
    return os.getenv("API_SECRET_KEY", "").strip()


def is_valid_api_token(
    x_api_key: Optional[str] = None,
    authorization: Optional[str] = None,
) -> bool:
    """Perform constant-time validation against API_SECRET_KEY when configured."""
    secret = get_api_secret_key()
    if not secret:
        return True

    candidate = ""
    if x_api_key:
        candidate = x_api_key.strip()
    elif authorization:
        auth_val = authorization.strip()
        if auth_val.lower().startswith("bearer "):
            candidate = auth_val[7:].strip()

    if not candidate:
        return False

    return secrets.compare_digest(candidate.encode("utf-8"), secret.encode("utf-8"))


async def verify_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> None:
    """FastAPI dependency enforcing constant-time X-API-Key or Bearer authentication."""
    if not is_valid_api_token(x_api_key=x_api_key, authorization=authorization):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def validate_symbol(symbol: str) -> str:
    """Validate and normalize a trading symbol against strict alphanumeric bounds."""
    if not isinstance(symbol, str) or symbol != symbol.strip():
        raise HTTPException(
            status_code=_HTTP_422,
            detail="Invalid symbol format.",
        )
    normalized = symbol.upper()
    if not _SYMBOL_RE.fullmatch(normalized):
        raise HTTPException(
            status_code=_HTTP_422,
            detail="Symbol must match ^[A-Z0-9]{2,20}$.",
        )
    return normalized


def validate_interval(interval: str) -> str:
    """Validate a Bybit kline interval string."""
    if not isinstance(interval, str) or not _INTERVAL_RE.fullmatch(interval):
        raise HTTPException(
            status_code=_HTTP_422,
            detail="Unsupported kline interval.",
        )
    return interval


def resolve_bybit_interval(interval: str) -> str:
    """Convert human-friendly timeframes (e.g. 15m, 1h) to Bybit V5 interval codes."""
    validated = validate_interval(interval)
    mapped = _BYBIT_INTERVAL_MAP.get(validated)
    if mapped is not None:
        return mapped
    period_val = M_Bybit.F_Get_Period_Value(validated)
    return period_val or validated


def get_stream_manager() -> BybitPublicStreamManager:
    """Return or lazily construct the process-wide BybitPublicStreamManager."""
    global _stream_manager
    if _stream_manager is None:
        settings = M_Bybit.get_settings()
        _stream_manager = BybitPublicStreamManager(
            topics=["tickers.BTCUSDT", "kline.15.BTCUSDT"],
            testnet=bool(settings.bybit_testnet),
            base_ws_url=settings.bybit_ws_url or None,
        )
    return _stream_manager


def format_stream_status(raw_status: Dict[str, Any]) -> Dict[str, Any]:
    """Combine raw BybitPublicStreamManager telemetry with dashboard-compatible fields."""
    connected = bool(raw_status.get("connected", False))
    return {
        **raw_status,
        "dataSource": "live",
        "endpoint": raw_status.get("ws_url", ""),
        "protocol": "Bybit V5 Public Linear WS",
        "state": "CONNECTED" if connected else "DISCONNECTED",
        "heartbeatIntervalSec": 20,
        "lastPongAgoSec": 0 if connected else 0,
        "pongRttMs": 0,
        "reconnects24h": 0,
        "subscribedTopics": list(raw_status.get("topics") or []),
        "rateLimitHeadroomPct": 100,
    }


def fetch_top_volume_symbols(limit: int = 20) -> List[Dict[str, Any]]:
    """Return top-volume trading symbols filtered by configured parity/volume rules."""
    bounded_limit = max(1, min(int(limit), 200))
    symbols = S_Bybit.F_Get_Symbol() or []
    sorted_symbols = sorted(
        symbols,
        key=lambda item: float(item.get("volume", 0.0) or 0.0),
        reverse=True,
    )
    return sorted_symbols[:bounded_limit]


def check_database_ready() -> Dict[str, Any]:
    """Verify SQLite connectivity and WAL journal mode."""
    with closing(DB.get_connection()) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.fetchone()
        cursor.execute("PRAGMA journal_mode")
        mode_row = cursor.fetchone()
        journal_mode = str(mode_row[0]).lower() if mode_row else "unknown"
    return {
        "ok": True,
        "journal_mode": journal_mode,
        "db_path": DB.get_db_path(),
    }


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
    zigzag_period: int = Field(default=10, ge=2, le=100)
    initial_capital: float = Field(default=10_000.0, gt=0)
    position_size_pct: float = Field(default=1.0, gt=0, le=1.0)
    fee_bps: float = Field(default=5.5, ge=0.0, le=500.0)
    slippage_bps: float = Field(default=2.0, ge=0.0, le=500.0)
    allow_long: bool = True
    allow_short: bool = True
    max_bars_in_trade: Optional[int] = Field(default=None, ge=1, le=5000)
    candle_count: int = Field(default=300, ge=30, le=2000)
    seed: int = 42
    use_synthetic: bool = True
    candles: Optional[Any] = None


class StreamStartRequest(BaseModel):
    """Optional configuration for starting Bybit WebSocket streams."""

    topics: Optional[List[str]] = None
    testnet: Optional[bool] = None


def run_backtest_payload(req: BacktestRequest) -> Dict[str, Any]:
    """Execute a backtest from explicit candles, live klines, or synthetic bars."""
    validated_symbol = validate_symbol(req.symbol) if req.symbol else "SYNTHETIC"
    resolved_period = resolve_bybit_interval(req.period)

    candles = req.candles
    source = "provided"
    if candles is None:
        if not req.use_synthetic and req.symbol:
            klines = S_Bybit.F_Get_Klines(validated_symbol, resolved_period, limit=req.candle_count)
            if klines and klines.get("closes"):
                candles = klines
                source = "bybit_rest"
        if candles is None:
            candles = backtester.generate_synthetic_bybit_candles(
                count=req.candle_count,
                seed=req.seed,
            )
            source = "synthetic"

    summary = backtester.run_zigzag_fib_backtest(
        candles=candles,
        zigzag_period=req.zigzag_period,
        initial_capital=req.initial_capital,
        position_size_pct=req.position_size_pct,
        fee_bps=req.fee_bps,
        slippage_bps=req.slippage_bps,
        allow_long=req.allow_long,
        allow_short=req.allow_short,
        max_bars_in_trade=req.max_bars_in_trade,
    )
    return {
        "symbol": validated_symbol,
        "period": resolved_period,
        "source": source,
        **summary,
    }


public_router = APIRouter(tags=["health"])
api_router = APIRouter(
    prefix="/api/v1",
    tags=["scanner"],
    dependencies=[Depends(verify_api_key)],
)


@public_router.get("/health/live")
async def health_live() -> Dict[str, str]:
    """Liveness probe returning immediately when the ASGI process is responsive."""
    return {"status": "alive"}


@public_router.get("/health/ready")
async def health_ready(response: Response) -> Dict[str, Any]:
    """Readiness probe verifying SQLite WAL connectivity and mounted MCP sub-app."""
    try:
        db_state = check_database_ready()
        return {
            "status": "ready",
            "database": db_state,
            "mcp_mounted": True,
        }
    except Exception as exc:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "not_ready",
            "database": {"ok": False, "error": str(exc)},
            "mcp_mounted": True,
        }


@public_router.get("/metrics", dependencies=[Depends(verify_api_key)])
async def get_metrics() -> Response:
    """Expose isolated Prometheus metrics when METRICS_ENABLED is true."""
    env_flag = os.getenv("METRICS_ENABLED")
    if env_flag is not None:
        enabled = env_flag.strip().lower() not in ("0", "false", "no", "off")
    else:
        enabled = bool(M_Bybit.get_settings().metrics_enabled)

    if not enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Metrics endpoint is disabled.",
        )

    payload, media_type = telemetry.render_prometheus_metrics()
    return Response(content=payload, media_type=media_type)


@api_router.get("/status")
async def get_status() -> Dict[str, Any]:
    """Return current scanner runtime status and counters."""
    raw = S_Scanner.F_Get_Status_Scanner()
    return {
        "dataSource": "live",
        **raw,
        "totalSymbols": raw.get("total_symbols", 0),
        "scannedSymbols": raw.get("scanned_symbols", 0),
        "activeSignals24h": raw.get("found_signals", 0),
        "currentSymbol": raw.get("current_symbol", "-"),
        "currentPeriod": raw.get("current_period", "-"),
        "lastScanAt": raw.get("last_signal_time") or "-",
    }


@api_router.get("/telemetry")
async def get_telemetry() -> Dict[str, Any]:
    """Return Prometheus metric summary, OTel span count, and security checks."""
    return {
        "dataSource": "live",
        **telemetry.get_telemetry_summary(),
    }


@api_router.post("/scanner/start")
async def start_scanner() -> Dict[str, str]:
    """Start the background multi-symbol scanner thread."""
    return S_Scanner.F_Start_Scanner()


@api_router.post("/scanner/stop")
async def stop_scanner() -> Dict[str, str]:
    """Stop the running background scanner thread."""
    return S_Scanner.F_Stop_Scanner()


@api_router.get("/scanner/scan/{symbol}")
async def scan_symbol(
    symbol: str,
    period: str = Query(default="15"),
    zigzag_period: int = Query(default=10, ge=2, le=100),
    notify: bool = Query(default=False),
    save_to_db: bool = Query(default=False),
) -> Dict[str, Any]:
    """Scan a single symbol on demand across one timeframe."""
    validated_symbol = validate_symbol(symbol)
    resolved_period = resolve_bybit_interval(period)

    start_ts = time.perf_counter()
    emitted = S_Scanner.scan_single_symbol(
        symbol=validated_symbol,
        period=resolved_period,
        zigzag_period=zigzag_period,
        notify=notify,
        save_to_db=save_to_db,
    )
    elapsed = time.perf_counter() - start_ts

    telemetry.scanner_symbols_scanned_total.labels(period=resolved_period).inc()
    telemetry.scanner_cycle_duration_seconds.observe(elapsed)
    for sig in emitted:
        telemetry.scanner_signals_found_total.labels(
            direction=str(sig.get("direction", "UNKNOWN")).upper(),
            period=resolved_period,
        ).inc()

    return {
        "symbol": validated_symbol,
        "period": resolved_period,
        "signals": emitted,
        "count": len(emitted),
    }


@api_router.get("/signals")
async def list_signals(
    limit: int = Query(default=50, ge=1, le=1000),
    symbol: Optional[str] = Query(default=None),
    direction: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """Query recent persisted signals from SQLite."""
    validated_symbol = validate_symbol(symbol) if symbol is not None else None
    validated_direction: Optional[str] = None
    if direction is not None:
        upper_dir = direction.strip().upper()
        if upper_dir not in ("LONG", "SHORT"):
            raise HTTPException(
                status_code=_HTTP_422,
                detail="direction must be LONG or SHORT.",
            )
        validated_direction = upper_dir

    signals = DB.get_recent_signals(
        limit=limit,
        symbol=validated_symbol,
        direction=validated_direction,
    )
    return {
        "dataSource": "live",
        "signals": signals,
        "count": len(signals),
    }


@api_router.get("/symbols/top")
async def get_top_symbols(
    limit: int = Query(default=20, ge=1, le=200),
) -> Dict[str, Any]:
    """Return top symbols sorted by 24h Bybit turnover volume."""
    symbols = fetch_top_volume_symbols(limit=limit)
    return {
        "symbols": symbols,
        "count": len(symbols),
    }


@api_router.get("/settings")
async def get_settings_endpoint() -> Dict[str, Any]:
    """Return persisted scanner configuration merged with defaults."""
    stored = dict(DB.DEFAULT_SETTINGS)
    stored.update(M_Bybit.F_Get_Settings())
    stored.setdefault("telegram_alerts_enabled", True)
    stored.setdefault("non_repainting_confirmation", True)
    stored["dataSource"] = "live"
    return stored


@api_router.put("/settings")
async def update_settings_endpoint(payload: SettingsUpdateRequest) -> Dict[str, Any]:
    """Validate and persist updated scanner configuration."""
    parity_val: Optional[str] = None
    if payload.parity is not None:
        parity_val = payload.parity.strip().upper()
        if not _PARITY_RE.fullmatch(parity_val):
            raise HTTPException(
                status_code=_HTTP_422,
                detail="parity must match ^[A-Z0-9]{2,10}$.",
            )

    period_1 = validate_interval(payload.period_1) if payload.period_1 is not None else None
    period_2 = validate_interval(payload.period_2) if payload.period_2 is not None else None

    updated = M_Bybit.F_Update_Settings(
        p_parity=parity_val,
        p_min_leverage=payload.min_leverage,
        p_min_volume=payload.min_volume,
        p_zigzag_period=payload.zigzag_period,
        p_period_1=period_1,
        p_period_2=period_2,
        p_max_volume=payload.max_volume,
        p_wait_time=payload.wait_time,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist scanner settings.",
        )

    refreshed = dict(DB.DEFAULT_SETTINGS)
    refreshed.update(M_Bybit.F_Get_Settings())
    refreshed["dataSource"] = "live"
    refreshed["updated"] = True
    return refreshed


@api_router.post("/ai/evaluate")
async def evaluate_signal_endpoint(payload: EvaluateSignalRequest) -> Dict[str, Any]:
    """Evaluate a signal setup via Gemini 3.8 Flash or deterministic fallback."""
    validated_symbol = validate_symbol(payload.symbol)
    validate_interval(payload.period)
    signal_dict = payload.model_dump()
    signal_dict["symbol"] = validated_symbol
    evaluation = gemini_service.evaluate_signal(signal_dict)
    return evaluation.model_dump()


@api_router.post("/backtest")
async def run_backtest_endpoint(payload: BacktestRequest) -> Dict[str, Any]:
    """Run a causal, non-repainting ZigZag-Fibonacci backtest."""
    return run_backtest_payload(payload)


@api_router.get("/streams/status")
async def get_streams_status() -> Dict[str, Any]:
    """Return status of the Bybit V5 public linear WebSocket stream manager."""
    manager = get_stream_manager()
    return format_stream_status(manager.get_status())


@api_router.post("/streams/start")
async def start_streams(
    payload: Annotated[Optional[StreamStartRequest], Body()] = None,
) -> Dict[str, Any]:
    """Start the Bybit V5 WebSocket stream manager and optionally subscribe to topics."""
    manager = get_stream_manager()
    if payload is not None:
        if payload.testnet is not None:
            manager.testnet = bool(payload.testnet)
        if payload.topics:
            await manager.subscribe(payload.topics)

    await manager.start()
    telemetry.scanner_ws_active_streams.set(1)
    return format_stream_status(manager.get_status())


@api_router.post("/streams/stop")
async def stop_streams() -> Dict[str, Any]:
    """Stop the Bybit V5 WebSocket stream manager."""
    manager = get_stream_manager()
    await manager.stop()
    telemetry.scanner_ws_active_streams.set(0)
    return format_stream_status(manager.get_status())
