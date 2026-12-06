"""Macro 4H regime classification (ADX + EMA50/EMA200) and strictly causal LTF alignment."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from .zigzag_fib import compute_ema, normalize_candles


def compute_adx(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> Dict[str, List[float]]:
    """
    Compute causal Wilder-smoothed ADX, +DI, and -DI series.

    Returns:
        {"adx": List[float], "plus_di": List[float], "minus_di": List[float]}
    """
    if period <= 0:
        raise ValueError("period must be positive")
    n = len(closes)
    if len(highs) != n or len(lows) != n:
        raise ValueError("Mismatched OHLC lengths")
    if n == 0:
        return {"adx": [], "plus_di": [], "minus_di": []}

    tr = [0.0] * n
    plus_dm = [0.0] * n
    minus_dm = [0.0] * n

    tr[0] = max(0.0, float(highs[0]) - float(lows[0]))
    for i in range(1, n):
        hi = float(highs[i])
        lo = float(lows[i])
        prev_hi = float(highs[i - 1])
        prev_lo = float(lows[i - 1])
        prev_close = float(closes[i - 1])

        up_move = hi - prev_hi
        down_move = prev_lo - lo
        plus_dm[i] = up_move if (up_move > down_move and up_move > 0.0) else 0.0
        minus_dm[i] = down_move if (down_move > up_move and down_move > 0.0) else 0.0
        tr[i] = max(hi - lo, abs(hi - prev_close), abs(lo - prev_close))

    plus_di = [0.0] * n
    minus_di = [0.0] * n
    dx = [0.0] * n
    adx = [0.0] * n

    tr_s = 0.0
    pdm_s = 0.0
    mdm_s = 0.0
    dx_sum = 0.0
    inv_period = 1.0 / period
    period_minus_one = period - 1
    adx_seed_idx = 2 * period - 1

    for i in range(n):
        if i < period:
            tr_s += tr[i]
            pdm_s += plus_dm[i]
            mdm_s += minus_dm[i]
        else:
            tr_s = tr_s - tr_s * inv_period + tr[i]
            pdm_s = pdm_s - pdm_s * inv_period + plus_dm[i]
            mdm_s = mdm_s - mdm_s * inv_period + minus_dm[i]

        if tr_s > 1e-12:
            pdi = 100.0 * pdm_s / tr_s
            mdi = 100.0 * mdm_s / tr_s
        else:
            pdi = 0.0
            mdi = 0.0

        plus_di[i] = pdi
        minus_di[i] = mdi

        di_sum = pdi + mdi
        dx_val = (100.0 * abs(pdi - mdi) / di_sum) if di_sum > 1e-12 else 0.0
        dx[i] = dx_val

        if i < period:
            adx[i] = 0.0
        elif i <= adx_seed_idx:
            dx_sum += dx_val
            adx[i] = dx_sum * inv_period
        else:
            adx[i] = (adx[i - 1] * period_minus_one + dx_val) * inv_period

    return {
        "adx": adx,
        "plus_di": plus_di,
        "minus_di": minus_di,
    }


def _warmup_regime_info() -> Dict[str, Any]:
    """Return default warmup macro regime payload before sufficient 4H bars exist."""
    return {
        "regime": "CHOP_NEUTRAL",
        "adx": 0.0,
        "ema50": 0.0,
        "ema200": 0.0,
        "plus_di": 0.0,
        "minus_di": 0.0,
        "warmup": True,
    }


def _classify_macro_state(
    n_bars: int,
    last_close: float,
    adx_val: float,
    ema50_val: float,
    ema200_val: float,
    plus_di_val: float,
    minus_di_val: float,
    adx_period: int,
    adx_min: float,
) -> Dict[str, Any]:
    """Classify macro regime state for a single completed 4H bar."""
    warmup_bars = max(50, adx_period * 2)
    is_warmup = n_bars < warmup_bars

    if is_warmup or adx_val < adx_min:
        regime = "CHOP_NEUTRAL"
    elif ema50_val > ema200_val and plus_di_val > minus_di_val and last_close > ema200_val:
        regime = "BULLISH_TREND"
    elif ema50_val < ema200_val and minus_di_val > plus_di_val and last_close < ema200_val:
        regime = "BEARISH_TREND"
    else:
        regime = "CHOP_NEUTRAL"

    return {
        "regime": regime,
        "adx": round(float(adx_val), 4),
        "ema50": round(float(ema50_val), 6),
        "ema200": round(float(ema200_val), 6),
        "plus_di": round(float(plus_di_val), 4),
        "minus_di": round(float(minus_di_val), 4),
        "warmup": is_warmup,
    }


def compute_macro_4h_regime(
    closes_4h: Sequence[float],
    highs_4h: Sequence[float],
    lows_4h: Sequence[float],
    adx_period: int = 14,
    adx_min: float = 18.0,
) -> Dict[str, Any]:
    """
    Compute macro 4H trend regime from Wilder ADX(14) and EMA50/EMA200 alignment.

    Returns:
        {
            "regime": "BULLISH_TREND" | "BEARISH_TREND" | "CHOP_NEUTRAL",
            "adx": float,
            "ema50": float,
            "ema200": float,
            "plus_di": float,
            "minus_di": float,
            "warmup": bool,
        }
    """
    if adx_period <= 0:
        raise ValueError("adx_period must be positive")
    n = len(closes_4h)
    if n == 0 or len(highs_4h) != n or len(lows_4h) != n:
        return _warmup_regime_info()

    ema50_val = compute_ema(closes_4h, 50)[-1]
    ema200_val = compute_ema(closes_4h, 200)[-1]
    adx_dict = compute_adx(highs_4h, lows_4h, closes_4h, period=adx_period)

    return _classify_macro_state(
        n_bars=n,
        last_close=float(closes_4h[-1]),
        adx_val=adx_dict["adx"][-1],
        ema50_val=ema50_val,
        ema200_val=ema200_val,
        plus_di_val=adx_dict["plus_di"][-1],
        minus_di_val=adx_dict["minus_di"][-1],
        adx_period=adx_period,
        adx_min=adx_min,
    )


def align_macro_regimes_for_ltf(
    ltf_timestamps: Sequence[Any],
    macro_candles: Any,
    ltf_interval_ms: int = 900_000,
    macro_interval_ms: int = 14_400_000,
    adx_period: int = 14,
    adx_min: float = 18.0,
) -> List[Dict[str, Any]]:
    """
    Align macro 4H regime dictionaries to each LTF bar via a strictly causal O(N + M) pass.

    A macro candle opened at `macro_open_ts` is visible at LTF bar `ltf_open_ts` iff:
        macro_open_ts + macro_interval_ms <= ltf_open_ts + ltf_interval_ms
    guaranteeing zero future macro data leakage.
    """
    if adx_period <= 0:
        raise ValueError("adx_period must be positive")
    n_ltf = len(ltf_timestamps)
    if n_ltf == 0:
        return []

    _, macro_highs, macro_lows, macro_closes, _, macro_timestamps = normalize_candles(macro_candles)
    n_macro = len(macro_closes)
    if n_macro == 0:
        return [_warmup_regime_info() for _ in range(n_ltf)]

    ema50_all = compute_ema(macro_closes, 50)
    ema200_all = compute_ema(macro_closes, 200)
    adx_dict = compute_adx(macro_highs, macro_lows, macro_closes, period=adx_period)

    macro_regimes: List[Dict[str, Any]] = [
        _classify_macro_state(
            n_bars=m + 1,
            last_close=float(macro_closes[m]),
            adx_val=adx_dict["adx"][m],
            ema50_val=ema50_all[m],
            ema200_val=ema200_all[m],
            plus_di_val=adx_dict["plus_di"][m],
            minus_di_val=adx_dict["minus_di"][m],
            adx_period=adx_period,
            adx_min=adx_min,
        )
        for m in range(n_macro)
    ]

    aligned: List[Dict[str, Any]] = []
    macro_ptr = -1
    for t in range(n_ltf):
        ltf_close_ts = int(ltf_timestamps[t]) + ltf_interval_ms
        while macro_ptr + 1 < n_macro and int(macro_timestamps[macro_ptr + 1]) + macro_interval_ms <= ltf_close_ts:
            macro_ptr += 1
        if macro_ptr >= 0:
            aligned.append(macro_regimes[macro_ptr])
        else:
            aligned.append(_warmup_regime_info())

    return aligned


def passes_regime_gate(direction: str, regime_info: Dict[str, Any], min_adx: float = 18.0) -> bool:
    """
    Validate LTF direction against macro 4H regime.

    Rejects `CHOP_NEUTRAL` (`adx < min_adx`) and counter-macro trades (`LONG` requires
    `BULLISH_TREND`, `SHORT` requires `BEARISH_TREND`), while allowing trades during
    initial macro warmup (`regime_info.get("warmup") is True`).
    """
    norm_dir = direction.strip().upper()
    if norm_dir not in ("LONG", "SHORT"):
        return False

    if not regime_info or bool(regime_info.get("warmup", False)):
        return True

    adx_val = float(regime_info.get("adx", 0.0))
    if adx_val < float(min_adx):
        return False

    regime = str(regime_info.get("regime", "CHOP_NEUTRAL")).strip().upper()
    if regime == "CHOP_NEUTRAL":
        return False
    if norm_dir == "LONG":
        return regime == "BULLISH_TREND"
    return regime == "BEARISH_TREND"
