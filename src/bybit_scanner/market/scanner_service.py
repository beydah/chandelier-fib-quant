"""Hybrid event-driven WebSocket + REST fallback ZigZag-Fibonacci scanner service."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from bybit_scanner.core import config as core_config
from bybit_scanner.core import database as db
from bybit_scanner.core import logging_utils
from bybit_scanner.core import telemetry
from bybit_scanner.core.validators import interval_to_minutes, resolve_bybit_interval, validate_symbol
from bybit_scanner.integrations import telegram_notifier
from bybit_scanner.market import bybit_client
from bybit_scanner.market.stream_manager import BybitPublicStreamManager, get_stream_manager
from bybit_scanner.strategy.mtf_confluence import compute_htf_bias, passes_mtf_filter
from bybit_scanner.strategy.zigzag_fib import evaluate_signals, normalize_candles

logger = logging.getLogger(__name__)

_cooldown_lock = threading.Lock()
_signal_cooldowns: Dict[Tuple[str, str, str], float] = {}

_htf_cache_lock = threading.Lock()
_htf_bias_cache: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}

_scanner_lock = threading.Lock()
_scanner_stop_event = threading.Event()
_scanner_thread: Optional[threading.Thread] = None
_scanner_status: Dict[str, Any] = {
    "status": "stopped",
    "mode": "stopped",
    "total_symbols": 0,
    "scanned_symbols": 0,
    "current_symbol": "-",
    "current_period": "-",
    "found_signals": 0,
    "last_signal_time": None,
    "last_scan_at": None,
    "scan_cycle_latency_ms": 0.0,
    "ws_connected": False,
}


def clear_signal_cooldowns() -> None:
    """Reset in-memory signal cooldowns and HTF bias caches."""
    with _cooldown_lock:
        _signal_cooldowns.clear()
    with _htf_cache_lock:
        _htf_bias_cache.clear()


def _invalidate_htf_bias(symbol: str, interval: str) -> None:
    with _htf_cache_lock:
        _htf_bias_cache.pop((symbol, interval), None)


def _get_or_compute_htf_bias(
    symbol: str,
    htf_interval: str,
    stream_manager: Optional[BybitPublicStreamManager] = None,
) -> Dict[str, Any]:
    """Return cached or freshly computed HTF bias from closed HTF candles."""
    now_mono = time.monotonic()
    ttl_seconds = max(30.0, min(300.0, interval_to_minutes(htf_interval) * 15.0))
    cache_key = (symbol, htf_interval)

    with _htf_cache_lock:
        cached = _htf_bias_cache.get(cache_key)
        if cached is not None and (now_mono - cached[0]) < ttl_seconds:
            return dict(cached[1])

    mgr = stream_manager or get_stream_manager()
    htf_klines = mgr.get_cached_klines(symbol, htf_interval, min_bars=20)
    from_ws = htf_klines is not None

    if htf_klines is None:
        htf_klines = bybit_client.fetch_klines(symbol, htf_interval, limit=200)

    if not htf_klines:
        bias_result: Dict[str, Any] = {
            "bias": "NEUTRAL",
            "ema20": 0.0,
            "ema50": 0.0,
            "structure": "INSUFFICIENT_DATA",
        }
    else:
        _, htf_highs, htf_lows, htf_closes, _, _ = normalize_candles(htf_klines)
        # REST klines include the currently forming bar as the last element; evaluate only closed bars.
        if not from_ws and len(htf_closes) > 20:
            htf_highs = htf_highs[:-1]
            htf_lows = htf_lows[:-1]
            htf_closes = htf_closes[:-1]
        bias_result = compute_htf_bias(htf_closes, htf_highs, htf_lows)

    with _htf_cache_lock:
        _htf_bias_cache[cache_key] = (now_mono, dict(bias_result))
    return bias_result


def _check_and_mark_cooldown(
    symbol: str,
    period: str,
    direction: str,
    cooldown_seconds: int,
) -> bool:
    """Return True if signal is allowed (not in cooldown) and update timestamp."""
    if cooldown_seconds <= 0:
        return True
    now_mono = time.monotonic()
    key = (symbol, period, direction)
    with _cooldown_lock:
        last_ts = _signal_cooldowns.get(key)
        if last_ts is not None and (now_mono - last_ts) < cooldown_seconds:
            return False
        _signal_cooldowns[key] = now_mono
        return True


def _format_signal_notification(signal_record: Dict[str, Any]) -> str:
    vol = signal_record.get("volume")
    vol_str = f"${vol:,.0f}" if isinstance(vol, (int, float)) and vol > 0 else "-"
    return (
        f"[{signal_record['direction']}] {signal_record['symbol']} ({signal_record['period']})\n"
        f"Pattern: {signal_record.get('pattern') or '-'}\n"
        f"Entry: {signal_record['price']:.6f}\n"
        f"Stop Loss: {signal_record['stop_loss']:.6f}\n"
        f"Take Profit: {signal_record['take_profit']:.6f}\n"
        f"R:R: {signal_record.get('risk_reward', 0):.2f} | 24h Vol: {vol_str}"
    )


def scan_single_symbol(
    symbol: str,
    period: str,
    zigzag_period: Optional[int] = None,
    strategy_version: Optional[str] = None,
    mtf_enabled: Optional[bool] = None,
    htf_period: Optional[str] = None,
    volume: Optional[float] = None,
    klines_override: Optional[Any] = None,
    notify: bool = True,
    save_to_db: bool = True,
    cooldown_seconds: Optional[int] = None,
    trigger_source: str = "rest",
) -> List[Dict[str, Any]]:
    """Scan one symbol on a single timeframe using cached WS bars or a single REST kline call."""
    clean_symbol = validate_symbol(symbol)
    resolved_period = resolve_bybit_interval(period)

    scanner_cfg = core_config.get_scanner_settings()
    runtime_cfg = core_config.get_settings()

    eff_zigzag = int(zigzag_period if zigzag_period is not None else scanner_cfg.get("zigzag_period", 10))
    eff_version = str(
        strategy_version if strategy_version is not None else scanner_cfg.get("strategy_version", "v2")
    )
    eff_mtf = bool(mtf_enabled if mtf_enabled is not None else scanner_cfg.get("mtf_enabled", True))
    eff_htf_raw = htf_period if htf_period is not None else str(scanner_cfg.get("period_2", "1h"))
    eff_cooldown = int(
        cooldown_seconds if cooldown_seconds is not None else runtime_cfg.signal_cooldown_seconds
    )

    mgr = get_stream_manager()
    klines: Optional[Any] = klines_override
    if klines is None:
        klines = mgr.get_cached_klines(clean_symbol, resolved_period)
    if klines is None:
        klines = bybit_client.fetch_klines(clean_symbol, resolved_period, limit=300)
    if not klines:
        return []

    _, highs, lows, closes, _, _ = normalize_candles(klines)
    if not closes:
        return []

    telemetry.scanner_symbols_scanned_total.labels(period=resolved_period).inc()
    if trigger_source == "websocket":
        telemetry.scanner_ws_triggered_scans_total.inc()

    evaluation = evaluate_signals(
        closes=closes,
        highs=highs,
        lows=lows,
        zigzag_period=eff_zigzag,
        strategy_version=eff_version,
    )
    sig_dir = str(evaluation.get("signal") or "none").lower()
    if sig_dir not in ("long", "short"):
        return []

    direction = sig_dir.upper()
    htf_bias_info: Optional[Dict[str, Any]] = None
    if eff_mtf and eff_htf_raw:
        resolved_htf = resolve_bybit_interval(eff_htf_raw)
        if resolved_htf != resolved_period:
            htf_bias_info = _get_or_compute_htf_bias(
                symbol=clean_symbol,
                htf_interval=resolved_htf,
                stream_manager=mgr,
            )
            if not passes_mtf_filter(direction, str(htf_bias_info.get("bias", "NEUTRAL"))):
                return []

    if not _check_and_mark_cooldown(clean_symbol, resolved_period, direction, eff_cooldown):
        return []

    now_iso = datetime.now(timezone.utc).isoformat()
    signal_record: Dict[str, Any] = {
        "symbol": clean_symbol,
        "period": resolved_period,
        "direction": direction,
        "price": float(evaluation["entry"]),
        "stop_loss": float(evaluation["stop_loss"]),
        "take_profit": float(evaluation["take_profit"]),
        "volume": float(volume) if volume is not None else None,
        "pattern": str(evaluation.get("pattern") or ""),
        "fib_levels": evaluation.get("fib_levels"),
        "reason": str(evaluation.get("reason") or ""),
        "risk_reward": float(evaluation.get("risk_reward") or 0.0),
        "strategy_version": str(evaluation.get("version") or eff_version),
        "htf_bias": htf_bias_info.get("bias") if htf_bias_info else None,
        "trigger_source": trigger_source,
        "created_at": now_iso,
    }

    telemetry.scanner_signals_found_total.labels(direction=direction, period=resolved_period).inc()

    if save_to_db:
        signal_id = db.save_signal(
            symbol=clean_symbol,
            period=resolved_period,
            direction=direction,
            price=signal_record["price"],
            stop_loss=signal_record["stop_loss"],
            take_profit=signal_record["take_profit"],
            volume=signal_record["volume"],
            pattern=signal_record["pattern"],
            fib_levels=signal_record["fib_levels"],
            reason=signal_record["reason"],
            risk_reward=signal_record["risk_reward"],
            created_at=now_iso,
        )
        signal_record["id"] = signal_id

    if notify:
        try:
            telegram_notifier.notify_active_subscribers(_format_signal_notification(signal_record))
        except Exception as exc:
            logging_utils.add_log("warning", "NotifySignalFailed", str(exc))

    with _scanner_lock:
        _scanner_status["found_signals"] = int(_scanner_status.get("found_signals", 0)) + 1
        _scanner_status["last_signal_time"] = now_iso

    return [signal_record]


def process_confirmed_ws_event(
    event: Dict[str, Any],
    stream_manager: Optional[BybitPublicStreamManager] = None,
    notify: bool = True,
    save_to_db: bool = True,
) -> List[Dict[str, Any]]:
    """Handle a confirmed WebSocket candle close event and trigger an event-driven scan."""
    if not isinstance(event, dict) or event.get("confirm") is not True:
        return []
    raw_symbol = event.get("symbol")
    raw_interval = event.get("interval")
    if not raw_symbol or not raw_interval:
        return []

    clean_symbol = validate_symbol(str(raw_symbol))
    resolved_interval = resolve_bybit_interval(str(raw_interval))
    _invalidate_htf_bias(clean_symbol, resolved_interval)

    mgr = stream_manager or get_stream_manager()
    cached = mgr.get_cached_klines(clean_symbol, resolved_interval)

    return scan_single_symbol(
        symbol=clean_symbol,
        period=resolved_interval,
        klines_override=cached,
        notify=notify,
        save_to_db=save_to_db,
        trigger_source="websocket",
    )


async def run_ws_kline_consumer(
    stream_manager: BybitPublicStreamManager,
    stop_event: asyncio.Event,
) -> None:
    """Continuously drain confirmed kline events from WebSocket queue and evaluate signals."""
    while not stop_event.is_set():
        try:
            event = await asyncio.wait_for(stream_manager.confirmed_kline_queue.get(), timeout=0.5)
        except asyncio.TimeoutError:
            continue
        except asyncio.CancelledError:
            break

        try:
            await asyncio.to_thread(process_confirmed_ws_event, event, stream_manager)
        except Exception as exc:
            logger.warning("Failed to process confirmed WS kline event: %s", exc)
        finally:
            stream_manager.confirmed_kline_queue.task_done()


def _run_rest_sweep(
    symbols: List[Dict[str, Any]],
    period: str,
    max_workers: int,
) -> None:
    """Execute a bounded ThreadPoolExecutor REST scan sweep across symbols."""
    start_ts = time.perf_counter()
    total = len(symbols)
    scanned = 0

    with _scanner_lock:
        _scanner_status["total_symbols"] = total
        _scanner_status["scanned_symbols"] = 0
        _scanner_status["current_period"] = period

    with ThreadPoolExecutor(max_workers=max(1, int(max_workers))) as pool:
        future_to_symbol = {
            pool.submit(
                scan_single_symbol,
                item["symbol"],
                period,
                volume=item.get("volume"),
                trigger_source="rest",
            ): item["symbol"]
            for item in symbols
        }
        for future in as_completed(future_to_symbol):
            sym = future_to_symbol[future]
            if _scanner_stop_event.is_set():
                break
            try:
                future.result()
            except Exception as exc:
                logging_utils.add_log("warning", "RestSweepSymbolError", f"{sym}: {exc}")
            scanned += 1
            with _scanner_lock:
                _scanner_status["scanned_symbols"] = scanned
                _scanner_status["current_symbol"] = sym

    elapsed = time.perf_counter() - start_ts
    telemetry.scanner_cycle_duration_seconds.observe(elapsed)
    with _scanner_lock:
        _scanner_status["last_scan_at"] = datetime.now(timezone.utc).isoformat()
        _scanner_status["scan_cycle_latency_ms"] = round(elapsed * 1000.0, 2)


async def _hybrid_scanner_loop() -> None:
    """Run hybrid WS-triggered scanner with automatic REST fallback when WS is disconnected."""
    async_stop = asyncio.Event()
    mgr = get_stream_manager()
    consumer_task: Optional[asyncio.Task[None]] = None
    ws_started_here = False

    try:
        while not _scanner_stop_event.is_set():
            scanner_cfg = core_config.get_scanner_settings()
            runtime_cfg = core_config.get_settings()

            period_1 = str(scanner_cfg.get("period_1", "15m"))
            period_2 = str(scanner_cfg.get("period_2", "1h"))
            resolved_p1 = resolve_bybit_interval(period_1)
            resolved_p2 = resolve_bybit_interval(period_2)
            wait_time = max(5, int(scanner_cfg.get("wait_time", 60)))
            ws_enabled = bool(scanner_cfg.get("ws_trigger_enabled", True))
            mtf_enabled = bool(scanner_cfg.get("mtf_enabled", True))

            try:
                symbols = await asyncio.to_thread(bybit_client.fetch_filtered_symbols)
            except Exception as exc:
                logging_utils.add_log("error", "ScannerSymbolFetchError", str(exc))
                symbols = []

            with _scanner_lock:
                _scanner_status["total_symbols"] = len(symbols)
                _scanner_status["current_period"] = resolved_p1

            if ws_enabled and symbols:
                ws_symbols = symbols[:50]
                topics = [f"kline.{resolved_p1}.{item['symbol']}" for item in ws_symbols]
                if mtf_enabled and resolved_p2 != resolved_p1:
                    topics.extend(f"kline.{resolved_p2}.{item['symbol']}" for item in ws_symbols)

                await mgr.subscribe(topics)
                if not mgr.connected:
                    await mgr.start()
                    ws_started_here = True

                if consumer_task is None or consumer_task.done():
                    consumer_task = asyncio.create_task(run_ws_kline_consumer(mgr, async_stop))

            ws_connected = mgr.get_status().get("connected", False)
            with _scanner_lock:
                _scanner_status["ws_connected"] = bool(ws_connected)

            if ws_enabled and ws_connected:
                with _scanner_lock:
                    _scanner_status["status"] = "running"
                    _scanner_status["mode"] = "websocket"
                    _scanner_status["last_scan_at"] = datetime.now(timezone.utc).isoformat()
            else:
                with _scanner_lock:
                    _scanner_status["status"] = "running"
                    _scanner_status["mode"] = "rest_fallback" if ws_enabled else "rest"
                if symbols:
                    await asyncio.to_thread(
                        _run_rest_sweep,
                        symbols,
                        resolved_p1,
                        runtime_cfg.scanner_max_workers,
                    )

            with _scanner_lock:
                if not _scanner_stop_event.is_set():
                    _scanner_status["status"] = "waiting"

            deadline = time.monotonic() + wait_time
            while not _scanner_stop_event.is_set() and time.monotonic() < deadline:
                await asyncio.sleep(0.5)
    finally:
        async_stop.set()
        if consumer_task is not None and not consumer_task.done():
            consumer_task.cancel()
            try:
                await consumer_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        if ws_started_here:
            try:
                await mgr.stop()
            except Exception:
                pass
        with _scanner_lock:
            _scanner_status["status"] = "stopped"
            _scanner_status["mode"] = "stopped"
            _scanner_status["ws_connected"] = False


def _scanner_thread_entry() -> None:
    try:
        asyncio.run(_hybrid_scanner_loop())
    except Exception as exc:
        logging_utils.add_log("error", "ScannerThreadError", str(exc))
        with _scanner_lock:
            _scanner_status["status"] = "stopped"
            _scanner_status["mode"] = "stopped"


def start_scanner() -> Dict[str, Any]:
    """Start the hybrid background market scanner if not already running."""
    global _scanner_thread
    with _scanner_lock:
        if _scanner_thread is not None and _scanner_thread.is_alive():
            return {"status": "running", "message": "Scanner is already running."}

        _scanner_stop_event.clear()
        _scanner_status["status"] = "running"
        _scanner_status["mode"] = "initializing"
        _scanner_thread = threading.Thread(
            target=_scanner_thread_entry,
            name="BybitHybridScanner",
            daemon=True,
        )
        _scanner_thread.start()
        return {"status": "success", "message": "Scanner started."}


def stop_scanner() -> Dict[str, Any]:
    """Stop the hybrid background market scanner gracefully."""
    global _scanner_thread
    _scanner_stop_event.set()
    with _scanner_lock:
        thread = _scanner_thread

    if thread is not None and thread.is_alive():
        thread.join(timeout=5.0)

    with _scanner_lock:
        _scanner_thread = None
        _scanner_status["status"] = "stopped"
        _scanner_status["mode"] = "stopped"
        _scanner_status["ws_connected"] = False

    return {"status": "success", "message": "Scanner stopped."}


def get_scanner_status() -> Dict[str, Any]:
    """Return a thread-safe snapshot of current scanner state and counters."""
    with _scanner_lock:
        snapshot = dict(_scanner_status)
    ws_status = get_stream_manager().get_status()
    snapshot["ws_connected"] = bool(ws_status.get("connected", False))
    return snapshot


# Aliases for compatibility with CLI and Telegram helpers
F_Start_Scanner = start_scanner
F_Stop_Scanner = stop_scanner
F_Get_Status_Scanner = get_scanner_status
