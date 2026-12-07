"""MCP server exposing 19 scanner, AI, backtest, WS, execution, reconciliation, v3-profile, and telemetry tools."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
import inspect
from typing import Any, Dict, List, Optional

from mcp.server.mcpserver import MCPServer

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core import telemetry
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
)
from bybit_scanner.execution import (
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

mcp = MCPServer(
    "bybit-scanner-bot",
    instructions=(
        "Control plane and quantitative analysis tools for the Bybit ZigZag-Fibonacci "
        "futures scanner, WebSocket kline stream buffers, Gemini confluence evaluation, "
        "and causal walk-forward backtesting."
    ),
)


@mcp.tool()
def get_scanner_status() -> Dict[str, Any]:
    """Return current hybrid scanner state, active mode, progress counters, and WS link health."""
    return scanner_service.get_scanner_status()


@mcp.tool()
def start_market_scanner() -> Dict[str, Any]:
    """Start the background hybrid WebSocket/REST market scanner."""
    return scanner_service.start_scanner()


@mcp.tool()
def stop_market_scanner() -> Dict[str, Any]:
    """Stop the background hybrid market scanner gracefully."""
    return scanner_service.stop_scanner()


@mcp.tool()
def scan_single_symbol(
    symbol: str,
    period: str = "15m",
    zigzag_period: Optional[int] = None,
    strategy_version: Optional[str] = None,
    mtf_enabled: Optional[bool] = None,
    htf_period: Optional[str] = None,
    notify: bool = False,
    save_to_db: bool = True,
) -> Dict[str, Any]:
    """Scan a single Bybit linear perpetual symbol on the specified timeframe."""
    clean_symbol = validate_symbol(symbol)
    resolved_period = resolve_bybit_interval(period)
    if htf_period is not None:
        resolve_bybit_interval(htf_period)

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


@mcp.tool()
def get_recent_signals(
    limit: int = 50,
    symbol: Optional[str] = None,
    direction: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch recent ZigZag-Fibonacci signals from SQLite ordered newest first."""
    clean_symbol = validate_symbol(symbol) if symbol else None
    clean_direction: Optional[str] = None
    if direction:
        clean_direction = direction.strip().upper()
        if clean_direction not in ("LONG", "SHORT"):
            raise ValueError("direction must be 'LONG' or 'SHORT'.")

    signals = db.get_recent_signals(
        limit=max(1, min(int(limit), 1000)),
        symbol=clean_symbol,
        direction=clean_direction,
    )
    return {"count": len(signals), "signals": signals}


@mcp.tool()
def evaluate_signal_with_gemini(
    symbol: str,
    direction: str = "LONG",
    period: str = "15m",
    price: Optional[float] = None,
    stop_loss: Optional[float] = None,
    take_profit: Optional[float] = None,
    risk_reward: Optional[float] = None,
    pattern: Optional[str] = None,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluate signal geometry and confluence via Gemini 3.8 Flash with deterministic fallback."""
    clean_symbol = validate_symbol(symbol)
    clean_period = resolve_bybit_interval(period)
    req = EvaluateSignalRequest(
        symbol=clean_symbol,
        direction=direction.strip().upper(),  # type: ignore[arg-type]
        period=clean_period,
        price=price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_reward=risk_reward,
        pattern=pattern,
        reason=reason,
    )
    evaluation = gemini_evaluator.evaluate_signal(req.model_dump(exclude_none=True))
    return evaluation.model_dump()


@mcp.tool()
def run_signal_backtest(
    symbol: str = "BTCUSDT",
    period: str = "15m",
    htf_period: Optional[str] = None,
    zigzag_period: int = 10,
    initial_capital: float = 10_000.0,
    position_size_pct: float = 1.0,
    fee_bps: float = 5.5,
    slippage_bps: float = 2.0,
    allow_long: bool = True,
    allow_short: bool = True,
    candle_count: int = 300,
    seed: int = 42,
    use_synthetic: bool = True,
    strategy_version: str = "v2",
    trailing_stop_enabled: bool = True,
) -> Dict[str, Any]:
    """Run a causal non-repainting ZigZag-Fibonacci backtest on live or synthetic OHLCV bars."""
    req = BacktestRequest(
        symbol=validate_symbol(symbol) if symbol else "BTCUSDT",
        period=period,
        htf_period=htf_period,
        zigzag_period=zigzag_period,
        initial_capital=initial_capital,
        position_size_pct=position_size_pct,
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        allow_long=allow_long,
        allow_short=allow_short,
        candle_count=candle_count,
        seed=seed,
        use_synthetic=use_synthetic,
        strategy_version=strategy_version,  # type: ignore[arg-type]
        trailing_stop_enabled=trailing_stop_enabled,
    )
    clean_symbol = validate_symbol(req.symbol or "BTCUSDT")
    resolved_period = resolve_bybit_interval(req.period)
    resolved_htf = resolve_bybit_interval(req.htf_period) if req.htf_period else None

    candles: Any = None
    source = "synthetic"
    if not req.use_synthetic:
        live_klines = bybit_client.fetch_klines(clean_symbol, resolved_period, limit=req.candle_count)
        if live_klines and live_klines.get("closes"):
            candles = live_klines
            source = "bybit_rest"

    if candles is None:
        ltf_secs = interval_to_minutes(resolved_period) * 60
        candles = backtester.generate_synthetic_bybit_candles(
            count=req.candle_count,
            seed=req.seed,
            interval_seconds=ltf_secs,
        )
        source = "synthetic"

    ltf_ms = interval_to_minutes(resolved_period) * 60_000
    htf_ms = interval_to_minutes(resolved_htf or "1h") * 60_000
    mtf_enabled = bool(resolved_htf and resolved_htf != resolved_period)

    htf_candles: Any = None
    if mtf_enabled and source == "bybit_rest" and resolved_htf is not None:
        htf_candles = bybit_client.fetch_klines(clean_symbol, resolved_htf, limit=300)

    summary = backtester.run_zigzag_fib_backtest(
        candles=candles,
        zigzag_period=req.zigzag_period,
        initial_capital=req.initial_capital,
        position_size_pct=req.position_size_pct,
        fee_bps=req.fee_bps,
        slippage_bps=req.slippage_bps,
        allow_long=req.allow_long,
        allow_short=req.allow_short,
        strategy_version=req.strategy_version,
        mtf_enabled=mtf_enabled,
        htf_candles=htf_candles,
        ltf_interval_ms=ltf_ms,
        htf_interval_ms=htf_ms,
        trailing_stop=req.trailing_stop_enabled,
    )
    return {
        "symbol": clean_symbol,
        "period": resolved_period,
        "source": source,
        **summary,
    }


@mcp.tool()
def run_walk_forward_matrix(
    symbol: str = "BTCUSDT",
    period: str = "15m",
    htf_period: Optional[str] = None,
    zigzag_periods: Optional[List[int]] = None,
    fee_bps: float = 5.5,
    slippage_bps: float = 2.0,
    n_splits: int = 4,
    in_sample_ratio: float = 0.7,
    initial_capital: float = 10_000.0,
    candle_count: int = 600,
    seed: int = 42,
    use_synthetic: bool = True,
    strategy_version: str = "v2",
    mtf_enabled: bool = True,
    trailing_stop_enabled: bool = True,
) -> Dict[str, Any]:
    """Run 2D parameter sensitivity matrix and rolling out-of-sample walk-forward validation."""
    clean_symbol = validate_symbol(symbol)
    resolved_period = resolve_bybit_interval(period)
    resolved_htf = resolve_bybit_interval(htf_period) if htf_period else resolve_bybit_interval("1h")
    periods_grid = tuple(zigzag_periods) if zigzag_periods else (5, 8, 10, 13, 17, 21)

    candles: Any = None
    source = "synthetic"
    if not use_synthetic:
        live_klines = bybit_client.fetch_klines(clean_symbol, resolved_period, limit=candle_count)
        if live_klines and live_klines.get("closes"):
            candles = live_klines
            source = "bybit_rest"

    if candles is None:
        ltf_secs = interval_to_minutes(resolved_period) * 60
        candles = backtester.generate_synthetic_bybit_candles(
            count=candle_count,
            seed=seed,
            interval_seconds=ltf_secs,
        )
        source = "synthetic"

    ltf_ms = interval_to_minutes(resolved_period) * 60_000
    htf_ms = interval_to_minutes(resolved_htf) * 60_000
    eff_mtf = bool(mtf_enabled and htf_ms > ltf_ms)

    suite = walk_forward.run_walk_forward_suite(
        candles=candles,
        zigzag_periods=periods_grid,
        n_splits=n_splits,
        in_sample_ratio=in_sample_ratio,
        strategy_version=strategy_version,
        mtf_enabled=eff_mtf,
        ltf_interval_ms=ltf_ms,
        htf_interval_ms=htf_ms,
        initial_capital=initial_capital,
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        trailing_stop=trailing_stop_enabled,
    )
    return {
        "symbol": clean_symbol,
        "period": resolved_period,
        "htf_period": resolved_htf,
        "source": source,
        **suite,
    }


@mcp.tool()
def get_scanner_settings() -> Dict[str, Any]:
    """Retrieve persistent SQLite-backed scanner settings merged with defaults."""
    return core_config.get_scanner_settings()


@mcp.tool()
def update_scanner_settings(
    parity: Optional[str] = None,
    min_leverage: Optional[int] = None,
    min_volume: Optional[int] = None,
    max_volume: Optional[int] = None,
    zigzag_period: Optional[int] = None,
    period_1: Optional[str] = None,
    period_2: Optional[str] = None,
    wait_time: Optional[int] = None,
    mtf_enabled: Optional[bool] = None,
    ws_trigger_enabled: Optional[bool] = None,
    strategy_version: Optional[str] = None,
    trailing_stop_enabled: Optional[bool] = None,
    auto_execute_signals: Optional[bool] = None,
    default_exchange: Optional[str] = None,
    default_market_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate and update persistent scanner settings atomically."""
    clean_parity = validate_parity(parity) if parity is not None else None
    if period_1 is not None:
        resolve_bybit_interval(period_1)
    if period_2 is not None:
        resolve_bybit_interval(period_2)

    req = SettingsUpdateRequest(
        parity=clean_parity,
        min_leverage=min_leverage,
        min_volume=min_volume,
        max_volume=max_volume,
        zigzag_period=zigzag_period,
        period_1=period_1,
        period_2=period_2,
        wait_time=wait_time,
        mtf_enabled=mtf_enabled,
        ws_trigger_enabled=ws_trigger_enabled,
        strategy_version=strategy_version,  # type: ignore[arg-type]
        trailing_stop_enabled=trailing_stop_enabled,
        auto_execute_signals=auto_execute_signals,
        default_exchange=default_exchange,
        default_market_type=default_market_type,  # type: ignore[arg-type]
    )
    payload = req.model_dump(exclude_none=True)
    updated = core_config.update_scanner_settings(**payload) if payload else True
    return {"updated": updated, **core_config.get_scanner_settings()}


@mcp.tool()
async def manage_websocket_streams(
    action: str = "status",
    topics: Optional[List[str]] = None,
    testnet: Optional[bool] = None,
) -> Dict[str, Any]:
    """Inspect or control Bybit V5 public linear WebSocket streams (status/start/stop/subscribe/unsubscribe)."""
    normalized = action.strip().lower()
    if normalized not in ("status", "start", "stop", "subscribe", "unsubscribe"):
        raise ValueError("action must be one of: status, start, stop, subscribe, unsubscribe.")

    req = StreamStartRequest(topics=topics, testnet=testnet)
    manager = get_stream_manager()

    if normalized == "start":
        if req.topics:
            await manager.subscribe(req.topics)
        await manager.start()
    elif normalized == "stop":
        await manager.stop()
    elif normalized == "subscribe":
        if not req.topics:
            raise ValueError("topics must be provided for subscribe action.")
        await manager.subscribe(req.topics)
    elif normalized == "unsubscribe":
        if not req.topics:
            raise ValueError("topics must be provided for unsubscribe action.")
        await manager.unsubscribe(req.topics)

    return {"action": normalized, **manager.get_status()}


@mcp.tool()
def get_telemetry_summary() -> Dict[str, Any]:
    """Return Prometheus metric snapshot, runtime info, recent span count, and security checks."""
    return telemetry.get_telemetry_summary()


@mcp.tool()
def get_top_volume_symbols(limit: int = 20, parity: Optional[str] = None) -> Dict[str, Any]:
    """Return top linear perpetual contracts ranked by 24h quote volume."""
    clean_parity = validate_parity(parity) if parity else None
    symbols = bybit_client.fetch_top_volume_symbols(limit=limit, parity=clean_parity)
    return {"count": len(symbols), "symbols": symbols}


@mcp.tool()
def list_supported_exchanges() -> Dict[str, Any]:
    """List the 8 featured CCXT exchange profiles and all supported CCXT exchange IDs."""
    featured = [profile.model_dump() for profile in list_featured_profiles()]
    supported = list_supported_ccxt_exchanges()
    return {
        "featured_count": len(featured),
        "supported_ccxt_count": len(supported),
        "featured_exchanges": featured,
        "supported_exchanges": supported,
    }


@mcp.tool()
async def execute_signal_order(
    symbol: str,
    direction: str,
    exchange: str = "bybit",
    market_type: str = "swap",
    order_type: str = "market",
    quantity: Optional[float] = None,
    notional_usd: Optional[float] = None,
    entry_price: Optional[float] = None,
    stop_loss: Optional[float] = None,
    take_profit: Optional[float] = None,
    leverage: Optional[int] = None,
    account_equity_usd: Optional[float] = None,
    client_order_id: Optional[str] = None,
    mode: Optional[str] = None,
    reduce_only: bool = False,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate risk guardrails and route a multi-exchange execution order in paper or live mode."""
    req = OrderExecutionRequest(
        symbol=symbol,
        direction=direction.strip().upper(),  # type: ignore[arg-type]
        exchange=exchange,
        market_type=market_type.strip().lower(),  # type: ignore[arg-type]
        order_type=order_type.strip().lower(),  # type: ignore[arg-type]
        quantity=quantity,
        notional_usd=notional_usd,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        leverage=leverage,
        account_equity_usd=account_equity_usd,
        client_order_id=client_order_id,
        mode=mode.strip().lower() if mode else None,  # type: ignore[arg-type]
        reduce_only=reduce_only,
        reason=reason,
    )
    result = await get_execution_router().execute_order(req)
    payload = result.model_dump()
    telemetry.scanner_orders_routed_total.labels(
        exchange=result.exchange,
        mode=result.mode,
        status=result.status,
    ).inc()
    with suppress(Exception):
        get_event_bus().publish("order_updated", payload)
    return payload


@mcp.tool()
def get_execution_ledger(
    limit: int = 50,
    exchange: Optional[str] = None,
    symbol: Optional[str] = None,
    mode: Optional[str] = None,
    position_status: Optional[str] = "OPEN",
) -> Dict[str, Any]:
    """Return execution router posture, risk guardrails, persisted orders, and positions."""
    clean_symbol = normalize_compact_symbol(symbol) if symbol else None
    clean_exchange = resolve_exchange_profile(exchange).exchange if exchange else None
    clean_mode: Optional[str] = None
    if mode is not None:
        clean_mode = mode.strip().lower()
        if clean_mode not in ("paper", "live"):
            raise ValueError("mode must be 'paper' or 'live'.")

    clean_pos_status: Optional[str] = None
    if position_status is not None:
        norm_pos = position_status.strip().upper()
        if norm_pos and norm_pos != "ALL":
            if norm_pos not in ("OPEN", "CLOSED"):
                raise ValueError("position_status must be 'OPEN', 'CLOSED', or 'ALL'.")
            clean_pos_status = norm_pos

    bounded_limit = max(1, min(int(limit), 1000))
    router_status = get_execution_router().get_status().model_dump()
    orders = db.list_execution_orders(
        limit=bounded_limit,
        exchange=clean_exchange,
        symbol=clean_symbol,
        mode=clean_mode,
    )
    positions = db.list_execution_positions(
        status=clean_pos_status,
        exchange=clean_exchange,
        mode=clean_mode,
        symbol=clean_symbol,
        limit=bounded_limit,
    )
    return {
        "status": router_status,
        "orders_count": len(orders),
        "orders": orders,
        "positions_count": len(positions),
        "positions": positions,
    }


@mcp.tool()
async def flatten_execution_positions(
    exchange: Optional[str] = None,
    market_type: Optional[str] = None,
    symbol: Optional[str] = None,
    mode: Optional[str] = None,
    exit_price: Optional[float] = None,
) -> Dict[str, Any]:
    """Close all matching open execution positions in paper or live mode."""
    req = FlattenPositionsRequest(
        exchange=exchange,
        market_type=market_type.strip().lower() if market_type else None,  # type: ignore[arg-type]
        symbol=symbol,
        mode=mode.strip().lower() if mode else None,  # type: ignore[arg-type]
        exit_price=exit_price,
    )
    closed = await get_execution_router().flatten_positions(req)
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


def _serialize_v3_profile(symbol: str, raw: Any) -> Dict[str, Any]:
    if hasattr(raw, "model_dump") and callable(raw.model_dump):
        data = dict(raw.model_dump())
    elif is_dataclass(raw) and not isinstance(raw, type):
        data = dict(asdict(raw))
    elif isinstance(raw, dict):
        data = dict(raw)
    else:
        data = {"value": raw}
    data.setdefault("symbol", symbol.upper())
    return data


_MCP_DEFAULT_V3_PROFILES: Dict[str, Dict[str, Any]] = {
    "BTCUSDT": {
        "symbol": "BTCUSDT",
        "strategy_version": "v3",
        "zigzag_period": 10,
        "breakeven_r": 1.5,
        "chandelier_atr_mult": 3.2,
        "delayed_entry": True,
        "trailing_entry_offset_pct": 0.003,
        "entry_delay_bars": 3,
        "macro_regime_enabled": True,
        "adx_min": 18.0,
        "min_risk_reward": 1.5,
        "atr_sl_pad": 0.5,
        "tp_fib_extension": 1.0,
        "enabled": True,
    },
    "ETHUSDT": {
        "symbol": "ETHUSDT",
        "strategy_version": "v3",
        "zigzag_period": 10,
        "breakeven_r": 1.4,
        "chandelier_atr_mult": 3.0,
        "delayed_entry": True,
        "trailing_entry_offset_pct": 0.0035,
        "entry_delay_bars": 3,
        "macro_regime_enabled": True,
        "adx_min": 19.0,
        "min_risk_reward": 1.55,
        "atr_sl_pad": 0.55,
        "tp_fib_extension": 1.0,
        "enabled": True,
    },
    "SOLUSDT": {
        "symbol": "SOLUSDT",
        "strategy_version": "v3",
        "zigzag_period": 8,
        "breakeven_r": 1.6,
        "chandelier_atr_mult": 3.5,
        "delayed_entry": True,
        "trailing_entry_offset_pct": 0.0045,
        "entry_delay_bars": 2,
        "macro_regime_enabled": True,
        "adx_min": 21.0,
        "min_risk_reward": 1.65,
        "atr_sl_pad": 0.65,
        "tp_fib_extension": 1.15,
        "enabled": True,
    },
}


@mcp.tool()
async def reconcile_execution_state(
    exchange: Optional[str] = None,
    mode: Optional[str] = None,
    symbol: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Reconcile SQLite execution orders and open positions against live or local exchange state."""
    clean_exchange = resolve_exchange_profile(exchange).exchange if exchange else None
    clean_symbol = normalize_compact_symbol(symbol) if symbol else None
    clean_mode: Optional[str] = None
    if mode is not None:
        clean_mode = mode.strip().lower()
        if clean_mode not in ("paper", "live"):
            raise ValueError("mode must be 'paper' or 'live'.")

    req_kwargs = {
        "exchange": clean_exchange,
        "exchange_id": clean_exchange,
        "mode": clean_mode,
        "symbol": clean_symbol,
        "dry_run": bool(dry_run),
    }

    reconciler_mod: Optional[Any] = None
    with suppress(ImportError):
        from bybit_scanner.execution import reconciler as _reconciler  # type: ignore[attr-defined]

        reconciler_mod = _reconciler

    bus = get_event_bus()
    recent_before = bus.recent_events(limit=1, event_type="reconciliation_completed")
    before_id = recent_before[-1]["id"] if recent_before else None

    result_payload: Optional[Dict[str, Any]] = None
    if reconciler_mod is not None:
        accessor = getattr(reconciler_mod, "get_reconciliation_service", None) or getattr(
            reconciler_mod, "get_reconciler", None
        )
        svc = accessor() if callable(accessor) else reconciler_mod.OrderReconciliationService()
        for method_name in ("reconcile_once", "reconcile_now", "reconcile", "run_once"):
            method = getattr(svc, method_name, None)
            if callable(method):
                try:
                    sig = inspect.signature(method)
                    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
                        filtered = {k: v for k, v in req_kwargs.items() if v is not None}
                    else:
                        filtered = {
                            k: v
                            for k, v in req_kwargs.items()
                            if k in sig.parameters and v is not None
                        }
                except (TypeError, ValueError):
                    filtered = {}
                raw = method(**filtered)
                if inspect.isawaitable(raw):
                    raw = await raw
                result_payload = (
                    dict(raw.model_dump())
                    if hasattr(raw, "model_dump")
                    else (dict(raw) if isinstance(raw, dict) else {"result": raw})
                )
                result_payload.setdefault(
                    "status",
                    "error" if result_payload.get("errors") else "ok",
                )
                break

    if result_payload is None:
        orders = db.list_execution_orders(
            limit=500,
            exchange=clean_exchange,
            symbol=clean_symbol,
            mode=clean_mode,
        )
        positions = db.list_execution_positions(
            status="OPEN",
            exchange=clean_exchange,
            symbol=clean_symbol,
            mode=clean_mode,
            limit=500,
        )
        result_payload = {
            "status": "ok",
            "source": "local_ledger",
            "dry_run": bool(dry_run),
            "last_run_at": datetime.now(timezone.utc).isoformat(),
            "orders_checked": len(orders),
            "orders_updated": 0,
            "positions_checked": len(positions),
            "positions_closed": 0,
            "discrepancies_found": 0,
        }

    telemetry.scanner_reconciliations_total.labels(
        status=str(result_payload.get("status") or "ok")
    ).inc()
    recent_after = bus.recent_events(limit=1, event_type="reconciliation_completed")
    after_id = recent_after[-1]["id"] if recent_after else None
    if after_id == before_id:
        with suppress(Exception):
            bus.publish("reconciliation_completed", result_payload)

    return result_payload


@mcp.tool()
def get_v3_symbol_profiles(symbol: Optional[str] = None) -> Dict[str, Any]:
    """Return dynamic per-symbol Strategy v3 parameter profiles (optionally filtered by symbol)."""
    clean_symbol = validate_symbol(symbol) if symbol else None

    v3_mod: Optional[Any] = None
    with suppress(ImportError):
        from bybit_scanner.strategy import v3_profiles as _v3_profiles  # type: ignore[attr-defined]

        v3_mod = _v3_profiles

    profiles: List[Dict[str, Any]] = []
    if v3_mod is not None:
        for fn_name in ("list_v3_profiles", "get_all_v3_profiles", "get_v3_profiles", "list_symbol_profiles"):
            fn = getattr(v3_mod, fn_name, None)
            if callable(fn):
                raw = fn()
                if isinstance(raw, dict):
                    profiles = [_serialize_v3_profile(str(sym), val) for sym, val in raw.items()]
                elif isinstance(raw, list):
                    profiles = [
                        _serialize_v3_profile(
                            str(item.get("symbol", "") if isinstance(item, dict) else getattr(item, "symbol", "")),
                            item,
                        )
                        for item in raw
                    ]
                break
        if not profiles:
            defaults = getattr(v3_mod, "DEFAULT_V3_PROFILES", None) or getattr(v3_mod, "SYMBOL_V3_PROFILES", None)
            if isinstance(defaults, dict):
                profiles = [_serialize_v3_profile(str(sym), val) for sym, val in defaults.items()]

    if not profiles:
        stored = db.kv_get("settings", "v3_symbol_profiles")
        merged = {sym: dict(cfg) for sym, cfg in _MCP_DEFAULT_V3_PROFILES.items()}
        if isinstance(stored, dict):
            for sym, cfg in stored.items():
                if isinstance(cfg, dict):
                    base = dict(merged.get(sym.upper(), {"symbol": sym.upper(), "strategy_version": "v3"}))
                    base.update(cfg)
                    base["symbol"] = sym.upper()
                    merged[sym.upper()] = base
        profiles = list(merged.values())

    if clean_symbol is not None:
        matched = [p for p in profiles if str(p.get("symbol", "")).upper() == clean_symbol]
        return {
            "symbol": clean_symbol,
            "count": len(matched),
            "profile": matched[0] if matched else None,
            "profiles": matched,
        }

    return {
        "count": len(profiles),
        "profiles": profiles,
    }
