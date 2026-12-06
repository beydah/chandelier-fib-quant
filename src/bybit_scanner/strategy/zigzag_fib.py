"""Pure-Python ZigZag pivot detection, EMA/ATR indicators, Fibonacci geometry, and v1/v2/v3 signal evaluators."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

_FIB_CHAIN_V1: Tuple[Tuple[str, Optional[str]], ...] = (
    ("0.382", "0.01"),
    ("0.5", "0.236"),
    ("0.618", "0.382"),
    ("0.786", "0.618"),
    ("1.0", None),
)


def normalize_candles(
    candles: Any,
) -> Tuple[List[float], List[float], List[float], List[float], List[float], List[Any]]:
    """Normalize dict-list, column-dict, or DataFrame candles into parallel OHLCV lists."""
    if candles is None:
        return [], [], [], [], [], []

    if isinstance(candles, dict):
        closes = [float(x) for x in candles.get("closes", candles.get("close", []))]
        highs = [float(x) for x in candles.get("highs", candles.get("high", []))]
        lows = [float(x) for x in candles.get("lows", candles.get("low", []))]
        opens = [float(x) for x in candles.get("opens", candles.get("open", closes))]
        raw_vols = candles.get("volumes", candles.get("volume"))
        volumes = [float(x) for x in raw_vols] if raw_vols is not None else [0.0] * len(closes)
        timestamps = list(candles.get("timestamps", candles.get("timestamp", range(len(closes)))))
        return opens, highs, lows, closes, volumes, timestamps

    if hasattr(candles, "to_dict") and callable(candles.to_dict):
        records = candles.to_dict(orient="records")
    elif isinstance(candles, Sequence):
        records = list(candles)
    else:
        raise TypeError("Unsupported candles format.")

    opens: List[float] = []
    highs: List[float] = []
    lows: List[float] = []
    closes: List[float] = []
    volumes: List[float] = []
    timestamps: List[Any] = []
    for idx, bar in enumerate(records):
        close_val = float(bar["close"])
        opens.append(float(bar.get("open", close_val)))
        highs.append(float(bar["high"]))
        lows.append(float(bar["low"]))
        closes.append(close_val)
        volumes.append(float(bar.get("volume", 0.0)))
        timestamps.append(bar.get("timestamp", idx))

    return opens, highs, lows, closes, volumes, timestamps


def compute_ema(values: Sequence[float], period: int) -> List[float]:
    """Compute causal Exponential Moving Average seeded with running mean up to period."""
    if period <= 0:
        raise ValueError("period must be positive")
    n = len(values)
    if n == 0:
        return []

    ema = [0.0] * n
    alpha = 2.0 / (period + 1.0)
    one_minus_alpha = 1.0 - alpha

    running_sum = 0.0
    warmup = min(n, period)
    for i in range(warmup):
        val = float(values[i])
        running_sum += val
        ema[i] = running_sum / (i + 1)

    prev = ema[warmup - 1]
    for i in range(warmup, n):
        prev = float(values[i]) * alpha + prev * one_minus_alpha
        ema[i] = prev

    return ema


def compute_atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> List[float]:
    """Compute causal Wilder's Average True Range (ATR)."""
    if period <= 0:
        raise ValueError("period must be positive")
    n = len(closes)
    if len(highs) != n or len(lows) != n:
        raise ValueError("Mismatched OHLC lengths")
    if n == 0:
        return []

    tr_values = [0.0] * n
    tr_values[0] = max(0.0, float(highs[0]) - float(lows[0]))
    for i in range(1, n):
        hi = float(highs[i])
        lo = float(lows[i])
        prev_c = float(closes[i - 1])
        tr_values[i] = max(hi - lo, abs(hi - prev_c), abs(lo - prev_c))

    atr = [0.0] * n
    running_sum = 0.0
    warmup = min(n, period)
    for i in range(warmup):
        running_sum += tr_values[i]
        atr[i] = running_sum / (i + 1)

    prev_atr = atr[warmup - 1]
    inv_period = 1.0 / period
    period_minus_one = period - 1
    for i in range(warmup, n):
        prev_atr = (prev_atr * period_minus_one + tr_values[i]) * inv_period
        atr[i] = prev_atr

    return atr


def calculate_fib_levels_long(b_high: float, x_low: float) -> Dict[str, float]:
    """Calculate Fibonacci retracement and 1.272 stop-loss levels for long setups (B=0.0 top, X=1.0 bottom)."""
    diff = float(b_high) - float(x_low)
    if diff <= 0:
        return {}
    b_val = float(b_high)
    x_val = float(x_low)
    return {
        "0.0": b_val,
        "0.236": b_val - diff * 0.236,
        "0.382": b_val - diff * 0.382,
        "0.5": b_val - diff * 0.5,
        "0.618": b_val - diff * 0.618,
        "0.786": b_val - diff * 0.786,
        "1.0": x_val,
        "1.272": x_val - diff * 0.272,
    }


def calculate_fib_levels_short(b_low: float, x_high: float) -> Dict[str, float]:
    """Calculate Fibonacci retracement and 1.272 stop-loss levels for short setups (B=0.0 bottom, X=1.0 top)."""
    diff = float(x_high) - float(b_low)
    if diff <= 0:
        return {}
    b_val = float(b_low)
    x_val = float(x_high)
    return {
        "0.0": b_val,
        "0.236": b_val + diff * 0.236,
        "0.382": b_val + diff * 0.382,
        "0.5": b_val + diff * 0.5,
        "0.618": b_val + diff * 0.618,
        "0.786": b_val + diff * 0.786,
        "1.0": x_val,
        "1.272": x_val + diff * 0.272,
    }


def detect_zigzag_v1(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    period: int = 10,
) -> List[Dict[str, Any]]:
    """
    Preserve v1 non-repainting ZigZag pivot detection for direct v1-vs-v2 comparison.

    Matches v1 behavior: does not enforce strict High<->Low alternation and mixes
    historical label buckets when assigning HH/LH and LL/HL.
    """
    n = len(closes)
    if period <= 0 or n < period * 2 + 1:
        return []
    if len(highs) != n or len(lows) != n:
        return []

    pivots: List[Dict[str, Any]] = []
    for i in range(period, n - period):
        hi_i = highs[i]
        is_high = True
        for j in range(i - period, i + period + 1):
            if j != i and highs[j] >= hi_i:
                is_high = False
                break

        lo_i = lows[i]
        is_low = True
        for j in range(i - period, i + period + 1):
            if j != i and lows[j] <= lo_i:
                is_low = False
                break

        if is_high:
            prev_highs = [pt["price"] for pt in pivots if pt["label"] in ("HH", "HL")]
            label = "HH" if (not prev_highs or hi_i > max(prev_highs)) else "LH"
            pivots.append({"index": i, "price": float(hi_i), "type": "high", "label": label})
        elif is_low:
            prev_lows = [pt["price"] for pt in pivots if pt["label"] in ("LL", "LH")]
            label = "LL" if (not prev_lows or lo_i < min(prev_lows)) else "HL"
            pivots.append({"index": i, "price": float(lo_i), "type": "low", "label": label})

    return pivots


def detect_alternating_zigzag(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    period: int = 10,
) -> List[Dict[str, Any]]:
    """
    Detect strictly alternating confirmed ZigZag pivots with causal confirmation lag.

    Guarantees:
    - Pivot i is confirmed only when i <= len(closes) - 1 - period.
    - Strict High <-> Low alternation: consecutive Highs keep the higher High,
      consecutive Lows keep the lower Low.
    - Highs are labeled strictly against the prior High (HH/LH) and Lows strictly
      against the prior Low (LL/HL).
    """
    n = len(closes)
    if period <= 0 or n < period * 2 + 1:
        return []
    if len(highs) != n or len(lows) != n:
        return []

    raw_pivots: List[Dict[str, Any]] = []
    limit = n - period
    for i in range(period, limit):
        hi_i = highs[i]
        is_high = True
        for j in range(i - period, i + period + 1):
            if j != i and highs[j] >= hi_i:
                is_high = False
                break

        lo_i = lows[i]
        is_low = True
        for j in range(i - period, i + period + 1):
            if j != i and lows[j] <= lo_i:
                is_low = False
                break

        if not is_high and not is_low:
            continue

        if is_high and is_low:
            if raw_pivots and raw_pivots[-1]["type"] == "high":
                is_high = False
            else:
                is_low = False

        if is_high:
            price = float(hi_i)
            if not raw_pivots or raw_pivots[-1]["type"] == "low":
                raw_pivots.append({"index": i, "price": price, "type": "high"})
            elif price > raw_pivots[-1]["price"]:
                raw_pivots[-1] = {"index": i, "price": price, "type": "high"}
        elif is_low:
            price = float(lo_i)
            if not raw_pivots or raw_pivots[-1]["type"] == "high":
                raw_pivots.append({"index": i, "price": price, "type": "low"})
            elif price < raw_pivots[-1]["price"]:
                raw_pivots[-1] = {"index": i, "price": price, "type": "low"}

    last_high: Optional[float] = None
    last_low: Optional[float] = None
    for pivot in raw_pivots:
        price = pivot["price"]
        if pivot["type"] == "high":
            if last_high is None:
                pivot["label"] = "HH"
            else:
                pivot["label"] = "HH" if price > last_high else "LH"
            last_high = price
        else:
            if last_low is None:
                pivot["label"] = "LL"
            else:
                pivot["label"] = "LL" if price < last_low else "HL"
            last_low = price

    return raw_pivots


def _validate_fib_chain_v1(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    fib: Dict[str, float],
    left_idx: int,
    right_idx: int,
    level_001: float,
) -> Optional[str]:
    """Validate ordered v1 Fibonacci touch sequence between A and B."""
    fib_lookup = dict(fib)
    fib_lookup["0.01"] = level_001
    right = right_idx
    for must_touch, must_not_touch in _FIB_CHAIN_V1:
        found = False
        touch_idx: Optional[int] = None
        for j in range(right, left_idx - 1, -1):
            c_low = min(highs[j], lows[j], closes[j])
            c_high = max(highs[j], lows[j], closes[j])
            touched = c_low <= fib_lookup[must_touch] <= c_high
            not_touched = False
            if must_not_touch is not None:
                not_touched = c_low <= fib_lookup[must_not_touch] <= c_high
            if touched and not not_touched:
                found = True
                touch_idx = j
                break
        if not found or touch_idx is None:
            return must_touch
        right = touch_idx - 1
    return None


def _evaluate_signal_v1_pattern(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int,
    direction: str,
    pattern_labels: Tuple[str, str, str],
    fib_fn: Callable[[float, float], Dict[str, float]],
    pivots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate v1 ZigZag triples from newest to oldest with 1.272 stop-loss."""
    pattern_str = "-".join(pattern_labels)
    if not closes or not highs or not lows:
        return {"signal": "none", "version": "v1", "pattern": pattern_str, "reason": "Empty price series"}
    if len(closes) != len(highs) or len(closes) != len(lows):
        return {"signal": "none", "version": "v1", "pattern": pattern_str, "reason": "Mismatched OHLC lengths"}

    if pivots is None:
        pivots = detect_zigzag_v1(closes, highs, lows, period=zigzag_period)
    if len(pivots) < 3:
        return {"signal": "none", "version": "v1", "pattern": pattern_str, "reason": "Not enough ZigZag points"}

    entry = float(closes[-1])
    last_failure: Optional[str] = None

    for i in range(len(pivots) - 3, -1, -1):
        pa, px, pb = pivots[i], pivots[i + 1], pivots[i + 2]
        if (pa["label"], px["label"], pb["label"]) != pattern_labels:
            continue

        a_idx, a_price = int(pa["index"]), float(pa["price"])
        x_idx, x_price = int(px["index"]), float(px["price"])
        b_idx, b_price = int(pb["index"]), float(pb["price"])

        if x_price <= 0 or abs(b_price - x_price) / x_price < 0.02:
            last_failure = "Swing amplitude below 2% threshold"
            continue

        fib = fib_fn(b_price, x_price)
        if not fib or fib.get("1.0") != x_price or fib.get("0.0") != b_price:
            last_failure = "Invalid Fibonacci geometry"
            continue

        if direction == "long":
            level_001 = b_price - (b_price - x_price) * 0.01
        else:
            level_001 = b_price + (x_price - b_price) * 0.01

        failed_level = _validate_fib_chain_v1(closes, highs, lows, fib, a_idx, b_idx, level_001)
        if failed_level is not None:
            last_failure = f"Chain validation failed at {failed_level}"
            continue

        stop_loss = float(fib["1.272"])
        if direction == "long":
            if entry <= stop_loss:
                last_failure = "Entry price at or below stop loss"
                continue
            diff = b_price - x_price
            if fib["0.0"] > entry and (fib["0.0"] - entry) >= (entry - stop_loss):
                take_profit = float(fib["0.0"])
            else:
                take_profit = float(max(b_price + diff * 0.272, entry + 1.5 * (entry - stop_loss)))
            if not (take_profit > entry > stop_loss):
                last_failure = "Invalid long TP/entry/SL ordering"
                continue
            risk = entry - stop_loss
            reward = take_profit - entry
        else:
            if entry >= stop_loss:
                last_failure = "Entry price at or above stop loss"
                continue
            diff = x_price - b_price
            if fib["0.0"] < entry and (entry - fib["0.0"]) >= (stop_loss - entry):
                take_profit = float(fib["0.0"])
            else:
                take_profit = float(max(1e-8, min(b_price - diff * 0.272, entry - 1.5 * (stop_loss - entry))))
            if not (stop_loss > entry > take_profit):
                last_failure = "Invalid short SL/entry/TP ordering"
                continue
            risk = stop_loss - entry
            reward = entry - take_profit

        risk_reward = round(reward / risk, 4) if risk > 0 else 0.0
        return {
            "signal": direction,
            "version": "v1",
            "pattern": pattern_str,
            "reason": f"{direction.capitalize()} v1 signal generated with AxB ZigZag and Fibonacci chain",
            "entry": entry,
            "a": {"index": a_idx, "price": a_price, "label": pa["label"]},
            "x": {"index": x_idx, "price": x_price, "label": px["label"]},
            "b": {"index": b_idx, "price": b_price, "label": pb["label"]},
            "fib_levels": fib,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "risk_reward": risk_reward,
        }

    return {
        "signal": "none",
        "version": "v1",
        "pattern": pattern_str,
        "reason": last_failure or f"No {pattern_str} pattern found",
    }


def evaluate_long_signal_v1(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int = 10,
    pivots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate v1 HH-LH-HH Long signal with 1.272 stop-loss."""
    return _evaluate_signal_v1_pattern(
        closes=closes,
        highs=highs,
        lows=lows,
        zigzag_period=zigzag_period,
        direction="long",
        pattern_labels=("HH", "LH", "HH"),
        fib_fn=calculate_fib_levels_long,
        pivots=pivots,
    )


def evaluate_short_signal_v1(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int = 10,
    pivots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate v1 LL-LH-LL Short signal with 1.272 stop-loss."""
    return _evaluate_signal_v1_pattern(
        closes=closes,
        highs=highs,
        lows=lows,
        zigzag_period=zigzag_period,
        direction="short",
        pattern_labels=("LL", "LH", "LL"),
        fib_fn=calculate_fib_levels_short,
        pivots=pivots,
    )


def evaluate_long_signal_v2(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int = 10,
    max_setup_age_bars: int = 40,
    min_swing_pct: float = 0.015,
    atr_sl_pad: float = 0.5,
    tp_fib_extension: float = 1.0,
    min_risk_reward: float = 1.5,
    ema50_value: Optional[float] = None,
    atr14_value: Optional[float] = None,
    pivots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Evaluate v2 Long signal on alternating ZigZag pivots.

    Criteria:
    - Alternating (High A, Low X, High B='HH') from newest confirmed pivots backward.
    - Setup freshness: len(closes) - 1 - b_idx <= max_setup_age_bars.
    - Post-B pullback into 0.382-0.786 Fibonacci zone without breaching X (1.0).
    - Directional momentum rebound (closes[-1] > closes[-2]) + EMA50 alignment.
    - ATR-padded 1.272 stop-loss, risk_reward >= 1.5, take_profit > entry > stop_loss.
    """
    n = len(closes)
    if n < 2 or len(highs) != n or len(lows) != n:
        return {"signal": "none", "version": "v2", "pattern": "HH-HL-HH", "reason": "Insufficient or mismatched OHLC"}

    entry = float(closes[-1])
    if entry <= float(closes[-2]):
        return {"signal": "none", "version": "v2", "pattern": "HH-HL-HH", "reason": "No bullish momentum rebound"}

    ema50_val = float(ema50_value) if ema50_value is not None else compute_ema(closes, 50)[-1]
    if entry <= ema50_val:
        return {"signal": "none", "version": "v2", "pattern": "HH-HL-HH", "reason": "Price below EMA50"}

    if pivots is None:
        pivots = detect_alternating_zigzag(closes, highs, lows, period=zigzag_period)
    if len(pivots) < 3:
        return {"signal": "none", "version": "v2", "pattern": "HH-HL-HH", "reason": "Not enough alternating pivots"}

    atr_val = float(atr14_value) if atr14_value is not None else compute_atr(highs, lows, closes, period=14)[-1]
    last_bar_idx = n - 1
    last_failure: Optional[str] = None

    for i in range(len(pivots) - 3, -1, -1):
        pa, px, pb = pivots[i], pivots[i + 1], pivots[i + 2]
        b_idx = int(pb["index"])
        if last_bar_idx - b_idx > max_setup_age_bars:
            if last_failure is None:
                last_failure = "Setup age exceeds max_setup_age_bars"
            break

        if pb["type"] != "high" or px["type"] != "low" or pa["type"] != "high":
            continue
        if pb["label"] != "HH":
            last_failure = "Pivot B is not a Higher High (HH)"
            continue

        a_idx, a_price = int(pa["index"]), float(pa["price"])
        x_idx, x_price = int(px["index"]), float(px["price"])
        b_price = float(pb["price"])

        if b_idx >= last_bar_idx:
            continue
        if x_price <= 0 or (b_price - x_price) / x_price < min_swing_pct:
            last_failure = "Swing amplitude below minimum threshold"
            continue

        fib = calculate_fib_levels_long(b_price, x_price)
        if not fib:
            last_failure = "Invalid Fibonacci geometry"
            continue

        fib_0382 = fib["0.382"]
        fib_0786 = fib["0.786"]
        fib_1000 = fib["1.0"]

        breached_x = False
        touched_zone = False
        for j in range(b_idx + 1, n):
            lo_j = float(lows[j])
            hi_j = float(highs[j])
            if lo_j < fib_1000:
                breached_x = True
                break
            if lo_j <= fib_0382 and hi_j >= fib_0786:
                touched_zone = True

        if breached_x:
            last_failure = "Post-B pullback breached pivot X (1.0)"
            continue
        if not touched_zone:
            last_failure = "No post-B pullback into 0.382-0.786 zone"
            continue
        if entry >= fib["0.0"] or entry < fib_0786:
            last_failure = "Entry outside valid post-pullback rebound range"
            continue

        stop_loss = max(1e-8, float(fib["1.272"]) - atr_sl_pad * atr_val)
        diff = b_price - x_price
        take_profit = float(b_price + tp_fib_extension * diff)

        if not (take_profit > entry > stop_loss):
            last_failure = "Invalid long TP/entry/SL ordering"
            continue

        risk = entry - stop_loss
        reward = take_profit - entry
        risk_reward = reward / risk if risk > 0 else 0.0
        if risk_reward < min_risk_reward:
            last_failure = f"Risk-reward {risk_reward:.2f} below {min_risk_reward:.2f}"
            continue

        pattern_str = f"{pa['label']}-{px['label']}-{pb['label']}"
        return {
            "signal": "long",
            "version": "v2",
            "pattern": pattern_str,
            "reason": "Long v2 pullback rebound confirmed with EMA50 and alternating ZigZag",
            "entry": entry,
            "a": {"index": a_idx, "price": a_price, "label": pa["label"]},
            "x": {"index": x_idx, "price": x_price, "label": px["label"]},
            "b": {"index": b_idx, "price": b_price, "label": pb["label"]},
            "fib_levels": fib,
            "stop_loss": round(stop_loss, 8),
            "take_profit": round(take_profit, 8),
            "risk_reward": round(risk_reward, 4),
            "atr14": round(atr_val, 8),
            "ema50": round(ema50_val, 8),
        }

    return {
        "signal": "none",
        "version": "v2",
        "pattern": "HH-HL-HH",
        "reason": last_failure or "No valid v2 long pullback setup",
    }


def evaluate_short_signal_v2(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int = 10,
    max_setup_age_bars: int = 40,
    min_swing_pct: float = 0.015,
    atr_sl_pad: float = 0.5,
    tp_fib_extension: float = 1.0,
    min_risk_reward: float = 1.5,
    ema50_value: Optional[float] = None,
    atr14_value: Optional[float] = None,
    pivots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Evaluate v2 Short signal on alternating ZigZag pivots.

    Criteria:
    - Alternating (Low A, High X, Low B='LL') from newest confirmed pivots backward.
    - Setup freshness: len(closes) - 1 - b_idx <= max_setup_age_bars.
    - Post-B pullback into 0.382-0.786 Fibonacci zone without breaching X (1.0).
    - Directional momentum rebound (closes[-1] < closes[-2]) + EMA50 alignment.
    - ATR-padded 1.272 stop-loss, risk_reward >= 1.5, stop_loss > entry > take_profit.
    """
    n = len(closes)
    if n < 2 or len(highs) != n or len(lows) != n:
        return {"signal": "none", "version": "v2", "pattern": "LL-LH-LL", "reason": "Insufficient or mismatched OHLC"}

    entry = float(closes[-1])
    if entry >= float(closes[-2]):
        return {"signal": "none", "version": "v2", "pattern": "LL-LH-LL", "reason": "No bearish momentum rebound"}

    ema50_val = float(ema50_value) if ema50_value is not None else compute_ema(closes, 50)[-1]
    if entry >= ema50_val:
        return {"signal": "none", "version": "v2", "pattern": "LL-LH-LL", "reason": "Price above EMA50"}

    if pivots is None:
        pivots = detect_alternating_zigzag(closes, highs, lows, period=zigzag_period)
    if len(pivots) < 3:
        return {"signal": "none", "version": "v2", "pattern": "LL-LH-LL", "reason": "Not enough alternating pivots"}

    atr_val = float(atr14_value) if atr14_value is not None else compute_atr(highs, lows, closes, period=14)[-1]
    last_bar_idx = n - 1
    last_failure: Optional[str] = None

    for i in range(len(pivots) - 3, -1, -1):
        pa, px, pb = pivots[i], pivots[i + 1], pivots[i + 2]
        b_idx = int(pb["index"])
        if last_bar_idx - b_idx > max_setup_age_bars:
            if last_failure is None:
                last_failure = "Setup age exceeds max_setup_age_bars"
            break

        if pb["type"] != "low" or px["type"] != "high" or pa["type"] != "low":
            continue
        if pb["label"] != "LL":
            last_failure = "Pivot B is not a Lower Low (LL)"
            continue

        a_idx, a_price = int(pa["index"]), float(pa["price"])
        x_idx, x_price = int(px["index"]), float(px["price"])
        b_price = float(pb["price"])

        if b_idx >= last_bar_idx:
            continue
        if x_price <= 0 or (x_price - b_price) / x_price < min_swing_pct:
            last_failure = "Swing amplitude below minimum threshold"
            continue

        fib = calculate_fib_levels_short(b_price, x_price)
        if not fib:
            last_failure = "Invalid Fibonacci geometry"
            continue

        fib_0382 = fib["0.382"]
        fib_0786 = fib["0.786"]
        fib_1000 = fib["1.0"]

        breached_x = False
        touched_zone = False
        for j in range(b_idx + 1, n):
            hi_j = float(highs[j])
            lo_j = float(lows[j])
            if hi_j > fib_1000:
                breached_x = True
                break
            if hi_j >= fib_0382 and lo_j <= fib_0786:
                touched_zone = True

        if breached_x:
            last_failure = "Post-B pullback breached pivot X (1.0)"
            continue
        if not touched_zone:
            last_failure = "No post-B pullback into 0.382-0.786 zone"
            continue
        if entry <= fib["0.0"] or entry > fib_0786:
            last_failure = "Entry outside valid post-pullback rebound range"
            continue

        stop_loss = float(fib["1.272"]) + atr_sl_pad * atr_val
        diff = x_price - b_price
        take_profit = float(max(1e-8, b_price - tp_fib_extension * diff))

        if not (stop_loss > entry > take_profit):
            last_failure = "Invalid short SL/entry/TP ordering"
            continue

        risk = stop_loss - entry
        reward = entry - take_profit
        risk_reward = reward / risk if risk > 0 else 0.0
        if risk_reward < min_risk_reward:
            last_failure = f"Risk-reward {risk_reward:.2f} below {min_risk_reward:.2f}"
            continue

        pattern_str = f"{pa['label']}-{px['label']}-{pb['label']}"
        return {
            "signal": "short",
            "version": "v2",
            "pattern": pattern_str,
            "reason": "Short v2 pullback rebound confirmed with EMA50 and alternating ZigZag",
            "entry": entry,
            "a": {"index": a_idx, "price": a_price, "label": pa["label"]},
            "x": {"index": x_idx, "price": x_price, "label": px["label"]},
            "b": {"index": b_idx, "price": b_price, "label": pb["label"]},
            "fib_levels": fib,
            "stop_loss": round(stop_loss, 8),
            "take_profit": round(take_profit, 8),
            "risk_reward": round(risk_reward, 4),
            "atr14": round(atr_val, 8),
            "ema50": round(ema50_val, 8),
        }

    return {
        "signal": "none",
        "version": "v2",
        "pattern": "LL-LH-LL",
        "reason": last_failure or "No valid v2 short pullback setup",
    }


def _compute_last_adx14(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]) -> float:
    """Compute the latest Wilder ADX(14) value via lazy import to avoid circular module loading."""
    from .regime import compute_adx

    return compute_adx(highs, lows, closes, period=14)["adx"][-1]


def _evaluate_signal_v3(
    direction: str,
    v2_evaluator: Callable[..., Dict[str, Any]],
    default_pattern: str,
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int,
    max_setup_age_bars: int,
    min_swing_pct: float,
    atr_sl_pad: float,
    tp_fib_extension: float,
    min_risk_reward: float,
    min_adx: float,
    min_atr_pct: float,
    max_atr_pct: float,
    trailing_entry_offset_pct: float,
    ema50_value: Optional[float],
    atr14_value: Optional[float],
    adx14_value: Optional[float],
    pivots: Optional[Sequence[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Evaluate v3 signal by layering local ADX(14), ATR volatility quality, and delayed-entry metadata onto v2."""
    n = len(closes)
    if n < 2 or len(highs) != n or len(lows) != n:
        return {
            "signal": "none",
            "version": "v3",
            "pattern": default_pattern,
            "reason": "Insufficient or mismatched OHLC",
        }

    entry = float(closes[-1])
    atr_val = float(atr14_value) if atr14_value is not None else compute_atr(highs, lows, closes, period=14)[-1]
    atr_pct = (atr_val / entry) if entry > 0 else 0.0
    if atr_pct < min_atr_pct:
        return {
            "signal": "none",
            "version": "v3",
            "pattern": default_pattern,
            "reason": f"ATR volatility {atr_pct:.5f} below minimum {min_atr_pct:.5f}",
        }
    if atr_pct > max_atr_pct:
        return {
            "signal": "none",
            "version": "v3",
            "pattern": default_pattern,
            "reason": f"ATR volatility {atr_pct:.5f} exceeds maximum {max_atr_pct:.5f}",
        }

    adx_val = float(adx14_value) if adx14_value is not None else _compute_last_adx14(highs, lows, closes)
    if adx_val < min_adx:
        return {
            "signal": "none",
            "version": "v3",
            "pattern": default_pattern,
            "reason": f"Local ADX14 {adx_val:.2f} below {min_adx:.2f}",
        }

    result = v2_evaluator(
        closes=closes,
        highs=highs,
        lows=lows,
        zigzag_period=zigzag_period,
        max_setup_age_bars=max_setup_age_bars,
        min_swing_pct=min_swing_pct,
        atr_sl_pad=atr_sl_pad,
        tp_fib_extension=tp_fib_extension,
        min_risk_reward=min_risk_reward,
        ema50_value=ema50_value,
        atr14_value=atr_val,
        pivots=pivots,
    )
    result["version"] = "v3"
    if result.get("signal") == direction:
        offset = float(trailing_entry_offset_pct)
        trigger_mult = (1.0 + offset) if direction == "long" else (1.0 - offset)
        result["adx14"] = round(adx_val, 4)
        result["atr_pct"] = round(atr_pct, 6)
        result["trailing_entry_offset_pct"] = offset
        result["delayed_entry_trigger"] = round(entry * trigger_mult, 8)
        result["reason"] = (
            f"{direction.capitalize()} v3 pullback rebound confirmed with ADX14, "
            "volatility quality, EMA50, and alternating ZigZag"
        )
    return result


def evaluate_long_signal_v3(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int = 10,
    max_setup_age_bars: int = 40,
    min_swing_pct: float = 0.015,
    atr_sl_pad: float = 0.5,
    tp_fib_extension: float = 1.0,
    min_risk_reward: float = 1.5,
    min_adx: float = 18.0,
    min_atr_pct: float = 0.0015,
    max_atr_pct: float = 0.08,
    trailing_entry_offset_pct: float = 0.003,
    ema50_value: Optional[float] = None,
    atr14_value: Optional[float] = None,
    adx14_value: Optional[float] = None,
    pivots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate v3 Long signal with local ADX(14), ATR volatility quality, and delayed-entry trigger metadata."""
    return _evaluate_signal_v3(
        direction="long",
        v2_evaluator=evaluate_long_signal_v2,
        default_pattern="HH-HL-HH",
        closes=closes,
        highs=highs,
        lows=lows,
        zigzag_period=zigzag_period,
        max_setup_age_bars=max_setup_age_bars,
        min_swing_pct=min_swing_pct,
        atr_sl_pad=atr_sl_pad,
        tp_fib_extension=tp_fib_extension,
        min_risk_reward=min_risk_reward,
        min_adx=min_adx,
        min_atr_pct=min_atr_pct,
        max_atr_pct=max_atr_pct,
        trailing_entry_offset_pct=trailing_entry_offset_pct,
        ema50_value=ema50_value,
        atr14_value=atr14_value,
        adx14_value=adx14_value,
        pivots=pivots,
    )


def evaluate_short_signal_v3(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int = 10,
    max_setup_age_bars: int = 40,
    min_swing_pct: float = 0.015,
    atr_sl_pad: float = 0.5,
    tp_fib_extension: float = 1.0,
    min_risk_reward: float = 1.5,
    min_adx: float = 18.0,
    min_atr_pct: float = 0.0015,
    max_atr_pct: float = 0.08,
    trailing_entry_offset_pct: float = 0.003,
    ema50_value: Optional[float] = None,
    atr14_value: Optional[float] = None,
    adx14_value: Optional[float] = None,
    pivots: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evaluate v3 Short signal with local ADX(14), ATR volatility quality, and delayed-entry trigger metadata."""
    return _evaluate_signal_v3(
        direction="short",
        v2_evaluator=evaluate_short_signal_v2,
        default_pattern="LL-LH-LL",
        closes=closes,
        highs=highs,
        lows=lows,
        zigzag_period=zigzag_period,
        max_setup_age_bars=max_setup_age_bars,
        min_swing_pct=min_swing_pct,
        atr_sl_pad=atr_sl_pad,
        tp_fib_extension=tp_fib_extension,
        min_risk_reward=min_risk_reward,
        min_adx=min_adx,
        min_atr_pct=min_atr_pct,
        max_atr_pct=max_atr_pct,
        trailing_entry_offset_pct=trailing_entry_offset_pct,
        ema50_value=ema50_value,
        atr14_value=atr14_value,
        adx14_value=adx14_value,
        pivots=pivots,
    )


def evaluate_signals(
    closes: Sequence[float],
    highs: Sequence[float],
    lows: Sequence[float],
    zigzag_period: int = 10,
    strategy_version: str = "v2",
    allow_long: bool = True,
    allow_short: bool = True,
    max_setup_age_bars: int = 40,
    min_adx: float = 18.0,
    min_atr_pct: float = 0.0015,
    max_atr_pct: float = 0.08,
    trailing_entry_offset_pct: float = 0.003,
) -> Dict[str, Any]:
    """Evaluate both Long and Short signals for strategy_version ('v1', 'v2', or 'v3')."""
    version = strategy_version.lower().strip()
    if version not in ("v1", "v2", "v3"):
        raise ValueError(f"Unsupported strategy_version: {strategy_version!r}")

    candidates: List[Dict[str, Any]] = []
    reasons: Dict[str, str] = {}

    if version == "v1":
        if allow_long:
            long_sig = evaluate_long_signal_v1(closes, highs, lows, zigzag_period=zigzag_period)
            if long_sig.get("signal") == "long":
                candidates.append(long_sig)
            else:
                reasons["long"] = str(long_sig.get("reason", ""))
        if allow_short:
            short_sig = evaluate_short_signal_v1(closes, highs, lows, zigzag_period=zigzag_period)
            if short_sig.get("signal") == "short":
                candidates.append(short_sig)
            else:
                reasons["short"] = str(short_sig.get("reason", ""))
    elif version == "v2":
        n = len(closes)
        pivots: Optional[List[Dict[str, Any]]] = None
        ema50_val: Optional[float] = None
        atr14_val: Optional[float] = None
        if n >= 2 and len(highs) == n and len(lows) == n:
            ema50_val = compute_ema(closes, 50)[-1]
            atr14_val = compute_atr(highs, lows, closes, period=14)[-1]
            pivots = detect_alternating_zigzag(closes, highs, lows, period=zigzag_period)

        if allow_long:
            long_sig = evaluate_long_signal_v2(
                closes,
                highs,
                lows,
                zigzag_period=zigzag_period,
                max_setup_age_bars=max_setup_age_bars,
                ema50_value=ema50_val,
                atr14_value=atr14_val,
                pivots=pivots,
            )
            if long_sig.get("signal") == "long":
                candidates.append(long_sig)
            else:
                reasons["long"] = str(long_sig.get("reason", ""))
        if allow_short:
            short_sig = evaluate_short_signal_v2(
                closes,
                highs,
                lows,
                zigzag_period=zigzag_period,
                max_setup_age_bars=max_setup_age_bars,
                ema50_value=ema50_val,
                atr14_value=atr14_val,
                pivots=pivots,
            )
            if short_sig.get("signal") == "short":
                candidates.append(short_sig)
            else:
                reasons["short"] = str(short_sig.get("reason", ""))
    else:
        n = len(closes)
        pivots = None
        ema50_val = None
        atr14_val = None
        adx14_val: Optional[float] = None
        if n >= 2 and len(highs) == n and len(lows) == n:
            ema50_val = compute_ema(closes, 50)[-1]
            atr14_val = compute_atr(highs, lows, closes, period=14)[-1]
            adx14_val = _compute_last_adx14(highs, lows, closes)
            pivots = detect_alternating_zigzag(closes, highs, lows, period=zigzag_period)

        if allow_long:
            long_sig = evaluate_long_signal_v3(
                closes,
                highs,
                lows,
                zigzag_period=zigzag_period,
                max_setup_age_bars=max_setup_age_bars,
                min_adx=min_adx,
                min_atr_pct=min_atr_pct,
                max_atr_pct=max_atr_pct,
                trailing_entry_offset_pct=trailing_entry_offset_pct,
                ema50_value=ema50_val,
                atr14_value=atr14_val,
                adx14_value=adx14_val,
                pivots=pivots,
            )
            if long_sig.get("signal") == "long":
                candidates.append(long_sig)
            else:
                reasons["long"] = str(long_sig.get("reason", ""))
        if allow_short:
            short_sig = evaluate_short_signal_v3(
                closes,
                highs,
                lows,
                zigzag_period=zigzag_period,
                max_setup_age_bars=max_setup_age_bars,
                min_adx=min_adx,
                min_atr_pct=min_atr_pct,
                max_atr_pct=max_atr_pct,
                trailing_entry_offset_pct=trailing_entry_offset_pct,
                ema50_value=ema50_val,
                atr14_value=atr14_val,
                adx14_value=adx14_val,
                pivots=pivots,
            )
            if short_sig.get("signal") == "short":
                candidates.append(short_sig)
            else:
                reasons["short"] = str(short_sig.get("reason", ""))

    if candidates:
        candidates.sort(key=lambda sig: (int(sig["b"]["index"]), float(sig.get("risk_reward", 0.0))), reverse=True)
        return candidates[0]

    return {
        "signal": "none",
        "version": version,
        "reason": "; ".join(f"{k}: {v}" for k, v in reasons.items() if v) or "No signal",
    }
