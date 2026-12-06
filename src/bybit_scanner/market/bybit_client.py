"""Keyless Bybit V5 market data client with bounded retries and paginated history."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional, TypeVar

from pybit.unified_trading import HTTP

from bybit_scanner.core import config as core_config
from bybit_scanner.core import logging_utils
from bybit_scanner.core.validators import resolve_bybit_interval, validate_parity, validate_symbol

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

_session_lock = threading.Lock()
_session: Optional[HTTP] = None
_session_testnet: Optional[bool] = None

_MAX_RETRIES = 3
_RETRY_BASE_SECONDS = 0.5
_MAX_RETRY_DELAY_SECONDS = 4.0


def _get_session() -> HTTP:
    """Return a cached keyless Bybit V5 HTTP session aligned with current testnet config."""
    global _session, _session_testnet
    testnet = bool(core_config.get_settings().bybit_testnet)
    with _session_lock:
        if _session is None or _session_testnet != testnet:
            _session = HTTP(testnet=testnet)
            _session_testnet = testnet
        return _session


def reset_session() -> None:
    """Clear the cached Bybit V5 HTTP session."""
    global _session, _session_testnet
    with _session_lock:
        _session = None
        _session_testnet = None


def _execute_with_retries(operation_name: str, func: Callable[[], _T]) -> _T:
    """Execute a synchronous Bybit HTTP call with bounded exponential backoff."""
    last_exc: Optional[Exception] = None
    for attempt in range(_MAX_RETRIES):
        try:
            return func()
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "Bybit HTTP %s failed (attempt %d/%d): %s",
                operation_name,
                attempt + 1,
                _MAX_RETRIES,
                exc,
            )
            if attempt < _MAX_RETRIES - 1:
                delay = min(_MAX_RETRY_DELAY_SECONDS, _RETRY_BASE_SECONDS * (2**attempt))
                time.sleep(delay)

    assert last_exc is not None
    logging_utils.add_log("error", f"BybitClient:{operation_name}", str(last_exc))
    raise last_exc


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _extract_result_list(response: Any) -> List[Any]:
    """Validate a Bybit V5 response envelope and extract `result.list`."""
    if not isinstance(response, dict):
        raise RuntimeError(f"Unexpected Bybit response type: {type(response).__name__}")
    ret_code = response.get("retCode", 0)
    if ret_code not in (0, "0", None):
        ret_msg = response.get("retMsg", "Unknown Bybit API error")
        raise RuntimeError(f"Bybit API error {ret_code}: {ret_msg}")
    result = response.get("result") or {}
    raw_list = result.get("list")
    return list(raw_list) if isinstance(raw_list, list) else []


def _parse_kline_rows(rows: List[Any]) -> Dict[str, List[Any]]:
    """Parse Bybit V5 kline rows into chronological OHLCV column lists."""
    parsed_by_ts: Dict[int, tuple[int, float, float, float, float, float]] = {}
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        try:
            ts = int(row[0])
            open_px = float(row[1])
            high_px = float(row[2])
            low_px = float(row[3])
            close_px = float(row[4])
            vol = float(row[5])
        except (TypeError, ValueError):
            continue
        parsed_by_ts[ts] = (ts, open_px, high_px, low_px, close_px, vol)

    ordered = [parsed_by_ts[ts] for ts in sorted(parsed_by_ts)]
    return {
        "timestamps": [item[0] for item in ordered],
        "opens": [item[1] for item in ordered],
        "highs": [item[2] for item in ordered],
        "lows": [item[3] for item in ordered],
        "closes": [item[4] for item in ordered],
        "volumes": [item[5] for item in ordered],
    }


def fetch_klines(
    symbol: str,
    interval: str,
    limit: int = 300,
) -> Optional[Dict[str, List[Any]]]:
    """Fetch chronological OHLCV klines for a linear perpetual symbol in a single HTTP call."""
    clean_symbol = validate_symbol(symbol)
    resolved_interval = resolve_bybit_interval(interval)
    bounded_limit = max(1, min(int(limit), 1000))

    def _call() -> Dict[str, Any]:
        session = _get_session()
        return session.get_kline(
            category="linear",
            symbol=clean_symbol,
            interval=resolved_interval,
            limit=bounded_limit,
        )

    response = _execute_with_retries("fetch_klines", _call)
    rows = _extract_result_list(response)
    if not rows:
        return None
    parsed = _parse_kline_rows(rows)
    return parsed if parsed["closes"] else None


def fetch_historical_klines(
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    max_pages: int = 50,
) -> Dict[str, List[Any]]:
    """
    Fetch historical OHLCV klines using limit=1000 backward pagination from end_ms to start_ms.

    Results are deduplicated by timestamp and returned in strict ascending chronological order.
    """
    clean_symbol = validate_symbol(symbol)
    resolved_interval = resolve_bybit_interval(interval)
    start_bound = int(start_ms)
    end_bound = int(end_ms)
    if end_bound < start_bound:
        raise ValueError("end_ms must be greater than or equal to start_ms.")

    deduped: Dict[int, tuple[int, float, float, float, float, float]] = {}
    cursor_end = end_bound
    pages = 0

    while cursor_end >= start_bound and pages < max(1, int(max_pages)):
        pages += 1
        current_end = cursor_end

        def _call(end_ts: int = current_end) -> Dict[str, Any]:
            session = _get_session()
            return session.get_kline(
                category="linear",
                symbol=clean_symbol,
                interval=resolved_interval,
                start=start_bound,
                end=end_ts,
                limit=1000,
            )

        response = _execute_with_retries("fetch_historical_klines", _call)
        rows = _extract_result_list(response)
        if not rows:
            break

        batch_timestamps: List[int] = []
        new_count = 0
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                continue
            try:
                ts = int(row[0])
                open_px = float(row[1])
                high_px = float(row[2])
                low_px = float(row[3])
                close_px = float(row[4])
                vol = float(row[5])
            except (TypeError, ValueError):
                continue

            batch_timestamps.append(ts)
            if start_bound <= ts <= end_bound:
                if ts not in deduped:
                    new_count += 1
                deduped[ts] = (ts, open_px, high_px, low_px, close_px, vol)

        if not batch_timestamps:
            break

        earliest_ts = min(batch_timestamps)
        if earliest_ts <= start_bound or new_count == 0:
            break
        cursor_end = earliest_ts - 1

    ordered = [deduped[ts] for ts in sorted(deduped)]
    return {
        "timestamps": [item[0] for item in ordered],
        "opens": [item[1] for item in ordered],
        "highs": [item[2] for item in ordered],
        "lows": [item[3] for item in ordered],
        "closes": [item[4] for item in ordered],
        "volumes": [item[5] for item in ordered],
    }


def _fetch_linear_instruments() -> Dict[str, Dict[str, Any]]:
    """Fetch active linear perpetual instrument metadata keyed by symbol."""
    instruments: Dict[str, Dict[str, Any]] = {}
    cursor = ""
    for _ in range(10):
        page_cursor = cursor

        def _call(next_cursor: str = page_cursor) -> Dict[str, Any]:
            session = _get_session()
            kwargs: Dict[str, Any] = {"category": "linear", "limit": 1000}
            if next_cursor:
                kwargs["cursor"] = next_cursor
            return session.get_instruments_info(**kwargs)

        response = _execute_with_retries("get_instruments_info", _call)
        rows = _extract_result_list(response)
        for item in rows:
            if not isinstance(item, dict):
                continue
            sym = str(item.get("symbol") or "").upper()
            if not sym:
                continue
            instruments[sym] = item

        result_obj = response.get("result") or {}
        next_page = str(result_obj.get("nextPageCursor") or "").strip()
        if not next_page or next_page == cursor:
            break
        cursor = next_page
    return instruments


def _fetch_linear_tickers() -> List[Dict[str, Any]]:
    """Fetch all linear market tickers."""

    def _call() -> Dict[str, Any]:
        session = _get_session()
        return session.get_tickers(category="linear")

    response = _execute_with_retries("get_tickers", _call)
    return [row for row in _extract_result_list(response) if isinstance(row, dict)]


def fetch_filtered_symbols(
    parity: Optional[str] = None,
    min_leverage: Optional[int] = None,
    min_volume: Optional[float] = None,
    max_volume: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """Return active linear perpetual symbols filtered by parity, max leverage, and 24h turnover."""
    cfg = core_config.get_scanner_settings()
    clean_parity = validate_parity(parity if parity is not None else str(cfg.get("parity", "USDT")))
    req_leverage = int(min_leverage if min_leverage is not None else cfg.get("min_leverage", 10))
    vol_min = float(min_volume if min_volume is not None else cfg.get("min_volume", 5_000_000))
    vol_max = float(max_volume if max_volume is not None else cfg.get("max_volume", 10_000_000_000))

    instruments = _fetch_linear_instruments()
    tickers = _fetch_linear_tickers()

    matched: List[Dict[str, Any]] = []
    for ticker in tickers:
        sym = str(ticker.get("symbol") or "").upper()
        if not sym or not sym.endswith(clean_parity):
            continue

        inst = instruments.get(sym)
        if inst is not None:
            if str(inst.get("status") or "").lower() != "trading":
                continue
            quote_coin = str(inst.get("quoteCoin") or "").upper()
            if quote_coin and quote_coin != clean_parity:
                continue
            lev_filter = inst.get("leverageFilter") or {}
            max_lev = _safe_float(lev_filter.get("maxLeverage"), 0.0)
            if max_lev < req_leverage:
                continue
        else:
            max_lev = float(req_leverage)

        turnover_24h = _safe_float(ticker.get("turnover24h"), 0.0)
        if turnover_24h <= 0:
            turnover_24h = _safe_float(ticker.get("volume24h"), 0.0) * _safe_float(ticker.get("lastPrice"), 0.0)
        if turnover_24h < vol_min or turnover_24h > vol_max:
            continue

        matched.append(
            {
                "symbol": sym,
                "volume": round(turnover_24h, 2),
                "last_price": _safe_float(ticker.get("lastPrice"), 0.0),
                "max_leverage": max_lev,
            }
        )

    matched.sort(key=lambda item: float(item["volume"]), reverse=True)
    return matched


def fetch_top_volume_symbols(limit: int = 20, parity: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return the top linear perpetual symbols ranked by 24h quote turnover."""
    bounded_limit = max(1, min(int(limit), 200))
    cfg = core_config.get_scanner_settings()
    clean_parity = validate_parity(parity if parity is not None else str(cfg.get("parity", "USDT")))

    tickers = _fetch_linear_tickers()
    ranked: List[Dict[str, Any]] = []
    for ticker in tickers:
        sym = str(ticker.get("symbol") or "").upper()
        if not sym or not sym.endswith(clean_parity):
            continue
        turnover_24h = _safe_float(ticker.get("turnover24h"), 0.0)
        if turnover_24h <= 0:
            turnover_24h = _safe_float(ticker.get("volume24h"), 0.0) * _safe_float(ticker.get("lastPrice"), 0.0)
        ranked.append(
            {
                "symbol": sym,
                "volume": round(turnover_24h, 2),
                "last_price": _safe_float(ticker.get("lastPrice"), 0.0),
                "price_change_24h_pct": round(_safe_float(ticker.get("price24hPcnt"), 0.0) * 100.0, 4),
            }
        )

    ranked.sort(key=lambda item: float(item["volume"]), reverse=True)
    return ranked[:bounded_limit]


def fetch_symbol_volume(symbol: str) -> Optional[float]:
    """Fetch 24h quote turnover for a single linear perpetual symbol."""
    clean_symbol = validate_symbol(symbol)

    def _call() -> Dict[str, Any]:
        session = _get_session()
        return session.get_tickers(category="linear", symbol=clean_symbol)

    response = _execute_with_retries("fetch_symbol_volume", _call)
    rows = _extract_result_list(response)
    if not rows:
        return None
    item = rows[0]
    turnover = _safe_float(item.get("turnover24h"), 0.0)
    if turnover <= 0:
        turnover = _safe_float(item.get("volume24h"), 0.0) * _safe_float(item.get("lastPrice"), 0.0)
    return round(turnover, 2)


# Convenience aliases used by CLI and internal callers
get_klines = fetch_klines
F_Get_Klines = fetch_klines
F_Get_Symbol = fetch_filtered_symbols
F_Get_Volume = fetch_symbol_volume
