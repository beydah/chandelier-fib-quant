# ----- HEADER --------------------------------------------------
# File: signal_logic.py
# Description: ZigZag pivot detection, AxB Fibonacci retracements, and signal validation.

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

# ----- FUNCTION --------------------------------------------------


def F_Get_Highest(p_high: Sequence[float], p_period: int) -> Optional[int]:
    """Return the index of the highest value within the trailing p_period bars."""
    if p_period <= 0 or len(p_high) < p_period:
        return None
    recent_highs = list(p_high[-p_period:])
    max_index = recent_highs.index(max(recent_highs))
    return len(p_high) - p_period + max_index


def F_Get_Lowest(p_low: Sequence[float], p_period: int) -> Optional[int]:
    """Return the index of the lowest value within the trailing p_period bars."""
    if p_period <= 0 or len(p_low) < p_period:
        return None
    recent_lows = list(p_low[-p_period:])
    min_index = recent_lows.index(min(recent_lows))
    return len(p_low) - p_period + min_index


def F_Get_ZigZag(
    p_close: Sequence[float],
    p_high: Sequence[float],
    p_low: Sequence[float],
    p_period: int,
) -> List[List[Any]]:
    """Generate non-repainting confirmed ZigZag pivot points [index, price, label]."""
    if p_period <= 0 or len(p_close) < p_period * 2 + 1:
        return []
    if len(p_high) != len(p_close) or len(p_low) != len(p_close):
        return []

    zigzag_points: List[List[Any]] = []
    for i in range(p_period, len(p_close) - p_period):
        is_high = True
        for j in range(i - p_period, i + p_period + 1):
            if j != i and p_high[j] >= p_high[i]:
                is_high = False
                break

        is_low = True
        for j in range(i - p_period, i + p_period + 1):
            if j != i and p_low[j] <= p_low[i]:
                is_low = False
                break

        if is_high:
            prev_highs = [pt[1] for pt in zigzag_points if pt[2] in ("HH", "HL")]
            if prev_highs:
                label = "HH" if p_high[i] > max(prev_highs) else "LH"
            else:
                label = "HH"
            zigzag_points.append([i, float(p_high[i]), label])
        elif is_low:
            prev_lows = [pt[1] for pt in zigzag_points if pt[2] in ("LL", "LH")]
            if prev_lows:
                label = "LL" if p_low[i] < min(prev_lows) else "HL"
            else:
                label = "LL"
            zigzag_points.append([i, float(p_low[i]), label])

    return zigzag_points


def F_Get_ZigZag_Periodic(p_close: Sequence[float], p_period: int = 10) -> List[float]:
    """Return ordered ZigZag pivot prices from a closing-price series."""
    if not p_close:
        return []
    points = F_Get_ZigZag(p_close, p_close, p_close, p_period)
    return [float(pt[1]) for pt in points]


def F_Calculate_Fib_Levels_Long(p_b_point: float, p_x_point: float) -> Dict[str, float]:
    """Calculate Fibonacci retracement and SL levels for long setups (B=0.0 top, X=1.0 bottom)."""
    diff = p_b_point - p_x_point
    if diff <= 0:
        return {}
    return {
        "0.0": float(p_b_point),
        "0.01": float(p_b_point - diff * 0.01),
        "0.236": float(p_b_point - diff * 0.236),
        "0.382": float(p_b_point - diff * 0.382),
        "0.5": float(p_b_point - diff * 0.5),
        "0.618": float(p_b_point - diff * 0.618),
        "0.786": float(p_b_point - diff * 0.786),
        "1.0": float(p_x_point),
        "1.272": float(p_x_point - diff * 0.272),
    }


def F_Calculate_Fib_Levels_Short(p_b_point: float, p_x_point: float) -> Dict[str, float]:
    """Calculate Fibonacci retracement and SL levels for short setups (B=0.0 bottom, X=1.0 top)."""
    diff = p_x_point - p_b_point
    if diff <= 0:
        return {}
    return {
        "0.0": float(p_b_point),
        "0.01": float(p_b_point + diff * 0.01),
        "0.236": float(p_b_point + diff * 0.236),
        "0.382": float(p_b_point + diff * 0.382),
        "0.5": float(p_b_point + diff * 0.5),
        "0.618": float(p_b_point + diff * 0.618),
        "0.786": float(p_b_point + diff * 0.786),
        "1.0": float(p_x_point),
        "1.272": float(p_x_point + diff * 0.272),
    }


_FIB_CHAIN: Tuple[Tuple[str, Optional[str]], ...] = (
    ("0.382", "0.01"),
    ("0.5", "0.236"),
    ("0.618", "0.382"),
    ("0.786", "0.618"),
    ("1.0", None),
)


def _validate_fib_chain(
    p_close: Sequence[float],
    p_high: Sequence[float],
    p_low: Sequence[float],
    fib: Dict[str, float],
    left_idx: int,
    right_idx: int,
) -> Optional[str]:
    """Validate ordered Fibonacci touch sequence between A and B. Returns failing level or None."""
    right = right_idx
    for must_touch, must_not_touch in _FIB_CHAIN:
        found = False
        touch_idx: Optional[int] = None
        for j in range(right, left_idx - 1, -1):
            candle_low = min(p_high[j], p_low[j], p_close[j])
            candle_high = max(p_high[j], p_low[j], p_close[j])
            touched = candle_low <= fib[must_touch] <= candle_high
            not_touched = False
            if must_not_touch is not None:
                not_touched = candle_low <= fib[must_not_touch] <= candle_high
            if touched and not not_touched:
                found = True
                touch_idx = j
                break
        if not found or touch_idx is None:
            return must_touch
        right = touch_idx - 1
    return None


def _evaluate_signal_pattern(
    p_close: Sequence[float],
    p_high: Sequence[float],
    p_low: Sequence[float],
    p_zigzag_period: int,
    direction: str,
    pattern_labels: Tuple[str, str, str],
    fib_fn: Callable[[float, float], Dict[str, float]],
) -> Dict[str, Any]:
    """Evaluate ZigZag triples from newest to oldest and build signal metadata."""
    pattern_str = "-".join(pattern_labels)
    if not p_close or not p_high or not p_low:
        return {"signal": "none", "pattern": pattern_str, "reason": "Empty price series"}
    if len(p_close) != len(p_high) or len(p_close) != len(p_low):
        return {"signal": "none", "pattern": pattern_str, "reason": "Mismatched OHLC lengths"}

    zigzag_points = F_Get_ZigZag(p_close, p_high, p_low, p_zigzag_period)
    if len(zigzag_points) < 3:
        return {"signal": "none", "pattern": pattern_str, "reason": "Not enough ZigZag points"}

    entry = float(p_close[-1])
    last_failure: Optional[str] = None

    for i in range(len(zigzag_points) - 3, -1, -1):
        label_a, label_x, label_b = (
            zigzag_points[i][2],
            zigzag_points[i + 1][2],
            zigzag_points[i + 2][2],
        )
        if (label_a, label_x, label_b) != pattern_labels:
            continue

        a_idx, a_price = int(zigzag_points[i][0]), float(zigzag_points[i][1])
        x_idx, x_price = int(zigzag_points[i + 1][0]), float(zigzag_points[i + 1][1])
        b_idx, b_price = int(zigzag_points[i + 2][0]), float(zigzag_points[i + 2][1])

        if x_price <= 0 or abs(b_price - x_price) / x_price < 0.02:
            last_failure = "Swing amplitude below 2% threshold"
            continue

        fib = fib_fn(b_price, x_price)
        if not fib or fib.get("1.0") != x_price or fib.get("0.0") != b_price:
            last_failure = "Invalid Fibonacci geometry"
            continue

        failed_level = _validate_fib_chain(p_close, p_high, p_low, fib, a_idx, b_idx)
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
                take_profit = float(
                    max(1e-8, min(b_price - diff * 0.272, entry - 1.5 * (stop_loss - entry)))
                )
            if not (stop_loss > entry > take_profit):
                last_failure = "Invalid short SL/entry/TP ordering"
                continue
            risk = stop_loss - entry
            reward = entry - take_profit

        risk_reward = round(reward / risk, 4) if risk > 0 else 0.0

        return {
            "signal": direction,
            "pattern": pattern_str,
            "reason": f"{direction.capitalize()} signal generated with AxB ZigZag and Fibonacci chain",
            "entry": entry,
            "a": {"index": a_idx, "price": a_price, "label": label_a},
            "x": {"index": x_idx, "price": x_price, "label": label_x},
            "b": {"index": b_idx, "price": b_price, "label": label_b},
            "fib_levels": fib,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "risk_reward": risk_reward,
        }

    return {
        "signal": "none",
        "pattern": pattern_str,
        "reason": last_failure or f"No {pattern_str} pattern found",
    }


def F_Get_Long_Signal(
    p_close: Sequence[float],
    p_high: Sequence[float],
    p_low: Sequence[float],
    p_zigzag_period: int = 10,
) -> Dict[str, Any]:
    """Find HH(a)-LH(x)-HH(b) pattern from newest swing backward and validate AxB Fibonacci chain."""
    return _evaluate_signal_pattern(
        p_close=p_close,
        p_high=p_high,
        p_low=p_low,
        p_zigzag_period=p_zigzag_period,
        direction="long",
        pattern_labels=("HH", "LH", "HH"),
        fib_fn=F_Calculate_Fib_Levels_Long,
    )


def F_Get_Short_Signal(
    p_close: Sequence[float],
    p_high: Sequence[float],
    p_low: Sequence[float],
    p_zigzag_period: int = 10,
) -> Dict[str, Any]:
    """Find LL(a)-LH(x)-LL(b) pattern from newest swing backward and validate AxB Fibonacci chain."""
    return _evaluate_signal_pattern(
        p_close=p_close,
        p_high=p_high,
        p_low=p_low,
        p_zigzag_period=p_zigzag_period,
        direction="short",
        pattern_labels=("LL", "LH", "LL"),
        fib_fn=F_Calculate_Fib_Levels_Short,
    )


def F_Get_Fibonacci(
    p_close: Sequence[float],
    p_high: Sequence[float],
    p_low: Sequence[float],
    p_zigzag_period: int = 10,
) -> Dict[str, float]:
    """Return Fibonacci levels based on the last two confirmed ZigZag pivots."""
    zigzag_points = F_Get_ZigZag(p_close, p_high, p_low, p_zigzag_period)
    if len(zigzag_points) < 2:
        return {}
    _, last_price, last_label = zigzag_points[-1]
    _, prev_price, _ = zigzag_points[-2]
    if last_label == "HH":
        return F_Calculate_Fib_Levels_Long(last_price, prev_price)
    if last_label == "LL":
        return F_Calculate_Fib_Levels_Short(last_price, prev_price)
    return {}
