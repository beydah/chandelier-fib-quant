"""Multi-timeframe (MTF) HTF bias calculation and strictly causal LTF alignment."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from .zigzag_fib import compute_ema, detect_alternating_zigzag, normalize_candles


def _classify_htf_state(
    n_bars: int,
    last_close: float,
    ema20: float,
    ema50: float,
    last_high_label: Optional[str],
    last_low_label: Optional[str],
    last_pivot_label: Optional[str],
    pivot_count: int,
) -> Tuple[str, str]:
    """Classify HTF bias ('BULLISH'|'BEARISH'|'NEUTRAL') and structure string."""
    ema_bull = ema20 > ema50 and last_close > ema50
    ema_bear = ema20 < ema50 and last_close < ema50

    if pivot_count < 2:
        if n_bars < 20:
            return "NEUTRAL", "INSUFFICIENT_DATA"
        if ema_bull:
            return "BULLISH", "EMA_BULLISH"
        if ema_bear:
            return "BEARISH", "EMA_BEARISH"
        return "NEUTRAL", "RANGE"

    structure = f"{last_high_label or '?'}+{last_low_label or '?'}"

    if last_high_label == "HH" and last_low_label == "HL":
        return ("BULLISH" if ema_bull else "NEUTRAL"), structure
    if last_high_label == "LH" and last_low_label == "LL":
        return ("BEARISH" if ema_bear else "NEUTRAL"), structure
    if last_high_label == "HH" and last_low_label == "LL":
        if last_pivot_label == "HH" and ema_bull:
            return "BULLISH", structure
        if last_pivot_label == "LL" and ema_bear:
            return "BEARISH", structure
        return "NEUTRAL", structure

    return "NEUTRAL", structure


def compute_htf_bias(
    htf_closes: Sequence[float],
    htf_highs: Sequence[float],
    htf_lows: Sequence[float],
    zigzag_period: int = 8,
) -> Dict[str, Any]:
    """
    Compute HTF directional bias from EMA20/EMA50 alignment and alternating ZigZag structure.

    Returns:
        {"bias": "BULLISH" | "BEARISH" | "NEUTRAL", "ema20": float, "ema50": float, "structure": str}
    """
    n = len(htf_closes)
    if n == 0 or len(htf_highs) != n or len(htf_lows) != n:
        return {
            "bias": "NEUTRAL",
            "ema20": 0.0,
            "ema50": 0.0,
            "structure": "INSUFFICIENT_DATA",
        }

    ema20_val = compute_ema(htf_closes, 20)[-1]
    ema50_val = compute_ema(htf_closes, 50)[-1]
    pivots = detect_alternating_zigzag(htf_closes, htf_highs, htf_lows, period=zigzag_period)

    last_high_label: Optional[str] = None
    last_low_label: Optional[str] = None
    for pt in pivots:
        if pt["type"] == "high":
            last_high_label = str(pt["label"])
        else:
            last_low_label = str(pt["label"])
    last_pivot_label = str(pivots[-1]["label"]) if pivots else None

    bias, structure = _classify_htf_state(
        n_bars=n,
        last_close=float(htf_closes[-1]),
        ema20=ema20_val,
        ema50=ema50_val,
        last_high_label=last_high_label,
        last_low_label=last_low_label,
        last_pivot_label=last_pivot_label,
        pivot_count=len(pivots),
    )

    return {
        "bias": bias,
        "ema20": round(ema20_val, 6),
        "ema50": round(ema50_val, 6),
        "structure": structure,
    }


def align_htf_biases_for_ltf(
    ltf_timestamps: Sequence[Any],
    htf_candles: Any,
    ltf_interval_ms: int = 900_000,
    htf_interval_ms: int = 3_600_000,
    zigzag_period: int = 8,
) -> List[str]:
    """
    Align HTF bias labels to each LTF bar via a strictly causal O(N + M) two-pointer pass.

    An HTF bar opened at `htf_open_ts` is visible at LTF bar `ltf_open_ts` iff:
        htf_open_ts + htf_interval_ms <= ltf_open_ts + ltf_interval_ms
    ensuring zero future HTF data leakage into LTF bar t.
    """
    n_ltf = len(ltf_timestamps)
    if n_ltf == 0:
        return []

    _, htf_highs, htf_lows, htf_closes, _, htf_timestamps = normalize_candles(htf_candles)
    n_htf = len(htf_closes)
    if n_htf == 0:
        return ["NEUTRAL"] * n_ltf

    ema20_all = compute_ema(htf_closes, 20)
    ema50_all = compute_ema(htf_closes, 50)

    htf_biases: List[str] = ["NEUTRAL"] * n_htf
    raw_pivots: List[Tuple[int, float, str, str]] = []
    prev_high_before_last: Optional[float] = None
    last_high: Optional[float] = None
    last_high_label: Optional[str] = None
    prev_low_before_last: Optional[float] = None
    last_low: Optional[float] = None
    last_low_label: Optional[str] = None

    for h in range(n_htf):
        if zigzag_period > 0 and h >= zigzag_period * 2:
            cand = h - zigzag_period
            hi_c = htf_highs[cand]
            is_high = True
            for j in range(cand - zigzag_period, cand + zigzag_period + 1):
                if j != cand and htf_highs[j] >= hi_c:
                    is_high = False
                    break

            lo_c = htf_lows[cand]
            is_low = True
            for j in range(cand - zigzag_period, cand + zigzag_period + 1):
                if j != cand and htf_lows[j] <= lo_c:
                    is_low = False
                    break

            if is_high and is_low:
                if raw_pivots and raw_pivots[-1][2] == "high":
                    is_high = False
                else:
                    is_low = False

            if is_high:
                price = float(hi_c)
                if not raw_pivots or raw_pivots[-1][2] == "low":
                    label = "HH" if (last_high is None or price > last_high) else "LH"
                    prev_high_before_last = last_high
                    last_high = price
                    last_high_label = label
                    raw_pivots.append((cand, price, "high", label))
                elif price > raw_pivots[-1][1]:
                    label = "HH" if (prev_high_before_last is None or price > prev_high_before_last) else "LH"
                    last_high = price
                    last_high_label = label
                    raw_pivots[-1] = (cand, price, "high", label)
            elif is_low:
                price = float(lo_c)
                if not raw_pivots or raw_pivots[-1][2] == "high":
                    label = "LL" if (last_low is None or price < last_low) else "HL"
                    prev_low_before_last = last_low
                    last_low = price
                    last_low_label = label
                    raw_pivots.append((cand, price, "low", label))
                elif price < raw_pivots[-1][1]:
                    label = "LL" if (prev_low_before_last is None or price < prev_low_before_last) else "HL"
                    last_low = price
                    last_low_label = label
                    raw_pivots[-1] = (cand, price, "low", label)

        last_pivot_label = raw_pivots[-1][3] if raw_pivots else None
        bias, _ = _classify_htf_state(
            n_bars=h + 1,
            last_close=float(htf_closes[h]),
            ema20=ema20_all[h],
            ema50=ema50_all[h],
            last_high_label=last_high_label,
            last_low_label=last_low_label,
            last_pivot_label=last_pivot_label,
            pivot_count=len(raw_pivots),
        )
        htf_biases[h] = bias

    aligned: List[str] = ["NEUTRAL"] * n_ltf
    htf_ptr = -1
    for t in range(n_ltf):
        ltf_close_ts = int(ltf_timestamps[t]) + ltf_interval_ms
        while htf_ptr + 1 < n_htf and int(htf_timestamps[htf_ptr + 1]) + htf_interval_ms <= ltf_close_ts:
            htf_ptr += 1
        if htf_ptr >= 0:
            aligned[t] = htf_biases[htf_ptr]

    return aligned


def passes_mtf_filter(direction: str, htf_bias: str, allow_neutral: bool = False) -> bool:
    """Return True iff LTF trade direction aligns with HTF bias."""
    norm_dir = direction.strip().upper()
    norm_bias = htf_bias.strip().upper()
    if norm_bias == "NEUTRAL":
        return bool(allow_neutral)
    if norm_dir == "LONG":
        return norm_bias == "BULLISH"
    if norm_dir == "SHORT":
        return norm_bias == "BEARISH"
    return False
