"""Model Context Protocol (MCP) server exposing 12 scanner, AI, backtest, and telemetry tools."""

from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from mcp.server.mcpserver import MCPServer

from backend.ai import gemini_service
from backend.api import routes as api_routes
from backend.core import config as M_Bybit
from backend.core import database as DB
from backend.core import telemetry
from backend.market import scanner_engine as S_Scanner

mcp = MCPServer(
    "BybitScannerBot",
    instructions=(
        "Control and inspect the Bybit Futures ZigZag-Fibonacci scanner, run causal backtests, "
        "evaluate setups with Gemini 3.8 Flash, manage WebSocket streams, and query telemetry."
    ),
)


def _validate_symbol_or_raise(symbol: str) -> str:
    try:
        return api_routes.validate_symbol(symbol)
    except HTTPException as exc:
        raise ValueError(str(exc.detail)) from exc


def _validate_interval_or_raise(interval: str) -> str:
    try:
        return api_routes.resolve_bybit_interval(interval)
    except HTTPException as exc:
        raise ValueError(str(exc.detail)) from exc


@mcp.tool()
def get_scanner_status() -> Dict[str, Any]:
    """Return current scanner thread status, scanned symbol progress, and signal counts."""
    return S_Scanner.F_Get_Status_Scanner()


@mcp.tool()
def start_market_scanner() -> Dict[str, str]:
    """Start the background multi-symbol Bybit ZigZag-Fibonacci scanner loop."""
    return S_Scanner.F_Start_Scanner()


@mcp.tool()
def stop_market_scanner() -> Dict[str, str]:
    """Stop the running background Bybit market scanner loop."""
    return S_Scanner.F_Stop_Scanner()


@mcp.tool()
def scan_single_symbol(
    symbol: str,
    period: str = "15",
    zigzag_period: int = 10,
    notify: bool = False,
    save_to_db: bool = False,
) -> Dict[str, Any]:
    """Scan a single Bybit linear perpetual symbol across one timeframe."""
    validated_symbol = _validate_symbol_or_raise(symbol)
    resolved_period = _validate_interval_or_raise(period)
    signals = S_Scanner.scan_single_symbol(
        symbol=validated_symbol,
        period=resolved_period,
        zigzag_period=int(zigzag_period),
        notify=notify,
        save_to_db=save_to_db,
    )
    telemetry.scanner_symbols_scanned_total.labels(period=resolved_period).inc()
    return {
        "symbol": validated_symbol,
        "period": resolved_period,
        "signals": signals,
        "count": len(signals),
    }


@mcp.tool()
def get_recent_signals(
    limit: int = 20,
    symbol: Optional[str] = None,
    direction: Optional[str] = None,
) -> Dict[str, Any]:
    """Retrieve recent persisted trading signals from SQLite."""
    validated_symbol = _validate_symbol_or_raise(symbol) if symbol else None
    validated_direction: Optional[str] = None
    if direction:
        upper_dir = direction.strip().upper()
        if upper_dir not in ("LONG", "SHORT"):
            raise ValueError("direction must be LONG or SHORT.")
        validated_direction = upper_dir

    signals = DB.get_recent_signals(
        limit=limit,
        symbol=validated_symbol,
        direction=validated_direction,
    )
    return {"signals": signals, "count": len(signals)}


@mcp.tool()
def evaluate_signal_with_gemini(
    symbol: str,
    direction: str,
    price: float,
    stop_loss: float,
    take_profit: float,
    pattern: str = "",
    risk_reward: Optional[float] = None,
) -> Dict[str, Any]:
    """Evaluate a signal setup via Gemini 3.8 Flash structured output or deterministic fallback."""
    validated_symbol = _validate_symbol_or_raise(symbol)
    upper_dir = direction.strip().upper()
    if upper_dir not in ("LONG", "SHORT"):
        raise ValueError("direction must be LONG or SHORT.")

    payload: Dict[str, Any] = {
        "symbol": validated_symbol,
        "direction": upper_dir,
        "price": price,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "pattern": pattern or ("HH-LH-HH" if upper_dir == "LONG" else "LL-LH-LL"),
        "risk_reward": risk_reward,
    }
    return gemini_service.evaluate_signal(payload).model_dump()


@mcp.tool()
def run_signal_backtest(
    symbol: str = "BTCUSDT",
    period: str = "15",
    zigzag_period: int = 10,
    initial_capital: float = 10000.0,
    candle_count: int = 300,
    use_synthetic: bool = True,
) -> Dict[str, Any]:
    """Run a causal, non-repainting ZigZag-Fibonacci backtest on live or synthetic candles."""
    validated_symbol = _validate_symbol_or_raise(symbol)
    _validate_interval_or_raise(period)
    req = api_routes.BacktestRequest(
        symbol=validated_symbol,
        period=period,
        zigzag_period=zigzag_period,
        initial_capital=initial_capital,
        candle_count=candle_count,
        use_synthetic=use_synthetic,
    )
    return api_routes.run_backtest_payload(req)


@mcp.tool()
def get_scanner_settings() -> Dict[str, Any]:
    """Read current persisted scanner configuration settings."""
    merged = dict(DB.DEFAULT_SETTINGS)
    merged.update(M_Bybit.F_Get_Settings())
    return merged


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
) -> Dict[str, Any]:
    """Update persistent scanner configuration thresholds and timeframes."""
    if period_1 is not None:
        _validate_interval_or_raise(period_1)
    if period_2 is not None:
        _validate_interval_or_raise(period_2)

    ok = M_Bybit.F_Update_Settings(
        p_parity=parity.strip().upper() if parity else None,
        p_min_leverage=min_leverage,
        p_min_volume=min_volume,
        p_zigzag_period=zigzag_period,
        p_period_1=period_1,
        p_period_2=period_2,
        p_max_volume=max_volume,
        p_wait_time=wait_time,
    )
    return {"updated": ok, "settings": get_scanner_settings()}


@mcp.tool()
async def manage_websocket_streams(
    action: str = "status",
    topics: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Inspect, start, stop, subscribe, or unsubscribe Bybit V5 public WebSocket streams."""
    manager = api_routes.get_stream_manager()
    normalized = action.strip().lower()

    if normalized == "start":
        if topics:
            await manager.subscribe(topics)
        await manager.start()
        telemetry.scanner_ws_active_streams.set(1)
    elif normalized == "stop":
        await manager.stop()
        telemetry.scanner_ws_active_streams.set(0)
    elif normalized == "subscribe":
        if topics:
            await manager.subscribe(topics)
    elif normalized == "unsubscribe":
        if topics:
            await manager.unsubscribe(topics)
    elif normalized != "status":
        raise ValueError("action must be one of: status, start, stop, subscribe, unsubscribe.")

    return api_routes.format_stream_status(manager.get_status())


@mcp.tool()
def get_telemetry_summary() -> Dict[str, Any]:
    """Return Prometheus counters, OpenTelemetry span counts, and security guard posture."""
    return telemetry.get_telemetry_summary()


@mcp.tool()
def get_top_volume_symbols(limit: int = 20) -> Dict[str, Any]:
    """Return top Bybit linear futures symbols ranked by 24h turnover volume."""
    symbols = api_routes.fetch_top_volume_symbols(limit=limit)
    return {"symbols": symbols, "count": len(symbols)}
