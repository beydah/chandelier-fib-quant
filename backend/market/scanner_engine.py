# ----- HEADER --------------------------------------------------
# File: scanner_engine.py
# Description: Thread-safe market scanner engine with signal deduplication and DB persistence.

# ----- LIBRARY --------------------------------------------------

import concurrent.futures as L_Futures
import threading as L_Thread
import time as L_Time
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.core import config as M_Bybit
from backend.core import database as DB
from backend.logger import log_service as M_Log
from backend.market import bybit_service as S_Bybit
from backend.notification import telegram_service as S_Telegram
from backend.notification import user_repository as M_Telegram
from backend.trade import signal_logic as S_Strategy
from backend.trade.signal_queue import Signal_Que as S_Signal_Que

# ----- VARIABLE --------------------------------------------------

_stats_lock = L_Thread.RLock()
_scanner_thread: Optional[L_Thread.Thread] = None
_scanner_stop_event: Optional[L_Thread.Event] = None
_scanner_status: str = "stopped"

# Scanner status information (guarded by _stats_lock)
_scanner_stats: Dict[str, Any] = {
    "total_symbols": 0,
    "scanned_symbols": 0,
    "current_symbol": "-",
    "current_period": "-",
    "found_signals": 0,
    "last_signal_time": None,
    "current_price": "-",
    "last_zigzag_level": "-",
    "last_fibo_level": "-",
}

# Deduplication cooldown tracking: (symbol, period, direction) -> monotonic timestamp
_signal_cooldowns: Dict[Tuple[str, str, str], float] = {}

# Callback to clear the Recent Activities table
_activity_table_clear_callback: Optional[Callable[[], None]] = None


def set_activity_table_clear_callback(cb: Optional[Callable[[], None]]) -> None:
    global _activity_table_clear_callback
    _activity_table_clear_callback = cb


def clear_signal_cooldowns() -> None:
    """Clear active signal deduplication cooldown entries."""
    with _stats_lock:
        _signal_cooldowns.clear()


# ----- FUNCTION --------------------------------------------------


def F_Get_Price(symbol: str) -> str:
    """Return the latest 1m close price formatted to 8 decimals."""
    try:
        closes = S_Bybit.F_Get_Close(symbol, "1")
        if closes:
            return f"{closes[-1]:.8f}"
        return "-"
    except Exception:
        return "-"


def F_Get_Zigzag(closes: List[float], highs: List[float], lows: List[float], zigzag_period: int) -> str:
    """Calculate the most recent ZigZag pivot price formatted to 8 decimals."""
    try:
        zigzag = S_Strategy.F_Get_ZigZag_Periodic(closes, zigzag_period)
        if zigzag:
            return f"{zigzag[-1]:.8f}"
        return "-"
    except Exception:
        return "-"


def _is_on_cooldown(symbol: str, period: str, direction: str, cooldown_seconds: float) -> bool:
    if cooldown_seconds <= 0:
        return False
    key = (symbol.upper(), str(period), direction.upper())
    now = L_Time.monotonic()
    with _stats_lock:
        last_sent = _signal_cooldowns.get(key)
        if last_sent is not None and (now - last_sent) < cooldown_seconds:
            return True
        _signal_cooldowns[key] = now
        return False


def _emit_signal(
    symbol: str,
    period: str,
    direction: str,
    signal_result: Dict[str, Any],
    current_price_str: str,
    volume: float,
    notify: bool,
    save_to_db: bool,
    cooldown_seconds: float,
) -> Optional[Dict[str, Any]]:
    fibo_levels = signal_result.get("fib_levels") or {}
    stop_loss = float(signal_result.get("stop_loss") or fibo_levels.get("1.272") or 0.0)
    take_profit = float(signal_result.get("take_profit") or fibo_levels.get("0.0") or 0.0)
    if stop_loss <= 0 or take_profit <= 0:
        return None

    if _is_on_cooldown(symbol, period, direction, cooldown_seconds):
        return None

    now_hms = L_Time.strftime("%H:%M:%S")
    with _stats_lock:
        _scanner_stats["found_signals"] += 1
        _scanner_stats["last_signal_time"] = now_hms

    risk_reward = signal_result.get("risk_reward", 0.0)
    pattern = signal_result.get("pattern", "HH-LH-HH" if direction == "LONG" else "LL-LH-LL")
    reason = signal_result.get("reason", "")

    log_title = "LongSignal" if direction == "LONG" else "ShortSignal"
    log_message = (
        f"{direction} SIGNAL | Symbol: {symbol} | Period: {period} | "
        f"Price: {current_price_str} | Stop Loss: {stop_loss:.8f} | "
        f"Take Profit: {take_profit:.8f} | R:R: {risk_reward}"
    )
    M_Log.F_Add_Log("transaction", log_title, log_message)

    if save_to_db:
        DB.save_signal(
            symbol=symbol,
            period=str(period),
            direction=direction,
            price=current_price_str,
            stop_loss=stop_loss,
            take_profit=take_profit,
            volume=volume,
            pattern=pattern,
            fib_levels=fibo_levels,
            reason=reason,
            risk_reward=risk_reward,
        )

    if notify:
        icon = "🟢" if direction == "LONG" else "🔴"
        telegram_message = (
            f"{icon} {direction} SIGNAL\n\n"
            f"Symbol: {symbol}\n"
            f"Period: {period}\n"
            f"Price: {current_price_str}\n"
            f"SL: {stop_loss:.6f} | TP: {take_profit:.6f}"
        )
        users = M_Telegram.F_Get_All_Users()
        for user_id, user_data in users.items():
            if user_data.get("user_active", False):
                S_Telegram.F_Send_Message(user_id, telegram_message, parse_mode="HTML")

    signal_data = {
        "time": now_hms,
        "symbol": symbol,
        "period": str(period),
        "direction": direction,
        "price": current_price_str,
        "volume": volume,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "risk_reward": risk_reward,
        "fibo3": fibo_levels.get("0.382", "-"),
        "fibo4": fibo_levels.get("0.5", "-"),
        "fibo5": fibo_levels.get("0.618", "-"),
        "pattern": pattern,
        "reason": reason,
        "fib_0_0": fibo_levels.get("0.0", "-"),
        "fib_0_01": fibo_levels.get("0.01", "-"),
        "fib_0_236": fibo_levels.get("0.236", "-"),
        "fib_0_382": fibo_levels.get("0.382", "-"),
        "fib_1_0": fibo_levels.get("1.0", "-"),
    }
    S_Signal_Que.put(signal_data)
    return signal_data


def scan_single_symbol(
    symbol: str,
    period: str,
    zigzag_period: int = 10,
    volume: Optional[float] = None,
    notify: bool = True,
    save_to_db: bool = True,
    cooldown_seconds: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Fetch klines in one HTTP call and evaluate long/short ZigZag-Fibonacci signals."""
    with _stats_lock:
        _scanner_stats["current_symbol"] = symbol
        _scanner_stats["current_period"] = str(period)

    klines = S_Bybit.F_Get_Klines(symbol, str(period), limit=300)
    if not klines:
        return []

    closes = klines.get("closes", [])
    highs = klines.get("highs", [])
    lows = klines.get("lows", [])
    if not closes or not highs or not lows:
        return []

    current_price_str = f"{closes[-1]:.8f}"
    last_zigzag = F_Get_Zigzag(closes, highs, lows, zigzag_period)
    last_fibo = S_Strategy.F_Get_Fibonacci(closes, highs, lows, zigzag_period)

    with _stats_lock:
        _scanner_stats["current_price"] = current_price_str
        _scanner_stats["last_zigzag_level"] = last_zigzag
        _scanner_stats["last_fibo_level"] = last_fibo

    effective_cooldown = (
        float(cooldown_seconds)
        if cooldown_seconds is not None
        else float(M_Bybit.get_settings().signal_cooldown_seconds)
    )

    long_signal = S_Strategy.F_Get_Long_Signal(closes, highs, lows, zigzag_period)
    short_signal = S_Strategy.F_Get_Short_Signal(closes, highs, lows, zigzag_period)

    emitted: List[Dict[str, Any]] = []
    resolved_volume: Optional[float] = volume

    for direction, sig_res in (("LONG", long_signal), ("SHORT", short_signal)):
        if sig_res.get("signal") == direction.lower():
            if resolved_volume is None:
                resolved_volume = S_Bybit.F_Get_Volume(symbol)
            item = _emit_signal(
                symbol=symbol,
                period=str(period),
                direction=direction,
                signal_result=sig_res,
                current_price_str=current_price_str,
                volume=float(resolved_volume or 0.0),
                notify=notify,
                save_to_db=save_to_db,
                cooldown_seconds=effective_cooldown,
            )
            if item is not None:
                emitted.append(item)

    return emitted


def F_Scan(symbol_data: Dict[str, Any], periods_to_scan: List[str], zigzag_period: int) -> None:
    """Scan a single symbol across all configured periods."""
    symbol = symbol_data["symbol"]
    volume = symbol_data.get("volume")

    with _stats_lock:
        _scanner_stats["scanned_symbols"] += 1

    for period in periods_to_scan:
        if _scanner_stop_event is not None and _scanner_stop_event.is_set():
            break
        scan_single_symbol(
            symbol=symbol,
            period=str(period),
            zigzag_period=int(zigzag_period),
            volume=volume,
        )


def F_Scanner() -> None:
    """Main scanner loop executed in a background thread."""
    global _scanner_status

    max_workers = max(1, int(M_Bybit.get_settings().scanner_max_workers))
    stop_event = _scanner_stop_event
    if stop_event is None:
        return

    while not stop_event.is_set():
        try:
            with _stats_lock:
                _scanner_status = "running"

            settings = M_Bybit.F_Get_Settings()
            zigzag_period = int(settings.get("zigzag_period") or 10)
            period_str_1 = settings.get("period_1")
            period_str_2 = settings.get("period_2")
            wait_time = int(settings.get("wait_time") or 60)

            if not all([zigzag_period, period_str_1, period_str_2]):
                M_Log.F_Add_Log(
                    "error",
                    "ScannerLoop",
                    "Settings (zigzag_period, period_1, period_2) could not be loaded completely.",
                )
                stop_event.wait(60)
                continue

            period_map = M_Bybit.F_Get_Period()
            periods_to_scan = [
                period_map.get(str(period_str_1), str(period_str_1)),
                period_map.get(str(period_str_2), str(period_str_2)),
            ]
            symbols_to_scan = S_Bybit.F_Get_Symbol()

            if symbols_to_scan is None:
                M_Log.F_Add_Log(
                    "alert",
                    "ScannerLoop",
                    "Could not retrieve symbol list due to network error. Will retry in 30 seconds.",
                )
                with _stats_lock:
                    _scanner_status = "waiting"
                    _scanner_stats["current_symbol"] = "Waiting for connection..."
                stop_event.wait(30)
                continue

            with _stats_lock:
                _scanner_stats["total_symbols"] = len(symbols_to_scan)
                _scanner_stats["scanned_symbols"] = 0

            with L_Futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [
                    executor.submit(F_Scan, symbol_data, periods_to_scan, zigzag_period)
                    for symbol_data in symbols_to_scan
                    if not stop_event.is_set()
                ]
                for future in L_Futures.as_completed(futures):
                    if stop_event.is_set():
                        break
                    try:
                        future.result()
                    except Exception as e:
                        M_Log.F_Add_Log("error", "ScannerWorkerError", str(e))

            if stop_event.is_set():
                break

            with _stats_lock:
                _scanner_status = "waiting"
                _scanner_stats["current_symbol"] = "In waiting mode..."
                _scanner_stats["current_period"] = f"{wait_time}s"
                _scanner_stats["current_price"] = "-"
                _scanner_stats["last_zigzag_level"] = "-"
                _scanner_stats["last_fibo_level"] = "-"

            stop_event.wait(wait_time)
        except Exception as e:
            M_Log.F_Add_Log("error", "ScannerLoopError", str(e))
            with _stats_lock:
                _scanner_status = "waiting"
            stop_event.wait(60)

    with _stats_lock:
        _scanner_status = "stopped"


def F_Start_Scanner() -> Dict[str, str]:
    """Start the scanner background thread."""
    global _scanner_thread, _scanner_stop_event, _scanner_status

    with _stats_lock:
        if _scanner_status == "running":
            return {"status": "error", "message": "Scanner is already running."}
        _scanner_stats.update(
            {
                "total_symbols": 0,
                "scanned_symbols": 0,
                "current_symbol": "-",
                "current_period": "-",
                "found_signals": 0,
                "last_signal_time": None,
                "current_price": "-",
                "last_zigzag_level": "-",
                "last_fibo_level": "-",
            }
        )
        _scanner_stop_event = L_Thread.Event()
        _scanner_status = "running"

    if _activity_table_clear_callback:
        _activity_table_clear_callback()

    _scanner_thread = L_Thread.Thread(target=F_Scanner, name="ScannerEngine", daemon=True)
    _scanner_thread.start()
    return {"status": "success", "message": "Scanner started."}


def F_Stop_Scanner() -> Dict[str, str]:
    """Stop the running scanner thread."""
    global _scanner_thread, _scanner_status

    with _stats_lock:
        if _scanner_status not in ("running", "waiting"):
            return {"status": "error", "message": "Scanner is not running."}
        _scanner_status = "stopping"
        stop_event = _scanner_stop_event
        thread = _scanner_thread

    if stop_event is not None:
        stop_event.set()
    if thread is not None:
        thread.join(timeout=10)

    with _stats_lock:
        _scanner_thread = None
        _scanner_status = "stopped"
    return {"status": "success", "message": "Scanner stopped."}


def F_Get_Status_Scanner() -> Dict[str, Any]:
    """Return a thread-safe snapshot of scanner status and metrics."""
    with _stats_lock:
        return {
            "status": _scanner_status,
            "total_symbols": _scanner_stats["total_symbols"],
            "scanned_symbols": _scanner_stats["scanned_symbols"],
            "current_symbol": _scanner_stats["current_symbol"],
            "current_period": _scanner_stats["current_period"],
            "found_signals": _scanner_stats["found_signals"],
            "last_signal_time": _scanner_stats["last_signal_time"],
            "current_price": _scanner_stats["current_price"],
            "last_zigzag_level": _scanner_stats["last_zigzag_level"],
            "last_fibo_level": _scanner_stats["last_fibo_level"],
        }
