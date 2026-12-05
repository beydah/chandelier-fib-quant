# ----- HEADER --------------------------------------------------
# File: bybit_service.py
# Description: Keyless-capable Bybit V5 REST client with bounded retries and single-call klines.

# ----- LIBRARY --------------------------------------------------

import threading as L_Threading
import time as L_Time
from typing import Any, Callable, Dict, List, Optional, Union

from pybit.unified_trading import HTTP as L_Bybit_HTTP

from backend.core import config as M_Bybit
from backend.logger import log_service as M_Log

# ----- VARIABLE --------------------------------------------------

_session_lock = L_Threading.Lock()
_session: Optional[L_Bybit_HTTP] = None
_PLACEHOLDER_VALUES = frozenset({"", "YOUR_API_KEY_HERE", "YOUR_SECRET_KEY_HERE"})

# ----- FUNCTION --------------------------------------------------


def _is_valid_credential(value: Optional[str]) -> bool:
    return bool(value and value.strip() and value.strip() not in _PLACEHOLDER_VALUES)


def reset_session() -> None:
    """Reset cached Bybit HTTP session (useful after settings or credential changes)."""
    global _session
    with _session_lock:
        _session = None


def _get_session() -> L_Bybit_HTTP:
    """Return or lazily create the Bybit HTTP session (supports keyless public access)."""
    global _session
    with _session_lock:
        if _session is None:
            keys = M_Bybit.F_Get_Bot_Keys()
            api_key = keys.get("main_api_key")
            secret_key = keys.get("main_secret_key")
            testnet = bool(M_Bybit.get_settings().bybit_testnet)

            try:
                if _is_valid_credential(api_key) and _is_valid_credential(secret_key):
                    _session = L_Bybit_HTTP(
                        testnet=testnet,
                        api_key=api_key,
                        api_secret=secret_key,
                    )
                else:
                    _session = L_Bybit_HTTP(testnet=testnet)
            except Exception as e:
                M_Log.F_Add_Log("error", "BybitSessionInit", f"Failed to initialize Bybit session: {e}")
                raise
        return _session


def _handle_api_call(
    p_func: Callable[..., Any],
    *args: Any,
    max_retries: int = 3,
    base_delay: float = 1.0,
    **kwargs: Any,
) -> Any:
    """Execute a Bybit API call with bounded exponential-backoff retries."""
    last_error: Optional[Exception] = None
    for attempt in range(max_retries):
        try:
            return p_func(*args, **kwargs)
        except Exception as e:
            last_error = e
            error_msg = str(e)
            is_rate_limit = "429" in error_msg or "Too Many Requests" in error_msg
            is_transient = is_rate_limit or "timeout" in error_msg.lower() or "connection" in error_msg.lower()
            if is_transient and attempt < max_retries - 1:
                delay = base_delay * (2**attempt)
                tag = "RateLimit" if is_rate_limit else "NetworkTransient"
                M_Log.F_Add_Log(
                    "alert",
                    tag,
                    f"{getattr(p_func, '__name__', 'api_call')} retrying in {delay:.1f}s "
                    f"(attempt {attempt + 1}/{max_retries}): {e}",
                )
                L_Time.sleep(delay)
                continue
            raise
    if last_error is not None:
        raise last_error
    return None


def F_Get_Bybit_Symbol_Info() -> List[Dict[str, Any]]:
    """Fetch linear instrument metadata from Bybit public API with bounded retries."""
    try:
        session = _get_session()
        response = _handle_api_call(session.get_instruments_info, category="linear")
        return list((response or {}).get("result", {}).get("list", []))
    except Exception as e:
        M_Log.F_Add_Log("alert", "F_Get_Bybit_Symbol_Info", f"API error: {e}")
        return []


def F_Get_Bybit_Ticker_Info() -> List[Dict[str, Any]]:
    """Fetch linear ticker snapshots from Bybit public API with bounded retries."""
    try:
        session = _get_session()
        response = _handle_api_call(session.get_tickers, category="linear")
        return list((response or {}).get("result", {}).get("list", []))
    except Exception as e:
        M_Log.F_Add_Log("alert", "F_Get_Bybit_Ticker_Info", f"API error: {e}")
        return []


def F_Get_Symbol() -> Optional[List[Dict[str, Union[str, float]]]]:
    """Return a list of symbols filtered by quote parity and 24h turnover volume."""
    settings = M_Bybit.F_Get_Settings()
    parity = str(settings.get("parity", "USDT")).upper()
    min_volume = float(settings.get("min_volume", 0) or 0)
    raw_max_volume = settings.get("max_volume")
    max_volume = float(raw_max_volume) if raw_max_volume not in (None, "", 0) else None

    try:
        symbols_info = F_Get_Bybit_Symbol_Info()
        if not symbols_info:
            return None
        tickers = F_Get_Bybit_Ticker_Info()
        if not tickers:
            return None

        ticker_dict = {t["symbol"]: t for t in tickers if "symbol" in t}
        filtered: List[Dict[str, Union[str, float]]] = []
        for s in symbols_info:
            symbol = str(s.get("symbol", ""))
            if not symbol or (parity and not symbol.endswith(parity)):
                continue
            if s.get("status") and s.get("status") != "Trading":
                continue
            ticker = ticker_dict.get(symbol)
            if not ticker:
                continue
            volume = float(ticker.get("turnover24h", 0) or 0)
            if volume < min_volume:
                continue
            if max_volume is not None and max_volume > 0 and volume > max_volume:
                continue
            filtered.append({"symbol": symbol, "volume": volume})
        return filtered
    except Exception as e:
        M_Log.F_Add_Log("error", "F_Get_Symbol", str(e))
        return []


def F_Get_Klines(
    symbol: str,
    period: str,
    limit: int = 300,
) -> Optional[Dict[str, List[Any]]]:
    """Fetch chronological OHLCV klines in a single HTTP request per symbol/period."""
    try:
        session = _get_session()
        response = _handle_api_call(
            session.get_kline,
            category="linear",
            symbol=symbol,
            interval=str(period),
            limit=limit,
        )
        kline_list = list((response or {}).get("result", {}).get("list", []))
        if not kline_list:
            return {
                "timestamps": [],
                "opens": [],
                "highs": [],
                "lows": [],
                "closes": [],
                "volumes": [],
            }

        # Bybit V5 returns newest-first; reverse to chronological (Oldest -> Newest)
        ordered = list(reversed(kline_list))
        return {
            "timestamps": [int(item[0]) for item in ordered],
            "opens": [float(item[1]) for item in ordered],
            "highs": [float(item[2]) for item in ordered],
            "lows": [float(item[3]) for item in ordered],
            "closes": [float(item[4]) for item in ordered],
            "volumes": [float(item[5]) for item in ordered],
        }
    except Exception as e:
        M_Log.F_Add_Log("alert", "F_Get_Klines", f"Network error ({symbol}/{period}): {e}")
        return None


def F_Get_Close(p_symbol: str, p_period: str, limit: int = 300) -> List[float]:
    """Return chronological closing prices for a symbol/period."""
    klines = F_Get_Klines(p_symbol, p_period, limit=limit)
    return list(klines.get("closes", [])) if klines else []


def F_Get_High(p_symbol: str, p_period: str, limit: int = 300) -> List[float]:
    """Return chronological high prices for a symbol/period."""
    klines = F_Get_Klines(p_symbol, p_period, limit=limit)
    return list(klines.get("highs", [])) if klines else []


def F_Get_Low(p_symbol: str, p_period: str, limit: int = 300) -> List[float]:
    """Return chronological low prices for a symbol/period."""
    klines = F_Get_Klines(p_symbol, p_period, limit=limit)
    return list(klines.get("lows", [])) if klines else []


def F_Get_Volume(p_symbol: str) -> float:
    """Return 24h turnover volume for a symbol from Bybit."""
    try:
        session = _get_session()
        response = _handle_api_call(session.get_tickers, category="linear", symbol=p_symbol)
        tickers = (response or {}).get("result", {}).get("list", [])
        if tickers:
            return float(tickers[0].get("turnover24h", 0) or 0)
        return 0.0
    except Exception as e:
        M_Log.F_Add_Log("error", "F_Get_Volume", str(e))
        return 0.0
