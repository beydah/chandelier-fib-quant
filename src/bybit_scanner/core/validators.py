"""Pure Python input validators and interval converters (zero FastAPI imports)."""

import re
from typing import Dict

_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}$")
_INTERVAL_RE = re.compile(
    r"^(1|3|5|15|30|60|120|240|360|720|D|W|M|1m|3m|5m|15m|30m|1h|2h|4h|6h|12h|1d|1w)$"
)
_PARITY_RE = re.compile(r"^[A-Z0-9]{2,10}$")

BYBIT_INTERVAL_MAP: Dict[str, str] = {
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

_INTERVAL_MINUTES: Dict[str, int] = {
    "1": 1,
    "3": 3,
    "5": 5,
    "15": 15,
    "30": 30,
    "60": 60,
    "120": 120,
    "240": 240,
    "360": 360,
    "720": 720,
    "D": 1440,
    "W": 10080,
    "M": 43200,
}


def validate_symbol(symbol: str) -> str:
    """Validate and normalize a trading symbol against strict alphanumeric bounds."""
    if not isinstance(symbol, str) or symbol != symbol.strip():
        raise ValueError("Invalid symbol format.")
    normalized = symbol.upper()
    if not _SYMBOL_RE.fullmatch(normalized):
        raise ValueError("Symbol must match ^[A-Z0-9]{2,20}$.")
    return normalized


def validate_interval(interval: str) -> str:
    """Validate a Bybit kline interval string."""
    if not isinstance(interval, str) or not _INTERVAL_RE.fullmatch(interval):
        raise ValueError(f"Unsupported kline interval: {interval!r}.")
    return interval


def resolve_bybit_interval(interval: str) -> str:
    """Convert human-friendly timeframes (e.g. 15m, 1h) to Bybit V5 interval codes."""
    validated = validate_interval(interval)
    return BYBIT_INTERVAL_MAP.get(validated, validated)


def interval_to_minutes(interval: str) -> int:
    """Convert a supported Bybit or human-friendly interval string into minutes."""
    resolved = resolve_bybit_interval(interval)
    minutes = _INTERVAL_MINUTES.get(resolved)
    if minutes is None:
        raise ValueError(f"Unsupported kline interval: {interval!r}.")
    return minutes


def validate_parity(parity: str) -> str:
    """Validate and normalize a quote-currency parity filter (e.g. USDT)."""
    if not isinstance(parity, str):
        raise ValueError("Parity must be a string.")
    normalized = parity.strip().upper()
    if not _PARITY_RE.fullmatch(normalized):
        raise ValueError("Parity must match ^[A-Z0-9]{2,10}$.")
    return normalized
