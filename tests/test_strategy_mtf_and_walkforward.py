"""Tests for ZigZag-Fibonacci v1/v2 signals, MTF causal alignment, backtester, and walk-forward suite."""

from typing import Any, Dict, List, Tuple

from bybit_scanner.strategy import backtester, mtf_confluence, regime, walk_forward, zigzag_fib


def build_long_hh_lh_hh_series(
    a_price: float = 120.0,
    x_price: float = 100.0,
    b_price: float = 130.0,
    trailing_close: float = 126.0,
) -> Tuple[List[float], List[float], List[float]]:
    """Build a deterministic OHLC series producing a confirmed v1 HH(a)-LH(x)-HH(b) Long signal."""
    diff = b_price - x_price
    fib_0786 = b_price - diff * 0.786
    fib_0618 = b_price - diff * 0.618
    fib_0500 = b_price - diff * 0.500
    fib_0382 = b_price - diff * 0.382

    highs = [105.0] * 23
    lows = [90.0] * 23
    closes = [104.0] * 23

    highs[0], highs[1], highs[2], highs[3], highs[4], highs[5] = 102.0, 108.0, 114.0, a_price, 112.0, 106.0
    closes[0], closes[1], closes[2], closes[3], closes[4], closes[5] = 101.0, 107.0, 113.0, a_price - 1.0, 111.0, 105.0

    highs[6], highs[7], highs[8], highs[9], highs[10], highs[11] = 98.0, 96.0, 97.0, x_price, 98.0, 99.0
    closes[6], closes[7], closes[8], closes[9], closes[10], closes[11] = 97.5, 95.5, 96.5, x_price - 0.5, 97.5, 98.5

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

    lows[16] = round(fib_0382 + 1.0, 6)
    highs[16] = round(fib_0382 + 3.0, 6)
    closes[16] = round(fib_0382 + 2.0, 6)

    lows[17] = round(fib_0382 + 3.0, 6)
    highs[17] = round(b_price - 2.0, 6)
    closes[17] = round(b_price - 3.0, 6)

    lows[18] = round(b_price - 1.5, 6)
    highs[18] = b_price
    closes[18] = b_price - 1.0

    for k, idx in enumerate(range(19, 23), start=1):
        highs[idx] = b_price - k * 0.8
        lows[idx] = b_price - k * 0.8 - 1.0
        closes[idx] = trailing_close if idx == 22 else b_price - k * 0.8 - 0.5

    return closes, highs, lows


def build_short_ll_lh_ll_series(
    anchor_hh: float = 140.0,
    a_price: float = 100.0,
    x_price: float = 120.0,
    b_price: float = 90.0,
    trailing_close: float = 94.0,
) -> Tuple[List[float], List[float], List[float]]:
    """Build a deterministic OHLC series producing a confirmed v1 LL(a)-LH(x)-LL(b) Short signal."""
    diff = x_price - b_price
    fib_0786 = b_price + diff * 0.786
    fib_0618 = b_price + diff * 0.618
    fib_0500 = b_price + diff * 0.500
    fib_0382 = b_price + diff * 0.382

    n_bars = 25
    highs = [135.0] * n_bars
    lows = [125.0] * n_bars
    closes = [130.0] * n_bars

    highs[0], highs[1], highs[2], highs[3], highs[4], highs[5] = 131.0, 134.0, 137.0, anchor_hh, 136.0, 133.0
    closes[0], closes[1], closes[2], closes[3], closes[4], closes[5] = (
        130.0,
        133.0,
        136.0,
        anchor_hh - 1.0,
        135.0,
        132.0,
    )

    lows[6], lows[7], lows[8], lows[9], lows[10] = 112.0, 105.0, a_price, 106.0, 113.0
    closes[6], closes[7], closes[8], closes[9], closes[10] = 113.0, 106.0, a_price + 0.5, 107.0, 114.0

    highs[11], highs[12], highs[13], highs[14], highs[15] = 115.0, 118.0, x_price, 119.0, 117.0
    lows[11], lows[12], lows[13], lows[14], lows[15] = 114.0, 116.0, 118.0, 116.0, 114.0
    closes[11], closes[12], closes[13], closes[14], closes[15] = 114.5, 117.0, x_price - 0.5, 117.5, 115.5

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

    highs[20] = b_price + 2.0
    lows[20] = b_price
    closes[20] = b_price + 0.5

    for k, idx in enumerate(range(21, n_bars), start=1):
        lows[idx] = b_price + k * 0.9
        highs[idx] = b_price + k * 0.9 + 1.5
        closes[idx] = trailing_close if idx == n_bars - 1 else b_price + k * 0.9 + 0.5

    return closes, highs, lows


def build_v2_long_series() -> Tuple[List[float], List[float], List[float]]:
    """Build a deterministic 67-bar OHLC series triggering evaluate_long_signal_v2."""
    # Warmup bars 0..49 keeping EMA50 near ~95
    closes = [92.0 + (i % 4) * 0.5 for i in range(50)]
    highs = [c + 0.6 for c in closes]
    lows = [c - 0.6 for c in closes]

    # Swing up to A (HH=115) at bar 52
    swing_a = [
        (100.0, 101.0, 99.0),
        (108.0, 109.0, 107.0),
        (114.0, 115.0, 112.0),  # idx 52: High A = 115
        (110.0, 112.0, 109.0),
        (107.0, 109.0, 106.5),
    ]
    # Pullback to X (Low=105) at bar 57
    swing_x = [
        (106.0, 107.5, 105.5),
        (106.0, 107.0, 105.8),
        (105.5, 107.0, 105.0),  # idx 57: Low X = 105
        (108.0, 109.5, 106.5),
        (112.0, 114.0, 110.0),
    ]
    # Rally to B (HH=130) at bar 62, followed by confirmation and 0.618-0.786 pullback rebound
    swing_b = [
        (120.0, 122.0, 118.0),
        (125.0, 127.0, 123.0),
        (129.0, 130.0, 127.0),  # idx 62: High B = 130
        (121.0, 125.0, 119.0),  # idx 63: confirmation 1
        (116.0, 120.0, 114.0),  # idx 64: confirmation 2 (B confirmed)
        (111.5, 115.0, 111.0),  # idx 65: touches 0.618-0.786 [110.35, 120.45] without breaching 105
        (113.5, 114.5, 111.5),  # idx 66: bullish rebound close > prev_close and > EMA50
    ]

    for c, h, lo in swing_a + swing_x + swing_b:
        closes.append(c)
        highs.append(h)
        lows.append(lo)

    return closes, highs, lows


def test_v1_long_and_short_fib_1272_geometry() -> None:
    closes, highs, lows = build_long_hh_lh_hh_series()
    long_res = zigzag_fib.evaluate_long_signal_v1(closes, highs, lows, zigzag_period=2)

    assert long_res["signal"] == "long"
    assert long_res["version"] == "v1"
    assert long_res["pattern"] == "HH-LH-HH"
    assert "1.272" in long_res["fib_levels"]
    expected_sl = 100.0 - (130.0 - 100.0) * 0.272
    assert abs(long_res["stop_loss"] - expected_sl) < 1e-6
    assert long_res["take_profit"] > long_res["entry"] > long_res["stop_loss"]

    s_closes, s_highs, s_lows = build_short_ll_lh_ll_series()
    short_res = zigzag_fib.evaluate_short_signal_v1(s_closes, s_highs, s_lows, zigzag_period=2)

    assert short_res["signal"] == "short"
    assert short_res["version"] == "v1"
    assert short_res["pattern"] == "LL-LH-LL"
    expected_short_sl = 120.0 + (120.0 - 90.0) * 0.272
    assert abs(short_res["stop_loss"] - expected_short_sl) < 1e-6
    assert short_res["stop_loss"] > short_res["entry"] > short_res["take_profit"]


def test_v2_alternating_zigzag_and_signal_generation() -> None:
    candles = backtester.generate_synthetic_bybit_candles(count=220, seed=7)
    _, highs, lows, closes, _, _ = zigzag_fib.normalize_candles(candles)
    pivots = zigzag_fib.detect_alternating_zigzag(closes, highs, lows, period=5)
    assert len(pivots) >= 4
    for prev, curr in zip(pivots, pivots[1:], strict=False):
        assert prev["type"] != curr["type"], "Alternating ZigZag must strictly alternate high <-> low"
        assert curr["index"] <= len(closes) - 1 - 5

    v2_c, v2_h, v2_l = build_v2_long_series()
    sig = zigzag_fib.evaluate_signals(v2_c, v2_h, v2_l, zigzag_period=2, strategy_version="v2")
    assert sig["signal"] == "long"
    assert sig["version"] == "v2"
    assert sig["take_profit"] > sig["entry"] > sig["stop_loss"]
    assert sig["risk_reward"] >= 1.5


def test_newest_swing_priority() -> None:
    c1, h1, l1 = build_long_hh_lh_hh_series(a_price=120.0, x_price=100.0, b_price=130.0, trailing_close=126.0)
    c2, h2, l2 = build_long_hh_lh_hh_series(a_price=145.0, x_price=125.0, b_price=160.0, trailing_close=156.0)
    bridge_c = [125.0, 124.0, 123.0]
    bridge_h = [126.0, 125.0, 124.0]
    bridge_l = [124.0, 123.0, 122.0]

    res = zigzag_fib.evaluate_long_signal_v1(
        c1 + bridge_c + c2,
        h1 + bridge_h + h2,
        l1 + bridge_l + l2,
        zigzag_period=2,
    )
    assert res["signal"] == "long"
    assert res["b"]["index"] >= len(c1) + len(bridge_c)
    assert res["b"]["price"] == 160.0


def test_backtester_causal_prefix_invariance_and_sl_before_tp() -> None:
    long_c, long_h, long_l = build_long_hh_lh_hh_series(trailing_close=126.0)
    extra_c = [128.0, 131.0, 135.0, 140.0, 145.0]
    extra_h = [129.0, 132.0, 136.0, 142.0, 146.0]
    extra_l = [127.0, 130.0, 134.0, 139.0, 144.0]

    short_c, short_h, short_l = build_short_ll_lh_ll_series(trailing_close=94.0)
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

    full_res = backtester.run_zigzag_fib_backtest(candles, zigzag_period=2, strategy_version="v1")
    assert full_res["total_trades"] >= 1
    for trade in full_res["trades"]:
        assert trade["entry_bar"] >= trade["pivot_b_idx"] + 2

    first_trade = full_res["trades"][0]
    cutoff = first_trade["exit_bar"] + 2
    prefix_res = backtester.run_zigzag_fib_backtest(candles[:cutoff], zigzag_period=2, strategy_version="v1")
    assert prefix_res["total_trades"] >= 1
    assert prefix_res["trades"][0] == first_trade

    # Intrabar SL-before-TP conservative tie-break
    tie_c, tie_h, tie_l = build_long_hh_lh_hh_series(trailing_close=126.0)
    tie_candles = [
        {
            "timestamp": 1_700_000_000_000 + i * 900_000,
            "open": tie_c[i],
            "high": tie_h[i],
            "low": tie_l[i],
            "close": tie_c[i],
            "volume": 100_000.0,
        }
        for i in range(len(tie_c))
    ]
    tie_candles[21]["low"] = 50.0
    tie_candles[21]["high"] = 250.0
    tie_res = backtester.run_zigzag_fib_backtest(
        tie_candles,
        zigzag_period=2,
        strategy_version="v1",
        allow_short=False,
    )
    assert tie_res["total_trades"] >= 1
    assert tie_res["trades"][0]["exit_bar"] == 21
    assert tie_res["trades"][0]["exit_reason"] == "stop_loss"


def test_backtester_fee_slippage_and_trailing_stop() -> None:
    candles = backtester.generate_synthetic_bybit_candles(count=450, seed=42)
    zero_friction = backtester.run_zigzag_fib_backtest(
        candles,
        zigzag_period=5,
        fee_bps=0.0,
        slippage_bps=0.0,
        strategy_version="v2",
        trailing_stop=False,
    )
    with_friction = backtester.run_zigzag_fib_backtest(
        candles,
        zigzag_period=5,
        fee_bps=10.0,
        slippage_bps=5.0,
        strategy_version="v2",
        trailing_stop=False,
    )
    with_trailing = backtester.run_zigzag_fib_backtest(
        candles,
        zigzag_period=5,
        fee_bps=5.5,
        slippage_bps=2.0,
        strategy_version="v2",
        trailing_stop=True,
    )

    assert zero_friction["total_fees"] == 0.0
    if zero_friction["total_trades"] > 0:
        assert with_friction["total_fees"] > 0.0
    assert len(with_trailing["equity_curve"]) == 450


def test_mtf_causal_alignment_has_zero_future_leakage() -> None:
    ltf_candles = backtester.generate_synthetic_bybit_candles(count=400, seed=11, interval_seconds=900)
    htf_candles = backtester.resample_ohlcv_candles(ltf_candles, group_size=4)
    ltf_ts = [bar["timestamp"] for bar in ltf_candles]

    base_aligned = mtf_confluence.align_htf_biases_for_ltf(
        ltf_timestamps=ltf_ts,
        htf_candles=htf_candles,
        ltf_interval_ms=900_000,
        htf_interval_ms=3_600_000,
        zigzag_period=4,
    )
    assert len(base_aligned) == len(ltf_ts)

    # Perturb the second half of HTF candles aggressively; earlier LTF bars must remain identical
    perturbed_htf = [dict(bar) for bar in htf_candles]
    split_htf = len(perturbed_htf) // 2
    for idx in range(split_htf, len(perturbed_htf)):
        perturbed_htf[idx]["high"] *= 1.8
        perturbed_htf[idx]["low"] *= 0.6
        perturbed_htf[idx]["close"] *= 1.5

    perturbed_aligned = mtf_confluence.align_htf_biases_for_ltf(
        ltf_timestamps=ltf_ts,
        htf_candles=perturbed_htf,
        ltf_interval_ms=900_000,
        htf_interval_ms=3_600_000,
        zigzag_period=4,
    )

    cutoff_ltf_idx = split_htf * 4 - 4
    assert base_aligned[:cutoff_ltf_idx] == perturbed_aligned[:cutoff_ltf_idx]
    assert mtf_confluence.passes_mtf_filter("LONG", "BULLISH") is True
    assert mtf_confluence.passes_mtf_filter("LONG", "BEARISH") is False
    assert mtf_confluence.passes_mtf_filter("SHORT", "NEUTRAL", allow_neutral=False) is False
    assert mtf_confluence.passes_mtf_filter("SHORT", "NEUTRAL", allow_neutral=True) is True


def test_walk_forward_suite_matrix_and_chronological_folds() -> None:
    candles = backtester.generate_synthetic_bybit_candles(count=560, seed=21, interval_seconds=900)
    suite = walk_forward.run_walk_forward_suite(
        candles=candles,
        zigzag_periods=(5, 8, 10),
        fee_bps_grid=(2.0, 5.5),
        n_splits=3,
        in_sample_ratio=0.7,
        strategy_version="v2",
        mtf_enabled=True,
        trailing_stop=True,
    )

    matrix = suite["sensitivity_matrix"]
    assert len(matrix["cells"]) == 6
    assert suite["recommended_zigzag_period"] in (5, 8, 10)
    assert "plateau_summary" in matrix

    wf = suite["walk_forward"]
    folds = wf["folds"]
    assert len(folds) == 3
    for prev_fold, curr_fold in zip(folds, folds[1:], strict=False):
        assert prev_fold["oos_range"][1] <= curr_fold["oos_range"][0]
        assert curr_fold["is_range"][1] == curr_fold["oos_range"][0]
    assert isinstance(suite["stability_ratio"], float)
    assert "total_return_pct" in suite["oos_summary"]


def test_v3_regime_adx_causal_alignment_and_signals() -> None:
    ltf_candles = backtester.generate_synthetic_bybit_candles(count=960, seed=19, interval_seconds=900)
    macro_candles = backtester.resample_ohlcv_candles(ltf_candles, group_size=16)  # 4h bars
    ltf_ts = [bar["timestamp"] for bar in ltf_candles]

    base_regimes = regime.align_macro_regimes_for_ltf(
        ltf_timestamps=ltf_ts,
        macro_candles=macro_candles,
        ltf_interval_ms=900_000,
        macro_interval_ms=14_400_000,
        adx_period=14,
        adx_min=18.0,
    )
    assert len(base_regimes) == len(ltf_ts)
    assert base_regimes[0]["warmup"] is True
    assert base_regimes[0]["regime"] == "CHOP_NEUTRAL"

    perturbed_macro = [dict(bar) for bar in macro_candles]
    split_macro = len(perturbed_macro) // 2
    for idx in range(split_macro, len(perturbed_macro)):
        perturbed_macro[idx]["high"] *= 2.2
        perturbed_macro[idx]["low"] *= 0.4
        perturbed_macro[idx]["close"] *= 1.8

    perturbed_regimes = regime.align_macro_regimes_for_ltf(
        ltf_timestamps=ltf_ts,
        macro_candles=perturbed_macro,
        ltf_interval_ms=900_000,
        macro_interval_ms=14_400_000,
        adx_period=14,
        adx_min=18.0,
    )
    cutoff_ltf = split_macro * 16 - 16
    assert base_regimes[:cutoff_ltf] == perturbed_regimes[:cutoff_ltf]

    assert regime.passes_regime_gate("LONG", {"regime": "BULLISH_TREND", "adx": 24.0}, min_adx=18.0) is True
    assert regime.passes_regime_gate("LONG", {"regime": "BEARISH_TREND", "adx": 24.0}, min_adx=18.0) is False
    assert regime.passes_regime_gate("SHORT", {"regime": "CHOP_NEUTRAL", "adx": 25.0}, min_adx=18.0) is False
    assert regime.passes_regime_gate("LONG", {"regime": "BULLISH_TREND", "adx": 14.0}, min_adx=18.0) is False

    # Construct a trending 4h regime directly
    bull_closes = [100.0 + i * 1.4 for i in range(65)]
    bull_highs = [c + 1.2 for c in bull_closes]
    bull_lows = [c - 0.8 for c in bull_closes]
    bull_state = regime.compute_macro_4h_regime(bull_closes, bull_highs, bull_lows, adx_min=18.0)
    assert bull_state["regime"] == "BULLISH_TREND"
    assert bull_state["adx"] >= 18.0

    v3_c, v3_h, v3_l = build_v2_long_series()
    sig_ok = zigzag_fib.evaluate_signals(
        v3_c,
        v3_h,
        v3_l,
        zigzag_period=2,
        strategy_version="v3",
        min_adx=5.0,
        trailing_entry_offset_pct=0.003,
    )
    assert sig_ok["signal"] == "long"
    assert sig_ok["version"] == "v3"
    assert sig_ok["delayed_entry_trigger"] > sig_ok["entry"]
    assert sig_ok["adx14"] >= 5.0

    sig_blocked = zigzag_fib.evaluate_signals(
        v3_c,
        v3_h,
        v3_l,
        zigzag_period=2,
        strategy_version="v3",
        min_adx=99.0,
    )
    assert sig_blocked["signal"] == "none"


def test_v3_backtester_delayed_entry_chandelier_and_finetune_grid() -> None:
    candles = backtester.generate_synthetic_bybit_candles(count=480, seed=42)
    bt_v3 = backtester.run_zigzag_fib_backtest(
        candles=candles,
        zigzag_period=5,
        strategy_version="v3",
        mtf_enabled=True,
        trailing_stop=True,
        adx_min=12.0,
    )
    assert bt_v3["strategy_version"] == "v3"
    assert bt_v3["breakeven_r"] == 1.5
    assert bt_v3["chandelier_atr_mult"] == 3.2
    assert bt_v3["delayed_entry"] is True
    assert bt_v3["macro_regime_enabled"] is True
    assert len(bt_v3["equity_curve"]) == 480

    grid = walk_forward.run_v3_finetune_grid(
        candles=candles[:260],
        zigzag_period=5,
        chandelier_atr_mults=(2.5, 3.0, 3.2, 3.8),
        breakeven_rs=(1.2, 1.5, 1.8),
        trailing_entry_offsets=(0.002, 0.003, 0.005),
        adx_mins=(18.0,),
    )
    assert grid["strategy_version"] == "v3"
    assert grid["total_combinations"] == 36
    assert len(grid["cells"]) == 36
    assert "chandelier_atr_mult" in grid["recommended_params"]
    assert "breakeven_r" in grid["recommended_params"]
    assert "trailing_entry_offset_pct" in grid["recommended_params"]
