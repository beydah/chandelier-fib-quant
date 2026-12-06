"""FastAPI REST control plane routes (zero imports from bybit_scanner.interfaces.mcp)."""

from __future__ import annotations

import asyncio
from contextlib import closing, suppress
import json
import os
from typing import Any, AsyncIterator, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core import telemetry
from bybit_scanner.core.auth import is_valid_api_token
from bybit_scanner.core.events import get_event_bus
from bybit_scanner.core.validators import (
    interval_to_minutes,
    resolve_bybit_interval,
    validate_parity,
    validate_symbol,
)
from bybit_scanner.domain.schemas import (
    BacktestRequest,
    EvaluateSignalRequest,
    FlattenPositionsRequest,
    OrderExecutionRequest,
    SettingsUpdateRequest,
    StreamStartRequest,
    WalkForwardRequest,
)
from bybit_scanner.execution import (
    RiskViolationError,
    get_execution_router,
    list_featured_profiles,
    list_supported_ccxt_exchanges,
    normalize_compact_symbol,
    resolve_exchange_profile,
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


def verify_sse_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    api_key: Optional[str] = Query(default=None),
) -> None:
    """Enforce constant-time API key auth with query-param fallback for browser EventSource."""
    effective_key = x_api_key if (x_api_key and x_api_key.strip()) else api_key
    if not is_valid_api_token(x_api_key=effective_key, authorization=authorization):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
        )


def _normalize_compact_symbol_or_422(symbol: str) -> str:
    try:
        return normalize_compact_symbol(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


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

    if strategy_version is not None and strategy_version.lower() not in ("v1", "v2", "v3"):
        raise HTTPException(
            status_code=422,
            detail="strategy_version must be 'v1', 'v2', or 'v3'.",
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

    macro_candles: Optional[Any] = None
    if body.strategy_version == "v3" and body.macro_regime_enabled is not False and source == "bybit_rest":
        macro_candles = bybit_client.fetch_klines(clean_symbol, "240", limit=300)

    bt_kwargs: Dict[str, Any] = {
        "candles": candles,
        "zigzag_period": body.zigzag_period,
        "initial_capital": body.initial_capital,
        "position_size_pct": body.position_size_pct,
        "fee_bps": body.fee_bps,
        "slippage_bps": body.slippage_bps,
        "allow_long": body.allow_long,
        "allow_short": body.allow_short,
        "max_bars_in_trade": body.max_bars_in_trade,
        "strategy_version": body.strategy_version,
        "mtf_enabled": mtf_enabled,
        "htf_candles": htf_candles,
        "ltf_interval_ms": ltf_ms,
        "htf_interval_ms": htf_ms,
        "trailing_stop": body.trailing_stop_enabled,
        "macro_candles": macro_candles,
    }
    if body.breakeven_r is not None:
        bt_kwargs["breakeven_r"] = body.breakeven_r
    if body.chandelier_atr_mult is not None:
        bt_kwargs["chandelier_atr_mult"] = body.chandelier_atr_mult
    if body.delayed_entry is not None:
        bt_kwargs["delayed_entry"] = body.delayed_entry
    if body.trailing_entry_offset_pct is not None:
        bt_kwargs["trailing_entry_offset_pct"] = body.trailing_entry_offset_pct
    if body.entry_delay_bars is not None:
        bt_kwargs["entry_delay_bars"] = body.entry_delay_bars
    if body.macro_regime_enabled is not None:
        bt_kwargs["macro_regime_enabled"] = body.macro_regime_enabled
    if body.adx_min is not None:
        bt_kwargs["adx_min"] = body.adx_min

    summary = backtester.run_zigzag_fib_backtest(**bt_kwargs)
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

    macro_candles: Optional[Any] = None
    if body.strategy_version == "v3" and body.macro_regime_enabled is not False and source == "bybit_rest":
        macro_candles = bybit_client.fetch_klines(clean_symbol, "240", limit=300)

    candidates = tuple(body.zigzag_candidates) if body.zigzag_candidates else (5, 8, 10, 13, 17, 21)
    n_bars = len(candles) if isinstance(candles, list) else len(candles.get("closes", []))
    n_splits = max(2, min(6, max(1, (n_bars - body.train_bars) // max(15, body.test_bars))))
    in_sample_ratio = max(0.5, min(0.85, body.train_bars / max(1, body.train_bars + body.test_bars)))

    wf_kwargs: Dict[str, Any] = {
        "candles": candles,
        "zigzag_periods": candidates,
        "n_splits": n_splits,
        "in_sample_ratio": in_sample_ratio,
        "strategy_version": body.strategy_version,
        "mtf_enabled": mtf_enabled,
        "htf_candles": htf_candles,
        "ltf_interval_ms": ltf_ms,
        "htf_interval_ms": htf_ms,
        "initial_capital": body.initial_capital,
        "position_size_pct": body.position_size_pct,
        "fee_bps": body.fee_bps,
        "slippage_bps": body.slippage_bps,
        "trailing_stop": body.trailing_stop_enabled,
        "macro_candles": macro_candles,
    }
    if body.breakeven_r is not None:
        wf_kwargs["breakeven_r"] = body.breakeven_r
    if body.chandelier_atr_mult is not None:
        wf_kwargs["chandelier_atr_mult"] = body.chandelier_atr_mult
    if body.delayed_entry is not None:
        wf_kwargs["delayed_entry"] = body.delayed_entry
    if body.trailing_entry_offset_pct is not None:
        wf_kwargs["trailing_entry_offset_pct"] = body.trailing_entry_offset_pct
    if body.entry_delay_bars is not None:
        wf_kwargs["entry_delay_bars"] = body.entry_delay_bars
    if body.macro_regime_enabled is not None:
        wf_kwargs["macro_regime_enabled"] = body.macro_regime_enabled
    if body.adx_min is not None:
        wf_kwargs["adx_min"] = body.adx_min

    suite = walk_forward.run_walk_forward_suite(**wf_kwargs)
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


# ----- Live SSE Event Stream -----------------------------------------


@router.get("/api/v1/events/stream", dependencies=[Depends(verify_sse_api_key)], tags=["events"])
async def api_events_stream(
    request: Request,
    max_events: Optional[int] = Query(default=None, ge=1, le=10000),
) -> StreamingResponse:
    """Stream live EventBus notifications over Server-Sent Events (SSE)."""
    bus = get_event_bus()

    async def _event_generator() -> AsyncIterator[str]:
        queue = bus.subscribe()
        telemetry.scanner_sse_clients_active.inc()
        emitted = 0
        try:
            snapshot_payload = {
                "scanner": scanner_service.get_scanner_status(),
                "streams": get_stream_manager().get_status(),
                "recent_events": bus.recent_events(limit=25),
            }
            yield f"event: snapshot\ndata: {json.dumps(snapshot_payload, default=str)}\n\n"
            emitted += 1
            if max_events is not None and emitted >= max_events:
                return

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": ping\n\n"
                    continue

                evt_name = str(event.get("event") or event.get("type") or "message")
                yield f"event: {evt_name}\ndata: {json.dumps(event, default=str)}\n\n"
                emitted += 1
                if max_events is not None and emitted >= max_events:
                    break
        except asyncio.CancelledError:
            return
        finally:
            bus.unsubscribe(queue)
            with suppress(Exception):
                telemetry.scanner_sse_clients_active.dec()

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ----- Multi-Exchange Execution Control Plane ------------------------


@router.get("/api/v1/execution/exchanges", dependencies=[Depends(verify_api_key)], tags=["execution"])
def api_execution_exchanges() -> Dict[str, Any]:
    """List featured exchange profiles and all CCXT-supported exchange IDs."""
    featured = [profile.model_dump() for profile in list_featured_profiles()]
    supported = list_supported_ccxt_exchanges()
    return {
        "featured_count": len(featured),
        "supported_ccxt_count": len(supported),
        "featured_exchanges": featured,
        "supported_exchanges": supported,
    }


@router.get("/api/v1/execution/status", dependencies=[Depends(verify_api_key)], tags=["execution"])
def api_execution_status() -> Dict[str, Any]:
    """Return execution mode, risk thresholds, circuit breaker state, and ledger summary."""
    return get_execution_router().get_status().model_dump()


@router.get("/api/v1/execution/orders", dependencies=[Depends(verify_api_key)], tags=["execution"])
def api_execution_orders(
    limit: int = Query(default=50, ge=1, le=1000),
    exchange: Optional[str] = Query(default=None),
    symbol: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    mode: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """Query persisted multi-exchange execution orders ordered newest first."""
    clean_symbol = _normalize_compact_symbol_or_422(symbol) if symbol is not None else None
    clean_exchange: Optional[str] = None
    if exchange is not None:
        try:
            clean_exchange = resolve_exchange_profile(exchange).exchange
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    clean_mode: Optional[str] = None
    if mode is not None:
        clean_mode = mode.strip().lower()
        if clean_mode not in ("paper", "live"):
            raise HTTPException(status_code=422, detail="mode must be 'paper' or 'live'.")

    orders = db.list_execution_orders(
        limit=limit,
        exchange=clean_exchange,
        symbol=clean_symbol,
        status=status_filter,
        mode=clean_mode,
    )
    return {"count": len(orders), "orders": orders}


@router.get("/api/v1/execution/positions", dependencies=[Depends(verify_api_key)], tags=["execution"])
def api_execution_positions(
    status_filter: Optional[str] = Query(default="OPEN", alias="status"),
    exchange: Optional[str] = Query(default=None),
    market_type: Optional[str] = Query(default=None),
    mode: Optional[str] = Query(default=None),
    symbol: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
) -> Dict[str, Any]:
    """List persisted paper/live execution positions with optional filters."""
    clean_symbol = _normalize_compact_symbol_or_422(symbol) if symbol is not None else None
    clean_exchange: Optional[str] = None
    if exchange is not None:
        try:
            clean_exchange = resolve_exchange_profile(exchange).exchange
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    clean_market: Optional[str] = None
    if market_type is not None:
        clean_market = market_type.strip().lower()
        if clean_market not in ("swap", "spot"):
            raise HTTPException(status_code=422, detail="market_type must be 'swap' or 'spot'.")

    clean_mode: Optional[str] = None
    if mode is not None:
        clean_mode = mode.strip().lower()
        if clean_mode not in ("paper", "live"):
            raise HTTPException(status_code=422, detail="mode must be 'paper' or 'live'.")

    effective_status: Optional[str] = None
    if status_filter is not None:
        norm_status = status_filter.strip().upper()
        if norm_status and norm_status != "ALL":
            if norm_status not in ("OPEN", "CLOSED"):
                raise HTTPException(status_code=422, detail="status must be 'OPEN', 'CLOSED', or 'ALL'.")
            effective_status = norm_status

    positions = db.list_execution_positions(
        status=effective_status,
        exchange=clean_exchange,
        market_type=clean_market,
        mode=clean_mode,
        symbol=clean_symbol,
        limit=limit,
    )
    return {"count": len(positions), "positions": positions}


@router.post("/api/v1/execution/orders", dependencies=[Depends(verify_api_key)], tags=["execution"])
async def api_execute_order(body: OrderExecutionRequest) -> Dict[str, Any]:
    """Validate risk guardrails and route an order in paper or live mode."""
    router_instance = get_execution_router()
    try:
        result = await router_instance.execute_order(body)
    except (RiskViolationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    payload = result.model_dump()
    telemetry.scanner_orders_routed_total.labels(
        exchange=result.exchange,
        mode=result.mode,
        status=result.status,
    ).inc()
    with suppress(Exception):
        get_event_bus().publish("order_updated", payload)
    return payload


@router.post(
    "/api/v1/execution/orders/{client_order_id}/cancel",
    dependencies=[Depends(verify_api_key)],
    tags=["execution"],
)
async def api_cancel_execution_order(client_order_id: str) -> Dict[str, Any]:
    """Cancel an open execution order by its client_order_id."""
    existing = db.get_order_by_client_id(client_order_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order {client_order_id!r} not found.",
        )

    current_status = str(existing.get("status") or "").strip().lower()
    if current_status in ("canceled", "cancelled"):
        return {
            "status": "canceled",
            "canceled": True,
            "already_canceled": True,
            "order": existing,
        }
    if current_status in ("filled", "closed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel order {client_order_id!r} in status {current_status!r}.",
        )

    if existing.get("mode") == "live" and existing.get("exchange_order_id"):
        exec_router = get_execution_router()
        try:
            profile = resolve_exchange_profile(str(existing["exchange"]))
            ccxt_exchange_id = profile.ccxt_id_for(str(existing["market_type"]))
            creds = exec_router._risk_guard.validate_live_gate(
                exchange=profile.exchange,
                ccxt_exchange_id=ccxt_exchange_id,
                mode="live",
            )
        except (RiskViolationError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        client: Any = None
        try:
            client = await exec_router._build_client(
                ccxt_exchange_id=ccxt_exchange_id,
                market_type=str(existing["market_type"]),
                profile=profile,
                credentials=creds,
            )
            if hasattr(client, "cancel_order"):
                await client.cancel_order(
                    str(existing["exchange_order_id"]),
                    existing.get("ccxt_symbol"),
                )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to cancel live order on exchange: {exc}",
            ) from exc
        finally:
            await exec_router._close_client(client)

    updated = db.save_or_update_order(
        client_order_id=existing["client_order_id"],
        exchange_order_id=existing.get("exchange_order_id"),
        exchange=str(existing["exchange"]),
        ccxt_exchange_id=existing.get("ccxt_exchange_id"),
        market_type=str(existing["market_type"]),
        mode=str(existing["mode"]),
        symbol=str(existing["symbol"]),
        ccxt_symbol=existing.get("ccxt_symbol"),
        direction=str(existing["direction"]),
        side=str(existing["side"]),
        order_type=str(existing["order_type"]),
        status="canceled",
        quantity=float(existing["quantity"]),
        entry_price=existing.get("entry_price"),
        executed_price=existing.get("executed_price"),
        notional_usd=existing.get("notional_usd"),
        stop_loss=existing.get("stop_loss"),
        take_profit=existing.get("take_profit"),
        leverage=existing.get("leverage"),
        sl_order_id=existing.get("sl_order_id"),
        tp_order_id=existing.get("tp_order_id"),
        realized_pnl_usd=existing.get("realized_pnl_usd", 0.0),
        reason=existing.get("reason"),
    )
    telemetry.scanner_orders_routed_total.labels(
        exchange=updated["exchange"],
        mode=updated["mode"],
        status="canceled",
    ).inc()
    with suppress(Exception):
        get_event_bus().publish("order_updated", updated)
    return {
        "status": "canceled",
        "canceled": True,
        "already_canceled": False,
        "order": updated,
    }


@router.post(
    "/api/v1/execution/positions/flatten",
    dependencies=[Depends(verify_api_key)],
    tags=["execution"],
)
async def api_flatten_execution_positions(
    body: Optional[FlattenPositionsRequest] = None,
) -> Dict[str, Any]:
    """Close all matching open execution positions in paper or live mode."""
    try:
        closed = await get_execution_router().flatten_positions(body)
    except (RiskViolationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    for pos in closed:
        telemetry.scanner_orders_routed_total.labels(
            exchange=str(pos.get("exchange") or "unknown"),
            mode=str(pos.get("mode") or "paper"),
            status="filled",
        ).inc()

    payload = {"closed_count": len(closed), "closed_positions": closed}
    if closed:
        with suppress(Exception):
            get_event_bus().publish("order_updated", {"action": "flatten", **payload})
    return payload
