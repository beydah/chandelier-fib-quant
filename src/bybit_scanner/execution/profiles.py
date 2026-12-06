"""CCXT multi-exchange profile registry and symbol normalization utilities."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, List, Optional, Tuple

import ccxt

from bybit_scanner.core import config as core_config
from bybit_scanner.domain.schemas import ExchangeProfileInfo

_CCXT_EXCHANGES_SET = frozenset(ccxt.exchanges)
_COMMON_QUOTES: Tuple[str, ...] = ("USDT", "USDC", "FDUSD", "BUSD", "USD", "BTC", "ETH")
_COMPACT_SYMBOL_RE = re.compile(r"^[A-Z0-9]{2,20}$")
_SAFE_PAIR_RE = re.compile(r"^[A-Z0-9]{2,15}/[A-Z0-9]{2,10}(:[A-Z0-9]{2,10})?$")


@dataclass(frozen=True)
class ExchangeProfile:
    """Normalized execution profile mapping a logical exchange to CCXT IDs."""

    exchange: str
    display_name: str
    swap_ccxt_id: str
    spot_ccxt_id: str
    default_type_swap: str = "swap"
    default_type_spot: str = "spot"
    requires_password: bool = False
    supports_swap: bool = True
    supports_spot: bool = True
    default_quote: str = "USDT"
    featured: bool = False

    def ccxt_id_for(self, market_type: str = "swap") -> str:
        """Return the CCXT exchange identifier for the requested market type."""
        norm_market = _normalize_market_type(market_type)
        if norm_market == "swap":
            if not self.supports_swap:
                raise ValueError(f"Exchange {self.exchange!r} does not support swap execution.")
            return self.swap_ccxt_id
        if not self.supports_spot:
            raise ValueError(f"Exchange {self.exchange!r} does not support spot execution.")
        return self.spot_ccxt_id

    def default_type_for(self, market_type: str = "swap") -> str:
        """Return CCXT `options.defaultType` for the requested market type."""
        norm_market = _normalize_market_type(market_type)
        return self.default_type_swap if norm_market == "swap" else self.default_type_spot

    def to_info(
        self,
        credentials_configured: bool = False,
        sandbox_configured: bool = False,
    ) -> ExchangeProfileInfo:
        """Convert this profile into a serializable ExchangeProfileInfo schema."""
        return ExchangeProfileInfo(
            exchange=self.exchange,
            display_name=self.display_name,
            featured=self.featured,
            swap_ccxt_id=self.swap_ccxt_id if self.supports_swap else None,
            spot_ccxt_id=self.spot_ccxt_id if self.supports_spot else None,
            supports_swap=self.supports_swap,
            supports_spot=self.supports_spot,
            requires_password=self.requires_password,
            credentials_configured=credentials_configured,
            sandbox_configured=sandbox_configured,
            default_quote=self.default_quote,
        )


FEATURED_EXCHANGE_PROFILES: Dict[str, ExchangeProfile] = {
    "bybit": ExchangeProfile(
        exchange="bybit",
        display_name="Bybit",
        swap_ccxt_id="bybit",
        spot_ccxt_id="bybit",
        default_type_swap="swap",
        default_type_spot="spot",
        requires_password=False,
        default_quote="USDT",
        featured=True,
    ),
    "binance": ExchangeProfile(
        exchange="binance",
        display_name="Binance",
        swap_ccxt_id="binanceusdm",
        spot_ccxt_id="binance",
        default_type_swap="future",
        default_type_spot="spot",
        requires_password=False,
        default_quote="USDT",
        featured=True,
    ),
    "okx": ExchangeProfile(
        exchange="okx",
        display_name="OKX",
        swap_ccxt_id="okx",
        spot_ccxt_id="okx",
        default_type_swap="swap",
        default_type_spot="spot",
        requires_password=True,
        default_quote="USDT",
        featured=True,
    ),
    "bitget": ExchangeProfile(
        exchange="bitget",
        display_name="Bitget",
        swap_ccxt_id="bitget",
        spot_ccxt_id="bitget",
        default_type_swap="swap",
        default_type_spot="spot",
        requires_password=True,
        default_quote="USDT",
        featured=True,
    ),
    "gate": ExchangeProfile(
        exchange="gate",
        display_name="Gate.io",
        swap_ccxt_id="gate",
        spot_ccxt_id="gate",
        default_type_swap="swap",
        default_type_spot="spot",
        requires_password=False,
        default_quote="USDT",
        featured=True,
    ),
    "kucoin": ExchangeProfile(
        exchange="kucoin",
        display_name="KuCoin",
        swap_ccxt_id="kucoinfutures",
        spot_ccxt_id="kucoin",
        default_type_swap="swap",
        default_type_spot="spot",
        requires_password=True,
        default_quote="USDT",
        featured=True,
    ),
    "mexc": ExchangeProfile(
        exchange="mexc",
        display_name="MEXC",
        swap_ccxt_id="mexc",
        spot_ccxt_id="mexc",
        default_type_swap="swap",
        default_type_spot="spot",
        requires_password=False,
        default_quote="USDT",
        featured=True,
    ),
    "hyperliquid": ExchangeProfile(
        exchange="hyperliquid",
        display_name="Hyperliquid",
        swap_ccxt_id="hyperliquid",
        spot_ccxt_id="hyperliquid",
        default_type_swap="swap",
        default_type_spot="spot",
        requires_password=False,
        default_quote="USDC",
        featured=True,
    ),
}

EXCHANGE_ALIASES: Dict[str, str] = {
    "gateio": "gate",
    "okex": "okx",
    "binanceusdm": "binance",
    "binance_futures": "binance",
    "kucoinfutures": "kucoin",
    "kucoin_futures": "kucoin",
}


def _normalize_market_type(market_type: str) -> str:
    norm = str(market_type or "swap").strip().lower()
    if norm not in ("swap", "spot"):
        raise ValueError(f"Unsupported market_type: {market_type!r}. Must be 'swap' or 'spot'.")
    return norm


def resolve_exchange_profile(exchange_id: str) -> ExchangeProfile:
    """Resolve any featured or dynamic CCXT exchange into an ExchangeProfile."""
    raw = str(exchange_id or "").strip().lower()
    if not raw:
        raise ValueError("Exchange identifier must not be empty.")

    canonical = EXCHANGE_ALIASES.get(raw, raw)
    if canonical in FEATURED_EXCHANGE_PROFILES:
        return FEATURED_EXCHANGE_PROFILES[canonical]

    if raw in _CCXT_EXCHANGES_SET:
        return ExchangeProfile(
            exchange=raw,
            display_name=raw.upper() if len(raw) <= 4 else raw.capitalize(),
            swap_ccxt_id=raw,
            spot_ccxt_id=raw,
            default_type_swap="swap",
            default_type_spot="spot",
            requires_password=False,
            default_quote="USDT",
            featured=False,
        )

    raise ValueError(
        f"Unsupported exchange: {exchange_id!r}. Must be one of {len(_CCXT_EXCHANGES_SET)} CCXT exchanges."
    )


def normalize_compact_symbol(raw_symbol: str) -> str:
    """Normalize a compact or CCXT pair symbol into strict uppercase alphanumeric form (e.g. BTCUSDT)."""
    if not isinstance(raw_symbol, str):
        raise ValueError("Invalid symbol format.")
    cleaned = raw_symbol.strip().upper()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError("Invalid symbol format.")

    if "/" in cleaned:
        if not _SAFE_PAIR_RE.fullmatch(cleaned):
            raise ValueError(f"Unsupported CCXT symbol format: {raw_symbol!r}.")
        pair_part = cleaned.split(":", 1)[0]
        base, quote = pair_part.split("/", 1)
        compact = f"{base}{quote}"
    else:
        compact = cleaned

    if not _COMPACT_SYMBOL_RE.fullmatch(compact):
        raise ValueError("Symbol must match ^[A-Z0-9]{2,20}$.")
    return compact


def to_ccxt_symbol(raw_symbol: str, market_type: str = "swap", quote: str = "USDT") -> str:
    """Convert a compact symbol (e.g. BTCUSDT) or unified pair into CCXT swap/spot format."""
    norm_market = _normalize_market_type(market_type)
    norm_quote = str(quote or "USDT").strip().upper()
    if not norm_quote.isalnum():
        raise ValueError(f"Invalid quote currency: {quote!r}.")

    if not isinstance(raw_symbol, str):
        raise ValueError("Invalid symbol format.")
    cleaned = raw_symbol.strip().upper()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError("Invalid symbol format.")

    if "/" in cleaned:
        if not _SAFE_PAIR_RE.fullmatch(cleaned):
            raise ValueError(f"Unsupported CCXT symbol format: {raw_symbol!r}.")
        pair_part, _, settle_part = cleaned.partition(":")
        base, parsed_quote = pair_part.split("/", 1)
        if norm_market == "spot":
            return f"{base}/{parsed_quote}"
        settle = settle_part or parsed_quote
        return f"{base}/{parsed_quote}:{settle}"

    if not _COMPACT_SYMBOL_RE.fullmatch(cleaned):
        raise ValueError("Symbol must match ^[A-Z0-9]{2,20}$.")

    candidate_quotes: Tuple[str, ...] = (norm_quote,) + tuple(
        q for q in _COMMON_QUOTES if q != norm_quote
    )
    base_ccy: Optional[str] = None
    quote_ccy = norm_quote
    for suffix in candidate_quotes:
        if cleaned.endswith(suffix) and len(cleaned) > len(suffix):
            base_ccy = cleaned[: -len(suffix)]
            quote_ccy = suffix
            break

    if base_ccy is None:
        base_ccy = cleaned

    if norm_market == "spot":
        return f"{base_ccy}/{quote_ccy}"
    return f"{base_ccy}/{quote_ccy}:{quote_ccy}"


def _has_credentials(profile: ExchangeProfile) -> Tuple[bool, bool]:
    """Return `(credentials_configured, sandbox_configured)` for a profile."""
    creds = core_config.get_exchange_credentials(profile.swap_ccxt_id)
    if not any(creds.get(k) for k in ("api_key", "api_secret", "wallet_address", "private_key")):
        creds = core_config.get_exchange_credentials(profile.exchange)

    if profile.exchange == "hyperliquid":
        has_creds = bool(
            (creds.get("wallet_address") and creds.get("private_key"))
            or (creds.get("api_key") and creds.get("api_secret"))
        )
    else:
        has_creds = bool(creds.get("api_key") and creds.get("api_secret"))

    sandbox_raw = (creds.get("sandbox") or "").strip().lower()
    sandbox_on = sandbox_raw in ("1", "true", "yes", "on")
    return has_creds, sandbox_on


def list_featured_profiles() -> List[ExchangeProfileInfo]:
    """Return metadata for the 8 featured CCXT exchange execution profiles."""
    items: List[ExchangeProfileInfo] = []
    for profile in FEATURED_EXCHANGE_PROFILES.values():
        has_creds, sandbox_on = _has_credentials(profile)
        items.append(profile.to_info(credentials_configured=has_creds, sandbox_configured=sandbox_on))
    return items


def list_supported_ccxt_exchanges() -> List[str]:
    """Return all exchange identifiers supported by the installed CCXT registry."""
    return list(ccxt.exchanges)
