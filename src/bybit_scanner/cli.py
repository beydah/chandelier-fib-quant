"""Unified CLI entrypoint supporting api, mcp, worker, backtest, and walk-forward modes."""

import argparse
import inspect
import json
import logging
import time
from typing import Any, Callable, Dict, Optional, Sequence

from bybit_scanner.core import config as core_config
from bybit_scanner.core.validators import resolve_bybit_interval, validate_symbol


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the Bybit Scanner Bot CLI."""
    settings = core_config.get_settings()
    parser = argparse.ArgumentParser(
        prog="bybit-scanner",
        description="Run the Bybit ZigZag-Fibonacci Scanner Bot in API, MCP, worker, backtest, or walk-forward mode.",
    )
    parser.add_argument(
        "--mode",
        choices=["api", "mcp", "worker", "backtest", "walk-forward"],
        default="api",
        help="Runtime mode to launch (default: api).",
    )
    parser.add_argument(
        "--host",
        default=settings.api_host,
        help="Bind host for FastAPI mode.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=settings.api_port,
        help="Bind port for FastAPI mode.",
    )
    parser.add_argument(
        "--symbol",
        default="BTCUSDT",
        help="Trading symbol for backtest or walk-forward modes (default: BTCUSDT).",
    )
    parser.add_argument(
        "--period",
        default="15m",
        help="Primary kline timeframe (default: 15m).",
    )
    parser.add_argument(
        "--htf-period",
        default="1h",
        help="Higher timeframe for multi-timeframe confirmation (default: 1h).",
    )
    parser.add_argument(
        "--zigzag-period",
        type=int,
        default=10,
        help="ZigZag pivot lookback period (default: 10).",
    )
    parser.add_argument(
        "--fee-bps",
        type=float,
        default=5.5,
        help="Per-side trading fee in basis points (default: 5.5).",
    )
    parser.add_argument(
        "--strategy-version",
        choices=["v1", "v2", "v3"],
        default="v3",
        help="Strategy engine version (default: v3).",
    )
    parser.add_argument(
        "--use-synthetic",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Use deterministic synthetic OHLCV candles instead of live Bybit klines.",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        default=False,
        help="Emit machine-readable JSON output for backtest and walk-forward modes.",
    )
    return parser


def _call_with_supported_kwargs(func: Callable[..., Any], **kwargs: Any) -> Any:
    """Invoke a callable passing only keyword arguments accepted by its signature."""
    sig = inspect.signature(func)
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    if accepts_var_kw:
        return func(**kwargs)
    filtered = {k: v for k, v in kwargs.items() if k in sig.parameters}
    return func(**filtered)


def _run_api(host: str, port: int) -> int:
    import uvicorn

    from bybit_scanner.interfaces import api as api_interface

    uvicorn.run(api_interface.app, host=host, port=port, reload=False)
    return 0


def _run_mcp() -> int:
    from bybit_scanner.interfaces import mcp as mcp_interface

    mcp_interface.mcp.run(transport="stdio")
    return 0


def _run_worker() -> int:
    from bybit_scanner.integrations import telegram_notifier
    from bybit_scanner.market import scanner_service

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logger = logging.getLogger("bybit_scanner.worker")
    logger.info("Starting Bybit Scanner Bot in worker mode...")

    try:
        if telegram_notifier.start_bot():
            logger.info("Telegram bot started.")
        else:
            logger.warning("Telegram bot skipped (TELEGRAM_BOT_TOKEN not configured).")
    except Exception as exc:
        logger.critical("Failed to start Telegram bot: %s", exc)
        return 1

    start_fn = getattr(scanner_service, "start_scanner", None) or getattr(
        scanner_service, "F_Start_Scanner", None
    )
    stop_fn = getattr(scanner_service, "stop_scanner", None) or getattr(
        scanner_service, "F_Stop_Scanner", None
    )
    status_fn = getattr(scanner_service, "get_scanner_status", None) or getattr(
        scanner_service, "F_Get_Status_Scanner", None
    )

    if callable(start_fn):
        result = start_fn()
        if isinstance(result, dict) and result.get("status") not in (None, "success", "running"):
            logger.error("Scanner failed to start: %s", result.get("message"))

    try:
        while True:
            status: Dict[str, Any] = status_fn() if callable(status_fn) else {}
            logger.info(
                "Heartbeat: %s | Symbols Scanned: %s",
                status.get("status", "unknown"),
                status.get("scanned_symbols", 0),
            )
            time.sleep(60)
    except KeyboardInterrupt:
        logger.info("Stopping worker...")
        if callable(stop_fn):
            stop_fn()
        telegram_notifier.stop_bot()

    return 0


def _load_candles(symbol: str, period: str, count: int, use_synthetic: bool, backtester_mod: Any) -> tuple[Any, str]:
    """Load synthetic or live Bybit REST kline candles."""
    candles: Optional[Any] = None
    source = "synthetic"
    if not use_synthetic:
        try:
            from bybit_scanner.market import bybit_client

            fetcher = getattr(bybit_client, "get_klines", None) or getattr(
                bybit_client, "F_Get_Klines", None
            )
            if callable(fetcher):
                klines = fetcher(symbol, period, limit=count)
                if klines and (isinstance(klines, list) or klines.get("closes")):
                    candles = klines
                    source = "bybit_rest"
        except Exception:
            candles = None

    if candles is None:
        candles = backtester_mod.generate_synthetic_bybit_candles(count=count, seed=42)
        source = "synthetic"
    return candles, source


def _run_backtest(args: argparse.Namespace) -> int:
    from bybit_scanner.strategy import backtester

    symbol = validate_symbol(args.symbol)
    period = resolve_bybit_interval(args.period)
    htf_period = resolve_bybit_interval(args.htf_period) if args.htf_period else None
    candles, source = _load_candles(
        symbol=symbol,
        period=period,
        count=300,
        use_synthetic=bool(args.use_synthetic),
        backtester_mod=backtester,
    )

    runner = getattr(backtester, "run_zigzag_fib_backtest", None) or getattr(
        backtester, "run_backtest", None
    )
    if not callable(runner):
        raise RuntimeError("No callable backtest runner found in bybit_scanner.strategy.backtester.")

    summary = _call_with_supported_kwargs(
        runner,
        candles=candles,
        zigzag_period=args.zigzag_period,
        fee_bps=args.fee_bps,
        strategy_version=args.strategy_version,
        htf_period=htf_period,
        period=period,
        symbol=symbol,
    )
    output = {"symbol": symbol, "period": period, "source": source, **summary}
    if args.json_output:
        print(json.dumps(output, indent=2, default=str))
    else:
        print(
            f"Backtest [{symbol} @ {period} | {source} | {args.strategy_version}]: "
            f"trades={output.get('total_trades', 0)} "
            f"return={output.get('total_return_pct', 0)}% "
            f"win_rate={output.get('win_rate_pct', 0)}% "
            f"max_dd={output.get('max_drawdown_pct', 0)}%"
        )
    return 0


def _run_walk_forward(args: argparse.Namespace) -> int:
    from bybit_scanner.strategy import backtester, walk_forward

    symbol = validate_symbol(args.symbol)
    period = resolve_bybit_interval(args.period)
    htf_period = resolve_bybit_interval(args.htf_period) if args.htf_period else None
    candles, source = _load_candles(
        symbol=symbol,
        period=period,
        count=600,
        use_synthetic=bool(args.use_synthetic),
        backtester_mod=backtester,
    )

    runner = (
        getattr(walk_forward, "run_walk_forward_suite", None)
        or getattr(walk_forward, "run_walk_forward_validation", None)
        or getattr(walk_forward, "run_walk_forward", None)
    )
    if not callable(runner):
        raise RuntimeError("No callable walk-forward runner found in bybit_scanner.strategy.walk_forward.")

    summary = _call_with_supported_kwargs(
        runner,
        candles=candles,
        zigzag_period=args.zigzag_period,
        fee_bps=args.fee_bps,
        strategy_version=args.strategy_version,
        htf_period=htf_period,
        period=period,
        symbol=symbol,
    )
    output = {"symbol": symbol, "period": period, "source": source, **summary}
    if args.json_output:
        print(json.dumps(output, indent=2, default=str))
    else:
        print(
            f"Walk-Forward [{symbol} @ {period} | {source} | {args.strategy_version}]: "
            f"folds={output.get('folds_count', output.get('folds', 0))} "
            f"oos_return={output.get('oos_total_return_pct', output.get('total_return_pct', 0))}%"
        )
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Dispatch execution based on the selected CLI runtime mode."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.mode == "api":
        return _run_api(host=args.host, port=args.port)
    if args.mode == "mcp":
        return _run_mcp()
    if args.mode == "worker":
        return _run_worker()
    if args.mode == "backtest":
        return _run_backtest(args)
    if args.mode == "walk-forward":
        return _run_walk_forward(args)
    return 1
