"""Symbol-specific v3 strategy hyperparameter profiles with SQLite persistence."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any, Dict, Iterator, List, Optional, Tuple

from bybit_scanner.core import database as db

_SAFE_PAIR_RE = re.compile(r"^[A-Z0-9]{2,15}/[A-Z0-9]{2,10}(:[A-Z0-9]{2,10})?$")
_COMPACT_RE = re.compile(r"^[A-Z0-9]{2,20}$")


@dataclass(frozen=True)
class SymbolV3Profile:
    """Resolved v3 strategy hyperparameter profile for a trading symbol."""

    symbol: str
    chandelier_atr_mult: float
    breakeven_r: float
    trailing_entry_offset_pct: float
    source: str = "default"

    def to_dict(self) -> Dict[str, Any]:
        """Convert this profile into a JSON-serializable dictionary."""
        return asdict(self)

    def keys(self) -> Tuple[str, ...]:
        """Expose field names to support dict(profile) conversion."""
        return (
            "symbol",
            "chandelier_atr_mult",
            "breakeven_r",
            "trailing_entry_offset_pct",
            "source",
        )

    def items(self) -> List[Tuple[str, Any]]:
        """Expose key-value pairs for dict-style iteration."""
        return [(key, getattr(self, key)) for key in self.keys()]

    def get(self, key: str, default: Any = None) -> Any:
        """Support dict-style .get() lookups on the profile."""
        if key in self.keys():
            return getattr(self, key)
        return default

    def __getitem__(self, key: str) -> Any:
        if key in self.keys():
            return getattr(self, key)
        raise KeyError(key)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key in self.keys()

    def __iter__(self) -> Iterator[str]:
        return iter(self.keys())


DEFAULT_V3_PROFILES: Dict[str, SymbolV3Profile] = {
    "BTCUSDT": SymbolV3Profile(
        symbol="BTCUSDT",
        chandelier_atr_mult=3.8,
        breakeven_r=1.2,
        trailing_entry_offset_pct=0.003,
        source="default",
    ),
    "ETHUSDT": SymbolV3Profile(
        symbol="ETHUSDT",
        chandelier_atr_mult=2.5,
        breakeven_r=1.5,
        trailing_entry_offset_pct=0.002,
        source="default",
    ),
    "SOLUSDT": SymbolV3Profile(
        symbol="SOLUSDT",
        chandelier_atr_mult=3.2,
        breakeven_r=1.2,
        trailing_entry_offset_pct=0.005,
        source="default",
    ),
    "DEFAULT": SymbolV3Profile(
        symbol="DEFAULT",
        chandelier_atr_mult=3.0,
        breakeven_r=1.25,
        trailing_entry_offset_pct=0.003,
        source="default",
    ),
}

_CANONICAL_ORDER: Tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")


def normalize_v3_symbol(symbol: Optional[str]) -> str:
    """Normalize CCXT, hyphenated, or lowercase symbols into canonical compact form (e.g. BTCUSDT)."""
    if symbol is None:
        return "DEFAULT"
    if not isinstance(symbol, str):
        raise ValueError("Invalid symbol format.")

    cleaned = symbol.strip().upper()
    if not cleaned:
        return "DEFAULT"
    if cleaned == "DEFAULT":
        return "DEFAULT"
    if any(ch.isspace() for ch in cleaned):
        raise ValueError(f"Invalid symbol format: {symbol!r}.")

    if "/" in cleaned:
        if not _SAFE_PAIR_RE.fullmatch(cleaned):
            raise ValueError(f"Unsupported CCXT symbol format: {symbol!r}.")
        pair_part = cleaned.split(":", 1)[0]
        base, quote = pair_part.split("/", 1)
        compact = f"{base}{quote}"
    else:
        compact = cleaned.replace("-", "").replace("_", "")

    if not _COMPACT_RE.fullmatch(compact):
        raise ValueError(f"Symbol must normalize to alphanumeric 2-20 chars: {symbol!r}.")
    return compact


def _validate_profile_params(
    chandelier_atr_mult: float,
    breakeven_r: float,
    trailing_entry_offset_pct: float,
) -> Tuple[float, float, float]:
    mult = float(chandelier_atr_mult)
    be_r = float(breakeven_r)
    offset = float(trailing_entry_offset_pct)
    if mult <= 0.0:
        raise ValueError("chandelier_atr_mult must be strictly positive.")
    if be_r < 0.0:
        raise ValueError("breakeven_r must be non-negative.")
    if offset < 0.0:
        raise ValueError("trailing_entry_offset_pct must be non-negative.")
    return mult, be_r, offset


def resolve_symbol_v3_profile(
    symbol: Optional[str] = None,
    db_path: Optional[str] = None,
) -> SymbolV3Profile:
    """Resolve the active v3 parameter profile for `symbol`, preferring SQLite overrides."""
    norm_symbol = normalize_v3_symbol(symbol)

    row = db.get_v3_profile(norm_symbol, db_path=db_path)
    if row is not None:
        return SymbolV3Profile(
            symbol=norm_symbol,
            chandelier_atr_mult=float(row["chandelier_atr_mult"]),
            breakeven_r=float(row["breakeven_r"]),
            trailing_entry_offset_pct=float(row["trailing_entry_offset_pct"]),
            source=str(row.get("source") or "sqlite"),
        )

    if norm_symbol in DEFAULT_V3_PROFILES:
        return DEFAULT_V3_PROFILES[norm_symbol]

    default_override = db.get_v3_profile("DEFAULT", db_path=db_path)
    if default_override is not None:
        return SymbolV3Profile(
            symbol=norm_symbol,
            chandelier_atr_mult=float(default_override["chandelier_atr_mult"]),
            breakeven_r=float(default_override["breakeven_r"]),
            trailing_entry_offset_pct=float(default_override["trailing_entry_offset_pct"]),
            source=str(default_override.get("source") or "sqlite"),
        )

    fallback = DEFAULT_V3_PROFILES["DEFAULT"]
    return SymbolV3Profile(
        symbol=norm_symbol,
        chandelier_atr_mult=fallback.chandelier_atr_mult,
        breakeven_r=fallback.breakeven_r,
        trailing_entry_offset_pct=fallback.trailing_entry_offset_pct,
        source=fallback.source,
    )


def list_v3_profiles(db_path: Optional[str] = None) -> List[SymbolV3Profile]:
    """List default and SQLite-persisted v3 profiles merged into canonical order."""
    merged: Dict[str, SymbolV3Profile] = dict(DEFAULT_V3_PROFILES)
    for row in db.list_v3_profiles_db(db_path=db_path):
        sym = normalize_v3_symbol(row["symbol"])
        merged[sym] = SymbolV3Profile(
            symbol=sym,
            chandelier_atr_mult=float(row["chandelier_atr_mult"]),
            breakeven_r=float(row["breakeven_r"]),
            trailing_entry_offset_pct=float(row["trailing_entry_offset_pct"]),
            source=str(row.get("source") or "sqlite"),
        )

    ordered: List[SymbolV3Profile] = []
    for key in _CANONICAL_ORDER:
        if key in merged:
            ordered.append(merged[key])
    extras = sorted(k for k in merged if k not in _CANONICAL_ORDER and k != "DEFAULT")
    for key in extras:
        ordered.append(merged[key])
    if "DEFAULT" in merged:
        ordered.append(merged["DEFAULT"])
    return ordered


def upsert_v3_profile(
    symbol: str,
    chandelier_atr_mult: float,
    breakeven_r: float,
    trailing_entry_offset_pct: float,
    db_path: Optional[str] = None,
    source: str = "sqlite",
) -> SymbolV3Profile:
    """Persist or update a custom symbol v3 profile override in SQLite."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("symbol must not be empty.")
    norm_symbol = normalize_v3_symbol(symbol)
    mult, be_r, offset = _validate_profile_params(
        chandelier_atr_mult=chandelier_atr_mult,
        breakeven_r=breakeven_r,
        trailing_entry_offset_pct=trailing_entry_offset_pct,
    )
    row = db.upsert_v3_profile(
        symbol=norm_symbol,
        chandelier_atr_mult=mult,
        breakeven_r=be_r,
        trailing_entry_offset_pct=offset,
        source=source,
        db_path=db_path,
    )
    return SymbolV3Profile(
        symbol=row["symbol"],
        chandelier_atr_mult=float(row["chandelier_atr_mult"]),
        breakeven_r=float(row["breakeven_r"]),
        trailing_entry_offset_pct=float(row["trailing_entry_offset_pct"]),
        source=str(row.get("source") or source),
    )


def reset_v3_profile(
    symbol: str,
    db_path: Optional[str] = None,
) -> SymbolV3Profile:
    """Remove any SQLite override for `symbol` and return the effective default profile."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("symbol must not be empty.")
    norm_symbol = normalize_v3_symbol(symbol)
    db.delete_v3_profile(norm_symbol, db_path=db_path)
    return resolve_symbol_v3_profile(norm_symbol, db_path=db_path)


__all__ = [
    "DEFAULT_V3_PROFILES",
    "SymbolV3Profile",
    "list_v3_profiles",
    "normalize_v3_symbol",
    "reset_v3_profile",
    "resolve_symbol_v3_profile",
    "upsert_v3_profile",
]
