"""FastAPI REST control plane routes (zero imports from bybit_scanner.interfaces.mcp)."""

from __future__ import annotations

from contextlib import closing
import os
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core import telemetry
from bybit_scanner.core.auth import is_valid_api_token
from bybit_scanner.core.validators import (
    interval_to_minutes,
    resolve_bybit_interval,
    validate_parity,
    validate_symbol,
)
from bybit_scanner.domain.schemas import (
    BacktestRequest,
    EvaluateSignalRequest,
    SettingsUpdateRequest,
    StreamStartRequest,
    WalkForwardRequest,
)
from bybit_scanner.integrations import gemini_evaluator
from bybit_scanner.market import bybit_client, scanner_service
from bybit_scanner.market.stream_manager import get_stream_manager
from bybit_scanner.strategy import backtester, walk_forward

router = APIRouter()


def verify_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> None:
    """Enforce constant-time API_SECRET_KEY validation when configured."""
    if not is_valid_api_token(x_api_key=x_api_key, authorization=authorization):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
        )


def _validate_symbol_or_422(symbol: str) -> str:
    try:
        return validate_symbol(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _resolve_interval_or_422(interval: str) -> str:
    try:
        return resolve_bybit_interval(interval)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _validate_parity_or_422(parity: str) -> str:
    try:
        return validate_parity(parity)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _load_backtest_candles(
    symbol: str,
    resolved_period: str,
    candle_count: int,
    seed: int,
    use_synthetic: bool,
    candles_override: Optional[Any],
) -> tuple[Any, str]:
    if candles_override is not None:
        return candles_override, "provided"

    if not use_synthetic:
        live = bybit_client.fetch_klines(symbol, resolved_period, limit=candle_count)
        if live and live.get("closes"):
            return live, "bybit_rest"

    interval_secs = interval_to_minutes(resolved_period) * 60
    synthetic = backtester.generate_synthetic_bybit_candles(
        count=candle_count,
        seed=seed,
        interval_seconds=interval_secs,
    )
    return synthetic, "synthetic"


@router.get("/health/live", tags=["health"])
def health_live() -> Dict[str, str]:
    """Liveness probe for container orchestrators."""
    return {"status": "alive"}


@router.get("/health/ready", tags=["health"])
def health_ready(request: Request) -> Dict[str, Any]:
    """Readiness probe verifying SQLite WAL connectivity and MCP mount status."""
    db_ok = False
    db_error: Optional[str] = None
    try:
        with closing(db.get_connection()) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            db_ok = cursor.fetchone() is not None
    except Exception as exc:
        db_error = str(exc)

    mcp_mounted = bool(getattr(request.app.state, "mcp_mounted", False))
    if not db_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "database": {"ok": False, "error": db_error}},
        )

    return {
        "status": "ready",
        "database": {"ok": True},
        "mcp_mounted": mcp_mounted,
    }


@router.get("/metrics", dependencies=[Depends(verify_api_key)], tags=["telemetry"])
def metrics_endpoint() -> Response:
    """Expose Prometheus text metrics when METRICS_ENABLED is active."""
    env_metrics = os.getenv("METRICS_ENABLED")
    if env_metrics is not None:
        enabled = env_metrics.strip().lower() not in ("0", "false", "no", "off")
    else:
        enabled = bool(core_config.get_settings().metrics_enabled)

    if not enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Metrics endpoint is disabled.",
        )

    payload, media_type = telemetry.render_prometheus_metrics()
    return Response(content=payload, media_type=media_type)


# ----- 15 /api/v1/* Control-Plane Routes -----------------------------


@router.get("/api/v1/status", dependencies=[Depends(verify_api_key)], tags=["scanner"])
def api_get_status() -> Dict[str, Any]:
    """Return live scanner status and frontend-compatible telemetry counters."""
    raw = scanner_service.get_scanner_status()
    return {
        "dataSource": "live",
        **raw,
        "totalSymbols": raw.get("total_symbols", 0),
        "scannedSymbols": raw.get("scanned_symbols", 0),
        "activeSignals24h": raw.get("found_signals", 0),
        "scanCycleLatencyMs": raw.get("scan_cycle_latency_ms", 0.0),
        "currentSymbol": raw.get("current_symbol", "-"),
        "currentPeriod": raw.get("current_period", "-"),
        "lastScanAt": raw.get("last_scan_at") or "",
    }


@router.get("/api/v1/telemetry", dependencies=[Depends(verify_api_key)], tags=["telemetry"])
def api_get_telemetry() -> Dict[str, Any]:
    """Return Prometheus metric snapshot, runtime metadata, and security guard checks."""
    return telemetry.get_telemetry_summary()


@router.post("/api/v1/scanner/start", dependencies=[Depends(verify_api_key)], tags=["scanner"])
def api_start_scanner() -> Dict[str, Any]:
    """Start the hybrid WebSocket/REST background scanner."""
    return scanner_service.start_scanner()


@router.post("/api/v1/scanner/stop", dependencies=[Depends(verify_api_key)], tags=["scanner"])
def api_stop_scanner() -> Dict[str, Any]:
    """Stop the hybrid WebSocket/REST background scanner."""
    return scanner_service.stop_scanner()


@router.get("/api/v1/scanner/scan/{symbol}", dependencies=[Depends(verify_api_key)], tags=["scanner"])
def api_scan_symbol(
    symbol: str,
    period: str = Query(default="15m"),
    zigzag_period: Optional[int] = Query(default=None, ge=2, le=100),
    strategy_version: Optional[str] = Query(default=None),
    mtf_enabled: Optional[bool] = Query(default=None),
    htf_period: Optional[str] = Query(default=None),
    notify: bool = Query(default=False),
    save_to_db: bool = Query(default=False),
) -> Dict[str, Any]:
    """Evaluate ZigZag-Fibonacci signals for a single symbol on demand."""
    clean_symbol = _validate_symbol_or_422(symbol)
    resolved_period = _resolve_interval_or_422(period)
    if htf_period is not None:
        _resolve_interval_or_422(htf_period)

    if strategy_version is not None and strategy_version.lower() not in ("v1", "v2"):
        raise HTTPException(
            status_code=422,
            detail="strategy_version must be 'v1' or 'v2'.",
        )

    signals = scanner_service.scan_single_symbol(
        symbol=clean_symbol,
        period=resolved_period,
        zigzag_period=zigzag_period,
        strategy_version=strategy_version,
        mtf_enabled=mtf_enabled,
        htf_period=htf_period,
        notify=notify,
        save_to_db=save_to_db,
        trigger_source="rest",
    )
    return {
        "symbol": clean_symbol,
        "period": resolved_period,
        "count": len(signals),
        "signals": signals,
    }


@router.get("/api/v1/signals", dependencies=[Depends(verify_api_key)], tags=["signals"])
def api_get_signals(
    limit: int = Query(default=50, ge=1, le=1000),
    symbol: Optional[str] = Query(default=None),
    direction: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """Retrieve recent persisted trading signals ordered newest first."""
    clean_symbol = _validate_symbol_or_422(symbol) if symbol is not None else None
    clean_direction: Optional[str] = None
    if direction is not None:
        clean_direction = direction.strip().upper()
        if clean_direction not in ("LONG", "SHORT"):
            raise HTTPException(
                status_code=422,
                detail="direction must be 'LONG' or 'SHORT'.",
            )

    signals = db.get_recent_signals(limit=limit, symbol=clean_symbol, direction=clean_direction)
    return {"count": len(signals), "signals": signals}


@router.get("/api/v1/symbols/top", dependencies=[Depends(verify_api_key)], tags=["market"])
def api_get_top_symbols(
    limit: int = Query(default=20, ge=1, le=200),
    parity: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """Return top linear perpetual contracts ranked by 24h quote volume."""
    clean_parity = _validate_parity_or_422(parity) if parity is not None else None
    symbols = bybit_client.fetch_top_volume_symbols(limit=limit, parity=clean_parity)
    return {"count": len(symbols), "symbols": symbols}


@router.get("/api/v1/settings", dependencies=[Depends(verify_api_key)], tags=["settings"])
def api_get_settings() -> Dict[str, Any]:
    """Return current SQLite-backed scanner settings merged with defaults."""
    return core_config.get_scanner_settings()


@router.put("/api/v1/settings", dependencies=[Depends(verify_api_key)], tags=["settings"])
def api_update_settings(body: SettingsUpdateRequest) -> Dict[str, Any]:
    """Validate and persist updated scanner settings."""
    if body.parity is not None:
        body.parity = _validate_parity_or_422(body.parity)
    if body.period_1 is not None:
        _resolve_interval_or_422(body.period_1)
    if body.period_2 is not None:
        _resolve_interval_or_422(body.period_2)

    updates = body.model_dump(exclude_none=True)
    updated = core_config.update_scanner_settings(**updates) if updates else True
    return {"updated": updated, **core_config.get_scanner_settings()}


@router.post("/api/v1/ai/evaluate", dependencies=[Depends(verify_api_key)], tags=["ai"])
def api_evaluate_signal(body: EvaluateSignalRequest) -> Dict[str, Any]:
    """Evaluate a trading signal using Gemini 3.8 Flash with deterministic fallback."""
    clean_symbol = _validate_symbol_or_422(body.symbol)
    resolved_period = _resolve_interval_or_422(body.period)
    payload = body.model_dump(exclude_none=True)
    payload["symbol"] = clean_symbol
    payload["period"] = resolved_period
    evaluation = gemini_evaluator.evaluate_signal(payload)
    return evaluation.model_dump()


@router.post("/api/v1/backtest", dependencies=[Depends(verify_api_key)], tags=["backtest"])
def api_run_backtest(body: BacktestRequest) -> Dict[str, Any]:
    """Run a non-repainting ZigZag-Fibonacci backtest over live or synthetic bars."""
    clean_symbol = _validate_symbol_or_422(body.symbol or "BTCUSDT")
    resolved_period = _resolve_interval_or_422(body.period)
    resolved_htf = _resolve_interval_or_422(body.htf_period) if body.htf_period else None

    candles, source = _load_backtest_candles(
        symbol=clean_symbol,
        resolved_period=resolved_period,
        candle_count=body.candle_count,
        seed=body.seed,
        use_synthetic=body.use_synthetic,
        candles_override=body.candles,
    )

    ltf_ms = interval_to_minutes(resolved_period) * 60_000
    htf_ms = interval_to_minutes(resolved_htf or "1h") * 60_000
    mtf_enabled = bool(resolved_htf and resolved_htf != resolved_period)

    htf_candles: Optional[Any] = None
    if mtf_enabled and source == "bybit_rest" and resolved_htf is not None:
        htf_candles = bybit_client.fetch_klines(clean_symbol, resolved_htf, limit=300)

    summary = backtester.run_zigzag_fib_backtest(
        candles=candles,
        zigzag_period=body.zigzag_period,
        initial_capital=body.initial_capital,
        position_size_pct=body.position_size_pct,
        fee_bps=body.fee_bps,
        slippage_bps=body.slippage_bps,
        allow_long=body.allow_long,
        allow_short=body.allow_short,
        max_bars_in_trade=body.max_bars_in_trade,
        strategy_version=body.strategy_version,
        mtf_enabled=mtf_enabled,
        htf_candles=htf_candles,
        ltf_interval_ms=ltf_ms,
        htf_interval_ms=htf_ms,
        trailing_stop=body.trailing_stop_enabled,
    )
    return {
        "symbol": clean_symbol,
        "period": resolved_period,
        "source": source,
        **summary,
    }


@router.post("/api/v1/backtest/walk-forward", dependencies=[Depends(verify_api_key)], tags=["backtest"])
def api_run_walk_forward(body: WalkForwardRequest) -> Dict[str, Any]:
    """Run rolling walk-forward optimization and 2D parameter sensitivity matrix."""
    clean_symbol = _validate_symbol_or_422(body.symbol or "BTCUSDT")
    resolved_period = _resolve_interval_or_422(body.period)
    resolved_htf = _resolve_interval_or_422(body.htf_period) if body.htf_period else None

    candles, source = _load_backtest_candles(
        symbol=clean_symbol,
        resolved_period=resolved_period,
        candle_count=body.candle_count,
        seed=body.seed,
        use_synthetic=body.use_synthetic,
        candles_override=body.candles,
    )

    ltf_ms = interval_to_minutes(resolved_period) * 60_000
    eff_htf = resolved_htf or _resolve_interval_or_422("1h")
    htf_ms = interval_to_minutes(eff_htf) * 60_000
    mtf_enabled = bool(resolved_htf and resolved_htf != resolved_period)

    htf_candles: Optional[Any] = None
    if mtf_enabled and source == "bybit_rest" and resolved_htf is not None:
        htf_candles = bybit_client.fetch_klines(clean_symbol, resolved_htf, limit=300)

    candidates = tuple(body.zigzag_candidates) if body.zigzag_candidates else (5, 8, 10, 13, 17, 21)
    n_bars = len(candles) if isinstance(candles, list) else len(candles.get("closes", []))
    n_splits = max(2, min(6, max(1, (n_bars - body.train_bars) // max(15, body.test_bars))))
    in_sample_ratio = max(0.5, min(0.85, body.train_bars / max(1, body.train_bars + body.test_bars)))

    suite = walk_forward.run_walk_forward_suite(
        candles=candles,
        zigzag_periods=candidates,
        n_splits=n_splits,
        in_sample_ratio=in_sample_ratio,
        strategy_version=body.strategy_version,
        mtf_enabled=mtf_enabled,
        htf_candles=htf_candles,
        ltf_interval_ms=ltf_ms,
        htf_interval_ms=htf_ms,
        initial_capital=body.initial_capital,
        position_size_pct=body.position_size_pct,
        fee_bps=body.fee_bps,
        slippage_bps=body.slippage_bps,
        trailing_stop=body.trailing_stop_enabled,
    )
    return {
        "symbol": clean_symbol,
        "period": resolved_period,
        "htf_period": eff_htf if mtf_enabled else None,
        "source": source,
        **suite,
    }


@router.get("/api/v1/streams/status", dependencies=[Depends(verify_api_key)], tags=["streams"])
def api_streams_status() -> Dict[str, Any]:
    """Return Bybit V5 public linear WebSocket stream status and counters."""
    return get_stream_manager().get_status()


@router.post("/api/v1/streams/start", dependencies=[Depends(verify_api_key)], tags=["streams"])
async def api_streams_start(
    body: Optional[StreamStartRequest] = None,
) -> Dict[str, Any]:
    """Subscribe optional topics and start the Bybit V5 public linear WebSocket stream."""
    manager = get_stream_manager()
    if body and body.topics:
        await manager.subscribe(body.topics)
    await manager.start()
    return {"status": "started", **manager.get_status()}


@router.post("/api/v1/streams/stop", dependencies=[Depends(verify_api_key)], tags=["streams"])
async def api_streams_stop() -> Dict[str, Any]:
    """Stop the Bybit V5 public linear WebSocket stream manager."""
    manager = get_stream_manager()
    await manager.stop()
    return {"status": "stopped", **manager.get_status()}
