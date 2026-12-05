"""Tests for ZigZag-Fibonacci signal detection and causal non-repainting backtester."""

from typing import Any, Dict, List, Tuple

from backend.trade import backtester, signal_logic


def _build_long_hh_lh_hh_series(
    a_price: float = 120.0,
    x_price: float = 100.0,
    b_price: float = 130.0,
    trailing_close: float = 126.0,
) -> Tuple[List[float], List[float], List[float]]:
    """Build a deterministic OHLC series producing a confirmed HH(a)-LH(x)-HH(b) Long signal."""
    # With p_period=2, non-pivot bars keep flat lows (low=90.0) so no unintended low pivots trigger,
    # except at specific Fibonacci step bars where we pair identical adjacent lows so is_low stays False.
    # Pivots: idx 3 -> HH(a_price), idx 9 -> LH(x_price), idx 18 -> HH(b_price).
    diff = b_price - x_price
    fib_0786 = b_price - diff * 0.786
    fib_0618 = b_price - diff * 0.618
    fib_0500 = b_price - diff * 0.500
    fib_0382 = b_price - diff * 0.382

    # Base bars (0..22): 23 bars total
    highs = [105.0] * 23
    lows = [90.0] * 23
    closes = [104.0] * 23

    # Initial climb to A (HH) at idx 3
    highs[0], highs[1], highs[2], highs[3], highs[4], highs[5] = 102.0, 108.0, 114.0, a_price, 112.0, 106.0
    closes[0], closes[1], closes[2], closes[3], closes[4], closes[5] = 101.0, 107.0, 113.0, a_price - 1.0, 111.0, 105.0

    # Local high X (LH) at idx 9 with high == x_price (< a_price)
    # Surrounding bars [7,8,10,11] have strictly lower highs and identical lows so X is a pure LH pivot.
    highs[6], highs[7], highs[8], highs[9], highs[10], highs[11] = 98.0, 96.0, 97.0, x_price, 98.0, 99.0
    closes[6], closes[7], closes[8], closes[9], closes[10], closes[11] = 97.5, 95.5, 96.5, x_price - 0.5, 97.5, 98.5

    # Ordered Fibonacci touch bars between X (idx 9) and B (idx 18):
    # idx 12 -> 0.786 (no 0.618), idx 13 -> 0.618 (no 0.382), idx 14 -> 0.5 (no 0.236), idx 15 -> 0.382 (no 0.01)
    # Pair equal lows on [12, 13] and [14, 15] or keep lows strictly rising/equal to highs of prev bars?
    # Actually keeping lows[12..15] flat at 90.0 lets [90.0, high] cover all fib levels cleanly,
    # Wait: if low=90.0, it would ALSO touch must_not_touch (e.g. 0.618 when checking 0.786)!
    # Instead, set narrow [low, high] bands around each target fib level, with adjacent equal lows so is_low=False!
    step_targets = [
        (12, fib_0786),
        (13, fib_0618),
        (14, fib_0500),
        (15, fib_0382),
    ]
    for idx, level in step_targets:
        highs[idx] = round(level + 0.2, 6)
        lows[idx] = round(level - 0.2, 6)
        closes[idx] = round(level, 6)

    # Ensure lows around 12..15 do not trigger an unintended LL/HL pivot:
    # Since lows[11]=90.0 < lows[12] < lows[13] < lows[14] < lows[15], and lows[16]=124.0 > lows[15],
    # lows are monotonically increasing across 11..16, so no bar in 11..16 is a local minimum!
    # Also ensure highs[12..15] are strictly increasing and < highs[18] so none is a local high pivot.
    # Keep lows[16..18] monotonically rising above fib_0382 so no HL pivot forms between X and B.
    lows[16] = round(fib_0382 + 1.0, 6)
    highs[16] = round(fib_0382 + 3.0, 6)
    closes[16] = round(fib_0382 + 2.0, 6)

    lows[17] = round(fib_0382 + 3.0, 6)
    highs[17] = round(b_price - 2.0, 6)
    closes[17] = round(b_price - 3.0, 6)

    # Pivot B (HH) at idx 18
    lows[18] = round(b_price - 1.5, 6)
    highs[18] = b_price
    closes[18] = b_price - 1.0

    # Confirmation bars 19..22 (strictly lower highs than B, non-min lows)
    for k, idx in enumerate(range(19, 23), start=1):
        highs[idx] = b_price - k * 0.8
        lows[idx] = b_price - k * 0.8 - 1.0
        closes[idx] = trailing_close if idx == 22 else b_price - k * 0.8 - 0.5

    return closes, highs, lows


def _build_short_ll_lh_ll_series(
    anchor_hh: float = 140.0,
    a_price: float = 100.0,
    x_price: float = 120.0,
    b_price: float = 90.0,
    trailing_close: float = 94.0,
) -> Tuple[List[float], List[float], List[float]]:
    """Build a deterministic OHLC series producing a confirmed LL(a)-LH(x)-LL(b) Short signal."""
    # With p_period=2:
    # idx 3 -> initial HH(anchor_hh) so a subsequent high <= anchor_hh is labeled LH
    # idx 8 -> LL(a_price)
    # idx 13 -> LH(x_price)
    # idx 20 -> LL(b_price)
    diff = x_price - b_price
    fib_0786 = b_price + diff * 0.786
    fib_0618 = b_price + diff * 0.618
    fib_0500 = b_price + diff * 0.500
    fib_0382 = b_price + diff * 0.382

    n_bars = 25
    highs = [135.0] * n_bars
    lows = [125.0] * n_bars
    closes = [130.0] * n_bars

    # idx 3: initial HH anchor
    highs[0], highs[1], highs[2], highs[3], highs[4], highs[5] = 131.0, 134.0, 137.0, anchor_hh, 136.0, 133.0
    closes[0], closes[1], closes[2], closes[3], closes[4], closes[5] = (
        130.0,
        133.0,
        136.0,
        anchor_hh - 1.0,
        135.0,
        132.0,
    )

    # idx 8: LL(a_price)
    lows[6], lows[7], lows[8], lows[9], lows[10] = 112.0, 105.0, a_price, 106.0, 113.0
    closes[6], closes[7], closes[8], closes[9], closes[10] = 113.0, 106.0, a_price + 0.5, 107.0, 114.0

    # idx 13: LH(x_price), with flat/high-safe lows [125, 125, ...] or monotone increasing highs to 13
    highs[11], highs[12], highs[13], highs[14], highs[15] = 115.0, 118.0, x_price, 119.0, 117.0
    lows[11], lows[12], lows[13], lows[14], lows[15] = 114.0, 116.0, 118.0, 116.0, 114.0
    closes[11], closes[12], closes[13], closes[14], closes[15] = 114.5, 117.0, x_price - 0.5, 117.5, 115.5

    # Monotonically decreasing step bars from X down to B touching 0.786 -> 0.618 -> 0.5 -> 0.382
    step_targets = [
        (16, fib_0786),
        (17, fib_0618),
        (18, fib_0500),
        (19, fib_0382),
    ]
    for idx, level in step_targets:
        highs[idx] = round(level + 0.2, 6)
        lows[idx] = round(level - 0.2, 6)
        closes[idx] = round(level, 6)

    # idx 20: LL(b_price)
    highs[20] = b_price + 2.0
    lows[20] = b_price
    closes[20] = b_price + 0.5

    # Confirmation bars 21..24 with strictly higher lows than b_price
    for k, idx in enumerate(range(21, n_bars), start=1):
        lows[idx] = b_price + k * 0.9
        highs[idx] = b_price + k * 0.9 + 1.5
        closes[idx] = trailing_close if idx == n_bars - 1 else b_price + k * 0.9 + 0.5

    return closes, highs, lows


def test_long_signal_hh_lh_hh_and_fib_1272_geometry() -> None:
    closes, highs, lows = _build_long_hh_lh_hh_series()
    res = signal_logic.F_Get_Long_Signal(closes, highs, lows, p_zigzag_period=2)

    assert res["signal"] == "long"
    assert res["pattern"] == "HH-LH-HH"
    assert res["a"]["label"] == "HH"
    assert res["x"]["label"] == "LH"
    assert res["b"]["label"] == "HH"
    assert "1.272" in res["fib_levels"]
    expected_sl = 100.0 - (130.0 - 100.0) * 0.272
    assert abs(res["stop_loss"] - expected_sl) < 1e-6
    assert res["take_profit"] > res["entry"] > res["stop_loss"]
    assert res["risk_reward"] > 0


def test_short_signal_ll_lh_ll_and_fib_1272_geometry() -> None:
    closes, highs, lows = _build_short_ll_lh_ll_series()
    res = signal_logic.F_Get_Short_Signal(closes, highs, lows, p_zigzag_period=2)

    assert res["signal"] == "short"
    assert res["pattern"] == "LL-LH-LL"
    assert res["a"]["label"] == "LL"
    assert res["x"]["label"] == "LH"
    assert res["b"]["label"] == "LL"
    assert "1.272" in res["fib_levels"]
    expected_sl = 120.0 + (120.0 - 90.0) * 0.272
    assert abs(res["stop_loss"] - expected_sl) < 1e-6
    assert res["stop_loss"] > res["entry"] > res["take_profit"]
    assert res["risk_reward"] > 0


def test_newest_swing_priority() -> None:
    # Concatenate two valid HH-LH-HH Long structures where the second has higher highs
    c1, h1, l1 = _build_long_hh_lh_hh_series(a_price=120.0, x_price=100.0, b_price=130.0, trailing_close=126.0)
    c2, h2, l2 = _build_long_hh_lh_hh_series(a_price=145.0, x_price=125.0, b_price=160.0, trailing_close=156.0)
    # Bridge bars with flat highs/lows so pivots remain cleanly separated
    bridge_c = [125.0, 124.0, 123.0]
    bridge_h = [126.0, 125.0, 124.0]
    bridge_l = [124.0, 123.0, 122.0]

    closes = c1 + bridge_c + c2
    highs = h1 + bridge_h + h2
    lows = l1 + bridge_l + l2

    res = signal_logic.F_Get_Long_Signal(closes, highs, lows, p_zigzag_period=2)
    assert res["signal"] == "long"
    # Second pattern's b_idx sits in the second half (> len(c1) + len(bridge_c))
    assert res["b"]["index"] >= len(c1) + len(bridge_c)
    assert res["b"]["price"] == 160.0


def test_backtester_causal_prefix_invariance() -> None:
    # Combine synthetic waves + an explicit Long & Short signal sequence to guarantee multiple trades
    long_c, long_h, long_l = _build_long_hh_lh_hh_series(trailing_close=126.0)
    # Add follow-through bars that hit take profit cleanly
    extra_c = [128.0, 131.0, 135.0, 140.0, 145.0]
    extra_h = [129.0, 132.0, 136.0, 142.0, 146.0]
    extra_l = [127.0, 130.0, 134.0, 139.0, 144.0]

    short_c, short_h, short_l = _build_short_ll_lh_ll_series(trailing_close=94.0)
    short_extra_c = [92.0, 88.0, 82.0, 75.0, 70.0]
    short_extra_h = [93.0, 89.0, 83.0, 76.0, 71.0]
    short_extra_l = [91.0, 87.0, 81.0, 74.0, 69.0]

    closes = long_c + extra_c + short_c + short_extra_c
    highs = long_h + extra_h + short_h + short_extra_h
    lows = long_l + extra_l + short_l + short_extra_l

    candles: List[Dict[str, Any]] = [
        {
            "timestamp": 1_700_000_000_000 + i * 900_000,
            "open": closes[i],
            "high": highs[i],
            "low": lows[i],
            "close": closes[i],
            "volume": 100_000.0,
        }
        for i in range(len(closes))
    ]

    full_res = backtester.run_zigzag_fib_backtest(candles, zigzag_period=2)
    assert full_res["total_trades"] >= 1

    # Causal confirmation rule: every trade must enter at or after b_idx + zigzag_period
    for trade in full_res["trades"]:
        assert trade["entry_bar"] >= trade["pivot_b_idx"] + 2

    # Prefix invariance: truncating future bars after a closed trade cannot alter earlier trades
    first_trade = full_res["trades"][0]
    cutoff = first_trade["exit_bar"] + 2
    prefix_res = backtester.run_zigzag_fib_backtest(candles[:cutoff], zigzag_period=2)
    assert prefix_res["total_trades"] >= 1
    assert prefix_res["trades"][0] == first_trade


def test_backtester_sl_before_tp_conservative_tie_break() -> None:
    closes, highs, lows = _build_long_hh_lh_hh_series(trailing_close=126.0)
    # Long signal becomes visible at bar 20 (b_idx=18 + period=2).
    # At bar 21 (after entry at bar 20), inject an intrabar spike hitting BOTH
    # stop_loss (< 91.84) AND take_profit (> 138.16) simultaneously.
    candles: List[Dict[str, Any]] = [
        {
            "timestamp": 1_700_000_000_000 + i * 900_000,
            "open": closes[i],
            "high": highs[i],
            "low": lows[i],
            "close": closes[i],
            "volume": 100_000.0,
        }
        for i in range(len(closes))
    ]
    # Make bar 21 sweep both SL and TP simultaneously
    candles[21]["low"] = 50.0
    candles[21]["high"] = 250.0

    res = backtester.run_zigzag_fib_backtest(candles, zigzag_period=2, allow_short=False)
    assert res["total_trades"] >= 1
    first_trade = res["trades"][0]
    assert first_trade["entry_bar"] == 20
    assert first_trade["exit_bar"] == 21
    assert first_trade["exit_reason"] == "stop_loss"


def test_backtester_fee_and_slippage_deduction() -> None:
    closes, highs, lows = _build_long_hh_lh_hh_series(trailing_close=126.0)
    extra_c = [128.0, 135.0, 145.0]
    extra_h = [129.0, 136.0, 146.0]
    extra_l = [127.0, 134.0, 144.0]
    candles = [
        {
            "timestamp": 1_700_000_000_000 + i * 900_000,
            "open": (closes + extra_c)[i],
            "high": (highs + extra_h)[i],
            "low": (lows + extra_l)[i],
            "close": (closes + extra_c)[i],
            "volume": 100_000.0,
        }
        for i in range(len(closes) + len(extra_c))
    ]

    zero_friction = backtester.run_zigzag_fib_backtest(
        candles,
        zigzag_period=2,
        fee_bps=0.0,
        slippage_bps=0.0,
        allow_short=False,
    )
    with_friction = backtester.run_zigzag_fib_backtest(
        candles,
        zigzag_period=2,
        fee_bps=10.0,
        slippage_bps=5.0,
        allow_short=False,
    )

    assert zero_friction["total_trades"] >= 1
    assert zero_friction["total_fees"] == 0.0
    assert with_friction["total_fees"] > 0.0
    assert with_friction["final_equity"] < zero_friction["final_equity"]
