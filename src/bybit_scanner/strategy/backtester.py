"""Causal non-repainting O(N * W) sliding-window backtester for ZigZag-Fibonacci v1/v2/v3 + MTF/Regime."""

from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .mtf_confluence import align_htf_biases_for_ltf, passes_mtf_filter
from .regime import align_macro_regimes_for_ltf, compute_adx, passes_regime_gate
from .v3_profiles import SymbolV3Profile, resolve_symbol_v3_profile
from .zigzag_fib import (
    compute_atr,
    compute_ema,
    evaluate_long_signal_v1,
    evaluate_long_signal_v2,
    evaluate_long_signal_v3,
    evaluate_short_signal_v1,
    evaluate_short_signal_v2,
    evaluate_short_signal_v3,
    normalize_candles,
)


def generate_synthetic_bybit_candles(
    count: int = 300,
    start_price: float = 100.0,
    volatility: float = 0.012,
    seed: int = 42,
    interval_seconds: int = 900,
    start_timestamp: int = 1_700_000_000_000,
) -> List[Dict[str, Any]]:
    """Generate deterministic synthetic OHLCV candles in chronological order."""
    if count <= 0:
        return []

    rng = random.Random(seed)  # nosec B311
    candles: List[Dict[str, Any]] = []
    price = float(start_price)

    for idx in range(count):
        wave = 0.018 * math.sin(idx / 7.5) + 0.010 * math.cos(idx / 17.0)
        shock = rng.uniform(-volatility, volatility)
        open_price = price
        close_price = max(0.01, open_price * (1.0 + wave + shock))
        wick_up = abs(rng.uniform(0.001, volatility * 0.9))
        wick_down = abs(rng.uniform(0.001, volatility * 0.9))
        high_price = max(open_price, close_price) * (1.0 + wick_up)
        low_price = max(0.005, min(open_price, close_price) * (1.0 - wick_down))
        volume = round(rng.uniform(50_000.0, 500_000.0), 2)

        candles.append(
            {
                "timestamp": start_timestamp + idx * interval_seconds * 1000,
                "open": round(open_price, 6),
                "high": round(high_price, 6),
                "low": round(low_price, 6),
                "close": round(close_price, 6),
                "volume": volume,
            }
        )
        price = close_price

    return candles


def resample_ohlcv_candles(candles: Any, group_size: int = 4) -> List[Dict[str, Any]]:
    """Resample chronological LTF OHLCV candles into complete HTF candles of `group_size` bars."""
    if group_size <= 0:
        raise ValueError("group_size must be positive")

    opens, highs, lows, closes, volumes, timestamps = normalize_candles(candles)
    n = len(closes)
    usable = n - (n % group_size)
    if usable <= 0:
        return []

    resampled: List[Dict[str, Any]] = []
    for i in range(0, usable, group_size):
        end = i + group_size
        resampled.append(
            {
                "timestamp": timestamps[i],
                "open": opens[i],
                "high": max(highs[i:end]),
                "low": min(lows[i:end]),
                "close": closes[end - 1],
                "volume": round(sum(volumes[i:end]), 6),
            }
        )
    return resampled


def _precompute_local_extrema(
    highs: Sequence[float],
    lows: Sequence[float],
    period: int,
) -> Tuple[List[bool], List[bool]]:
    """Precompute strict local high/low flags; entry i only inspects [i - period, i + period]."""
    n = len(highs)
    is_high_arr = [False] * n
    is_low_arr = [False] * n
    if period <= 0 or n < period * 2 + 1:
        return is_high_arr, is_low_arr

    for i in range(period, n - period):
        hi_i = highs[i]
        is_hi = True
        for j in range(i - period, i + period + 1):
            if j != i and highs[j] >= hi_i:
                is_hi = False
                break
        is_high_arr[i] = is_hi

        lo_i = lows[i]
        is_lo = True
        for j in range(i - period, i + period + 1):
            if j != i and lows[j] <= lo_i:
                is_lo = False
                break
        is_low_arr[i] = is_lo

    return is_high_arr, is_low_arr


def _build_window_alternating_pivots(
    highs: Sequence[float],
    lows: Sequence[float],
    is_high_arr: Sequence[bool],
    is_low_arr: Sequence[bool],
    win_start: int,
    t: int,
    period: int,
) -> List[Dict[str, Any]]:
    """Reconstruct exact alternating ZigZag pivots for window [win_start : t + 1] with local indices."""
    start_i = win_start + period
    end_i = t - period
    if end_i < start_i:
        return []

    raw_pivots: List[Dict[str, Any]] = []
    for i in range(start_i, end_i + 1):
        is_hi = is_high_arr[i]
        is_lo = is_low_arr[i]
        if not is_hi and not is_lo:
            continue

        if is_hi and is_lo:
            if raw_pivots and raw_pivots[-1]["type"] == "high":
                is_hi = False
            else:
                is_lo = False

        local_idx = i - win_start
        if is_hi:
            price = float(highs[i])
            if not raw_pivots or raw_pivots[-1]["type"] == "low":
                raw_pivots.append({"index": local_idx, "price": price, "type": "high"})
            elif price > raw_pivots[-1]["price"]:
                raw_pivots[-1] = {"index": local_idx, "price": price, "type": "high"}
        elif is_lo:
            price = float(lows[i])
            if not raw_pivots or raw_pivots[-1]["type"] == "high":
                raw_pivots.append({"index": local_idx, "price": price, "type": "low"})
            elif price < raw_pivots[-1]["price"]:
                raw_pivots[-1] = {"index": local_idx, "price": price, "type": "low"}

    last_high: Optional[float] = None
    last_low: Optional[float] = None
    for pivot in raw_pivots:
        price = pivot["price"]
        if pivot["type"] == "high":
            pivot["label"] = "HH" if (last_high is None or price > last_high) else "LH"
            last_high = price
        else:
            pivot["label"] = "LL" if (last_low is None or price < last_low) else "HL"
            last_low = price

    return raw_pivots


def _build_window_v1_pivots(
    highs: Sequence[float],
    lows: Sequence[float],
    is_high_arr: Sequence[bool],
    is_low_arr: Sequence[bool],
    win_start: int,
    t: int,
    period: int,
) -> List[Dict[str, Any]]:
    """Reconstruct exact v1 ZigZag pivots for window [win_start : t + 1] with local indices."""
    start_i = win_start + period
    end_i = t - period
    if end_i < start_i:
        return []

    pivots: List[Dict[str, Any]] = []
    max_prev_high: Optional[float] = None
    min_prev_low: Optional[float] = None
    for i in range(start_i, end_i + 1):
        if is_high_arr[i]:
            hi_i = float(highs[i])
            if max_prev_high is None or hi_i > max_prev_high:
                label = "HH"
                max_prev_high = hi_i
            else:
                label = "LH"
                if min_prev_low is None or hi_i < min_prev_low:
                    min_prev_low = hi_i
            pivots.append({"index": i - win_start, "price": hi_i, "type": "high", "label": label})
        elif is_low_arr[i]:
            lo_i = float(lows[i])
            if min_prev_low is None or lo_i < min_prev_low:
                label = "LL"
                min_prev_low = lo_i
            else:
                label = "HL"
                if max_prev_high is None or lo_i > max_prev_high:
                    max_prev_high = lo_i
            pivots.append({"index": i - win_start, "price": lo_i, "type": "low", "label": label})
    return pivots


def _compute_max_drawdown_pct(equity_curve: Sequence[float]) -> float:
    """Compute peak-to-trough maximum drawdown percentage."""
    if not equity_curve:
        return 0.0
    peak = equity_curve[0]
    max_dd = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        if peak > 0:
            dd = ((peak - eq) / peak) * 100.0
            if dd > max_dd:
                max_dd = dd
    return round(max_dd, 4)


def _compute_sharpe(returns: Sequence[float]) -> float:
    """Compute per-trade Sharpe-like ratio safely."""
    if len(returns) < 2:
        return 0.0
    mean_r = sum(returns) / len(returns)
    variance = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
    std_r = math.sqrt(variance)
    if std_r <= 1e-12:
        return 0.0
    return round((mean_r / std_r) * math.sqrt(len(returns)), 4)


def summarize_trades_and_equity(
    initial_capital: float,
    final_equity: float,
    total_fees: float,
    trades: Sequence[Dict[str, Any]],
    equity_curve: Sequence[float],
) -> Dict[str, Any]:
    """Compute standardized backtest summary metrics from trades and equity curve."""
    total_trades = len(trades)
    winning_trades = sum(1 for tr in trades if tr["net_pnl"] > 0)
    losing_trades = sum(1 for tr in trades if tr["net_pnl"] <= 0)
    win_rate_pct = round((winning_trades / total_trades) * 100.0, 2) if total_trades > 0 else 0.0
    total_return_pct = (
        round(((final_equity - initial_capital) / initial_capital) * 100.0, 4) if initial_capital > 0 else 0.0
    )

    gross_profit = sum(tr["net_pnl"] for tr in trades if tr["net_pnl"] > 0)
    gross_loss = abs(sum(tr["net_pnl"] for tr in trades if tr["net_pnl"] < 0))
    if gross_loss > 0:
        profit_factor = round(gross_profit / gross_loss, 4)
    elif gross_profit > 0:
        profit_factor = 999.0
    else:
        profit_factor = 0.0

    trade_returns = [tr["pnl_pct"] / 100.0 for tr in trades]

    return {
        "initial_capital": round(float(initial_capital), 6),
        "final_equity": round(float(final_equity), 6),
        "total_return_pct": total_return_pct,
        "total_trades": total_trades,
        "winning_trades": winning_trades,
        "losing_trades": losing_trades,
        "win_rate_pct": win_rate_pct,
        "max_drawdown_pct": _compute_max_drawdown_pct(equity_curve),
        "profit_factor": profit_factor,
        "sharpe_ratio": _compute_sharpe(trade_returns),
        "total_fees": round(float(total_fees), 6),
    }


def run_zigzag_fib_backtest(
    candles: Any,
    zigzag_period: int = 10,
    initial_capital: float = 10_000.0,
    position_size_pct: float = 1.0,
    fee_bps: float = 5.5,
    slippage_bps: float = 2.0,
    allow_long: bool = True,
    allow_short: bool = True,
    max_bars_in_trade: Optional[int] = None,
    strategy_version: str = "v3",
    mtf_enabled: bool = False,
    htf_candles: Any = None,
    ltf_interval_ms: int = 900_000,
    htf_interval_ms: int = 3_600_000,
    htf_zigzag_period: int = 8,
    allow_neutral_htf: bool = False,
    trailing_stop: bool = True,
    max_setup_age_bars: int = 40,
    lookback_window: Optional[int] = None,
    breakeven_r: Optional[float] = None,
    chandelier_atr_mult: Optional[float] = None,
    delayed_entry: Optional[bool] = None,
    trailing_entry_offset_pct: Optional[float] = None,
    entry_delay_bars: int = 3,
    macro_regime_enabled: Optional[bool] = None,
    macro_candles: Optional[Any] = None,
    macro_interval_ms: int = 14_400_000,
    adx_min: float = 18.0,
    min_atr_pct: float = 0.0015,
    max_atr_pct: float = 0.08,
    symbol: Optional[str] = None,
    use_symbol_profile: bool = False,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run a fast O(N * W) causal, non-repainting ZigZag-Fibonacci backtest.

    Guarantees:
    - Bounded lookback window max(260, zigzag_period * 12) ending at bar t.
    - Pivot b_idx is strictly confirmed at t >= b_idx + zigzag_period.
    - Causal MTF and 4H macro regime alignment (zero future HTF/macro leakage).
    - Conservative intrabar ordering: stop_loss checked before take_profit.
    - Trailing stop (when True): +breakeven_r lock + chandelier_atr_mult * ATR14 ratchet
      updated only after bar t's exit check so it governs bar t + 1 causally.
    - Delayed trailing entry (when enabled): pending confirmation trigger with invalidation
      and ratcheting over up to `entry_delay_bars` bars.
    """
    if zigzag_period <= 0:
        raise ValueError("zigzag_period must be positive")
    if initial_capital <= 0:
        raise ValueError("initial_capital must be positive")
    version = strategy_version.lower().strip()
    if version not in ("v1", "v2", "v3"):
        raise ValueError(f"Unsupported strategy_version: {strategy_version!r}")

    resolved_profile: Optional[SymbolV3Profile] = None
    if use_symbol_profile and version == "v3":
        resolved_profile = resolve_symbol_v3_profile(symbol or "DEFAULT", db_path=db_path)

    eff_breakeven_r = (
        float(breakeven_r)
        if breakeven_r is not None
        else (
            float(resolved_profile.breakeven_r)
            if resolved_profile is not None
            else (1.5 if version == "v3" else 1.0)
        )
    )
    eff_chandelier_mult = (
        float(chandelier_atr_mult)
        if chandelier_atr_mult is not None
        else (
            float(resolved_profile.chandelier_atr_mult)
            if resolved_profile is not None
            else (3.2 if version == "v3" else 2.2)
        )
    )
    eff_delayed_entry = bool(delayed_entry) if delayed_entry is not None else (version == "v3")
    eff_macro_regime_enabled = bool(macro_regime_enabled) if macro_regime_enabled is not None else (version == "v3")
    eff_delay_bars = max(1, int(entry_delay_bars))
    raw_offset = (
        trailing_entry_offset_pct
        if trailing_entry_offset_pct is not None
        else (
            resolved_profile.trailing_entry_offset_pct
            if resolved_profile is not None
            else 0.003
        )
    )
    eff_offset_pct = max(0.0, float(raw_offset))

    opens, highs, lows, closes, _, timestamps = normalize_candles(candles)
    n_bars = len(closes)
    if n_bars == 0:
        empty_summary = summarize_trades_and_equity(initial_capital, initial_capital, 0.0, [], [])
        empty_summary.update(
            {
                "trades": [],
                "equity_curve": [],
                "strategy_version": version,
                "mtf_enabled": bool(mtf_enabled),
                "macro_regime_enabled": eff_macro_regime_enabled,
                "delayed_entry": eff_delayed_entry,
                "breakeven_r": eff_breakeven_r,
                "chandelier_atr_mult": eff_chandelier_mult,
                "trailing_entry_offset_pct": eff_offset_pct,
                "entry_delay_bars": eff_delay_bars,
                "adx_min": float(adx_min),
                "trailing_stop": bool(trailing_stop),
                "zigzag_period": int(zigzag_period),
                "fee_bps": float(fee_bps),
                "slippage_bps": float(slippage_bps),
                "use_symbol_profile": bool(use_symbol_profile),
            }
        )
        if resolved_profile is not None:
            empty_summary["v3_profile"] = resolved_profile.to_dict()
        return empty_summary

    window_size = int(lookback_window) if lookback_window is not None else max(260, zigzag_period * 12)
    fee_rate = max(0.0, float(fee_bps)) / 10_000.0
    slippage_rate = max(0.0, float(slippage_bps)) / 10_000.0
    size_fraction = max(0.01, min(float(position_size_pct), 1.0))

    atr14_all = compute_atr(highs, lows, closes, period=14)
    ema50_all = compute_ema(closes, 50) if version in ("v2", "v3") else []
    adx14_all = compute_adx(highs, lows, closes, period=14)["adx"] if version == "v3" else []
    is_high_arr, is_low_arr = _precompute_local_extrema(highs, lows, zigzag_period)

    htf_biases: Optional[List[str]] = None
    if mtf_enabled:
        effective_htf = htf_candles
        if effective_htf is None:
            ratio = max(1, int(htf_interval_ms) // max(1, int(ltf_interval_ms)))
            effective_htf = resample_ohlcv_candles(
                {
                    "timestamp": timestamps,
                    "open": opens,
                    "high": highs,
                    "low": lows,
                    "close": closes,
                },
                group_size=ratio,
            )
        htf_biases = align_htf_biases_for_ltf(
            ltf_timestamps=timestamps,
            htf_candles=effective_htf,
            ltf_interval_ms=ltf_interval_ms,
            htf_interval_ms=htf_interval_ms,
            zigzag_period=htf_zigzag_period,
        )

    macro_regimes: Optional[List[Dict[str, Any]]] = None
    if eff_macro_regime_enabled:
        effective_macro = macro_candles
        if effective_macro is None:
            macro_ratio = max(1, int(macro_interval_ms) // max(1, int(ltf_interval_ms)))
            effective_macro = resample_ohlcv_candles(
                {
                    "timestamp": timestamps,
                    "open": opens,
                    "high": highs,
                    "low": lows,
                    "close": closes,
                },
                group_size=macro_ratio,
            )
        macro_regimes = align_macro_regimes_for_ltf(
            ltf_timestamps=timestamps,
            macro_candles=effective_macro,
            ltf_interval_ms=ltf_interval_ms,
            macro_interval_ms=macro_interval_ms,
            adx_period=14,
            adx_min=adx_min,
        )

    equity = float(initial_capital)
    total_fees = 0.0
    trades: List[Dict[str, Any]] = []
    equity_curve: List[float] = []
    traded_swings: set[Tuple[str, int]] = set()
    open_pos: Optional[Dict[str, Any]] = None
    pending_order: Optional[Dict[str, Any]] = None

    def _open_position(
        direction: str,
        pattern: str,
        entry_bar: int,
        pivot_b_idx: int,
        exec_entry: float,
        stop_loss: float,
        take_profit: float,
    ) -> Optional[Dict[str, Any]]:
        if exec_entry <= 0:
            return None
        notional = equity * size_fraction
        qty = notional / exec_entry
        if qty <= 0:
            return None
        entry_fee = notional * fee_rate
        initial_risk = max(
            1e-8,
            (exec_entry - stop_loss) if direction == "LONG" else (stop_loss - exec_entry),
        )
        return {
            "direction": direction,
            "pattern": pattern,
            "entry_bar": entry_bar,
            "entry_timestamp": timestamps[entry_bar],
            "pivot_b_idx": pivot_b_idx,
            "entry_price": exec_entry,
            "initial_stop_loss": stop_loss,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "initial_risk": initial_risk,
            "highest_high": highs[entry_bar],
            "lowest_low": lows[entry_bar],
            "qty": qty,
            "entry_fee": entry_fee,
        }

    def _process_pending_order(
        order: Dict[str, Any], bar_idx: int
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        if bar_idx > order["expires_bar"]:
            return None, None

        direction = order["direction"]
        stop_loss = float(order["stop_loss"])
        take_profit = float(order["take_profit"])
        trigger_price = float(order["trigger_price"])

        if direction == "LONG":
            if lows[bar_idx] <= stop_loss:
                return None, None
            if highs[bar_idx] >= trigger_price:
                raw_fill = max(opens[bar_idx], trigger_price)
                exec_entry = raw_fill * (1.0 + slippage_rate)
                risk = exec_entry - stop_loss
                reward = take_profit - exec_entry
                if exec_entry >= take_profit or risk <= 0.0 or (reward / risk) < 1.1:
                    return None, None
                pos = _open_position(
                    direction="LONG",
                    pattern=order["pattern"],
                    entry_bar=bar_idx,
                    pivot_b_idx=order["pivot_b_idx"],
                    exec_entry=exec_entry,
                    stop_loss=stop_loss,
                    take_profit=take_profit,
                )
                return pos, None
            order["trigger_price"] = min(trigger_price, closes[bar_idx] * (1.0 + eff_offset_pct))
        else:
            if highs[bar_idx] >= stop_loss:
                return None, None
            if lows[bar_idx] <= trigger_price:
                raw_fill = min(opens[bar_idx], trigger_price)
                exec_entry = raw_fill * (1.0 - slippage_rate)
                risk = stop_loss - exec_entry
                reward = exec_entry - take_profit
                if exec_entry <= take_profit or risk <= 0.0 or (reward / risk) < 1.1:
                    return None, None
                pos = _open_position(
                    direction="SHORT",
                    pattern=order["pattern"],
                    entry_bar=bar_idx,
                    pivot_b_idx=order["pivot_b_idx"],
                    exec_entry=exec_entry,
                    stop_loss=stop_loss,
                    take_profit=take_profit,
                )
                return pos, None
            order["trigger_price"] = max(trigger_price, closes[bar_idx] * (1.0 - eff_offset_pct))

        if bar_idx >= order["expires_bar"]:
            return None, None
        return None, order

    def _close_position(pos: Dict[str, Any], raw_exit: float, exit_bar: int, exit_reason: str) -> None:
        nonlocal equity, total_fees
        direction = pos["direction"]
        if direction == "LONG":
            exec_exit = raw_exit * (1.0 - slippage_rate)
            gross_pnl = pos["qty"] * (exec_exit - pos["entry_price"])
        else:
            exec_exit = raw_exit * (1.0 + slippage_rate)
            gross_pnl = pos["qty"] * (pos["entry_price"] - exec_exit)

        exit_fee = pos["qty"] * exec_exit * fee_rate
        trade_fees = pos["entry_fee"] + exit_fee
        net_pnl = gross_pnl - trade_fees
        equity = max(0.0, equity + net_pnl)
        total_fees += trade_fees

        notional = pos["qty"] * pos["entry_price"]
        pnl_pct = (net_pnl / notional) * 100.0 if notional > 0 else 0.0

        trades.append(
            {
                "direction": direction,
                "pattern": pos["pattern"],
                "entry_bar": pos["entry_bar"],
                "exit_bar": exit_bar,
                "entry_timestamp": pos["entry_timestamp"],
                "exit_timestamp": timestamps[exit_bar],
                "pivot_b_idx": pos["pivot_b_idx"],
                "entry_price": round(pos["entry_price"], 6),
                "exit_price": round(exec_exit, 6),
                "stop_loss": round(pos["stop_loss"], 6),
                "take_profit": round(pos["take_profit"], 6),
                "qty": round(pos["qty"], 8),
                "fees": round(trade_fees, 6),
                "gross_pnl": round(gross_pnl, 6),
                "net_pnl": round(net_pnl, 6),
                "pnl_pct": round(pnl_pct, 4),
                "exit_reason": exit_reason,
            }
        )

    for t in range(n_bars):
        # 0. Process pending delayed-entry order on subsequent bars
        if pending_order is not None and open_pos is None and equity > 0 and t > pending_order["signal_bar"]:
            filled_pos, pending_order = _process_pending_order(pending_order, t)
            if filled_pos is not None:
                open_pos = filled_pos

        # 1. Conservative intrabar exit check (stop_loss always evaluated before take_profit)
        if open_pos is not None and t > open_pos["entry_bar"]:
            bars_held = t - open_pos["entry_bar"]
            if open_pos["direction"] == "LONG":
                if lows[t] <= open_pos["stop_loss"]:
                    reason = (
                        "trailing_stop"
                        if open_pos["stop_loss"] > open_pos["initial_stop_loss"]
                        else "stop_loss"
                    )
                    _close_position(open_pos, open_pos["stop_loss"], t, reason)
                    open_pos = None
                elif highs[t] >= open_pos["take_profit"]:
                    _close_position(open_pos, open_pos["take_profit"], t, "take_profit")
                    open_pos = None
                elif max_bars_in_trade is not None and bars_held >= max_bars_in_trade:
                    _close_position(open_pos, closes[t], t, "max_bars")
                    open_pos = None
            else:
                if highs[t] >= open_pos["stop_loss"]:
                    reason = (
                        "trailing_stop"
                        if open_pos["stop_loss"] < open_pos["initial_stop_loss"]
                        else "stop_loss"
                    )
                    _close_position(open_pos, open_pos["stop_loss"], t, reason)
                    open_pos = None
                elif lows[t] <= open_pos["take_profit"]:
                    _close_position(open_pos, open_pos["take_profit"], t, "take_profit")
                    open_pos = None
                elif max_bars_in_trade is not None and bars_held >= max_bars_in_trade:
                    _close_position(open_pos, closes[t], t, "max_bars")
                    open_pos = None

            # 1b. Update Chandelier ratchet stop after bar t exit evaluation (applies from bar t + 1)
            if open_pos is not None and trailing_stop:
                atr_val = atr14_all[t]
                if open_pos["direction"] == "LONG":
                    if highs[t] > open_pos["highest_high"]:
                        open_pos["highest_high"] = highs[t]
                    peak_r = (open_pos["highest_high"] - open_pos["entry_price"]) / open_pos["initial_risk"]
                    if peak_r >= eff_breakeven_r:
                        candidate = max(
                            open_pos["entry_price"],
                            open_pos["highest_high"] - eff_chandelier_mult * atr_val,
                        )
                        if candidate > open_pos["stop_loss"]:
                            open_pos["stop_loss"] = candidate
                else:
                    if lows[t] < open_pos["lowest_low"]:
                        open_pos["lowest_low"] = lows[t]
                    peak_r = (open_pos["entry_price"] - open_pos["lowest_low"]) / open_pos["initial_risk"]
                    if peak_r >= eff_breakeven_r:
                        candidate = min(
                            open_pos["entry_price"],
                            open_pos["lowest_low"] + eff_chandelier_mult * atr_val,
                        )
                        if candidate < open_pos["stop_loss"]:
                            open_pos["stop_loss"] = candidate

        # 2. Causal sliding-window signal evaluation on [win_start : t + 1]
        if open_pos is None and pending_order is None and equity > 0 and t >= zigzag_period * 2 and t < n_bars - 1:
            htf_bias = htf_biases[t] if htf_biases is not None else "NEUTRAL"
            mtf_long_ok = True if not mtf_enabled else passes_mtf_filter("LONG", htf_bias, allow_neutral_htf)
            mtf_short_ok = True if not mtf_enabled else passes_mtf_filter("SHORT", htf_bias, allow_neutral_htf)

            macro_info = macro_regimes[t] if macro_regimes is not None else {}
            macro_long_ok = (
                True if not eff_macro_regime_enabled else passes_regime_gate("LONG", macro_info, min_adx=adx_min)
            )
            macro_short_ok = (
                True if not eff_macro_regime_enabled else passes_regime_gate("SHORT", macro_info, min_adx=adx_min)
            )

            candidates: List[Dict[str, Any]] = []
            win_start = 0 if t + 1 <= window_size else t + 1 - window_size

            if version == "v1":
                eff_long_ok = allow_long and mtf_long_ok and macro_long_ok
                eff_short_ok = allow_short and mtf_short_ok and macro_short_ok
                if eff_long_ok or eff_short_ok:
                    v1_pivots = _build_window_v1_pivots(
                        highs=highs,
                        lows=lows,
                        is_high_arr=is_high_arr,
                        is_low_arr=is_low_arr,
                        win_start=win_start,
                        t=t,
                        period=zigzag_period,
                    )
                    if len(v1_pivots) >= 3:
                        c_slice = closes[win_start : t + 1]
                        h_slice = highs[win_start : t + 1]
                        l_slice = lows[win_start : t + 1]

                        if eff_long_ok:
                            long_sig = evaluate_long_signal_v1(
                                c_slice, h_slice, l_slice, zigzag_period, pivots=v1_pivots
                            )
                            if long_sig.get("signal") == "long":
                                global_b = win_start + int(long_sig["b"]["index"])
                                if ("LONG", global_b) not in traded_swings:
                                    long_sig["b"]["index"] = global_b
                                    candidates.append(long_sig)

                        if eff_short_ok:
                            short_sig = evaluate_short_signal_v1(
                                c_slice, h_slice, l_slice, zigzag_period, pivots=v1_pivots
                            )
                            if short_sig.get("signal") == "short":
                                global_b = win_start + int(short_sig["b"]["index"])
                                if ("SHORT", global_b) not in traded_swings:
                                    short_sig["b"]["index"] = global_b
                                    candidates.append(short_sig)
            else:
                if version == "v3":
                    atr_pct_t = (atr14_all[t] / closes[t]) if closes[t] > 0 else 0.0
                    quality_ok = (adx14_all[t] >= adx_min) and (min_atr_pct <= atr_pct_t <= max_atr_pct)
                else:
                    quality_ok = True

                can_long = (
                    allow_long
                    and mtf_long_ok
                    and macro_long_ok
                    and quality_ok
                    and closes[t] > closes[t - 1]
                    and closes[t] > ema50_all[t]
                )
                can_short = (
                    allow_short
                    and mtf_short_ok
                    and macro_short_ok
                    and quality_ok
                    and closes[t] < closes[t - 1]
                    and closes[t] < ema50_all[t]
                )

                if can_long or can_short:
                    pivots = _build_window_alternating_pivots(
                        highs=highs,
                        lows=lows,
                        is_high_arr=is_high_arr,
                        is_low_arr=is_low_arr,
                        win_start=win_start,
                        t=t,
                        period=zigzag_period,
                    )
                    if len(pivots) >= 3:
                        c_slice = closes[win_start : t + 1]
                        h_slice = highs[win_start : t + 1]
                        l_slice = lows[win_start : t + 1]

                        if can_long:
                            if version == "v3":
                                long_sig = evaluate_long_signal_v3(
                                    c_slice,
                                    h_slice,
                                    l_slice,
                                    zigzag_period=zigzag_period,
                                    max_setup_age_bars=max_setup_age_bars,
                                    min_adx=adx_min,
                                    min_atr_pct=min_atr_pct,
                                    max_atr_pct=max_atr_pct,
                                    trailing_entry_offset_pct=eff_offset_pct,
                                    ema50_value=ema50_all[t],
                                    atr14_value=atr14_all[t],
                                    adx14_value=adx14_all[t],
                                    pivots=pivots,
                                )
                            else:
                                long_sig = evaluate_long_signal_v2(
                                    c_slice,
                                    h_slice,
                                    l_slice,
                                    zigzag_period=zigzag_period,
                                    max_setup_age_bars=max_setup_age_bars,
                                    ema50_value=ema50_all[t],
                                    atr14_value=atr14_all[t],
                                    pivots=pivots,
                                )
                            if long_sig.get("signal") == "long":
                                global_b = win_start + int(long_sig["b"]["index"])
                                if ("LONG", global_b) not in traded_swings:
                                    long_sig["b"]["index"] = global_b
                                    candidates.append(long_sig)

                        if can_short:
                            if version == "v3":
                                short_sig = evaluate_short_signal_v3(
                                    c_slice,
                                    h_slice,
                                    l_slice,
                                    zigzag_period=zigzag_period,
                                    max_setup_age_bars=max_setup_age_bars,
                                    min_adx=adx_min,
                                    min_atr_pct=min_atr_pct,
                                    max_atr_pct=max_atr_pct,
                                    trailing_entry_offset_pct=eff_offset_pct,
                                    ema50_value=ema50_all[t],
                                    atr14_value=atr14_all[t],
                                    adx14_value=adx14_all[t],
                                    pivots=pivots,
                                )
                            else:
                                short_sig = evaluate_short_signal_v2(
                                    c_slice,
                                    h_slice,
                                    l_slice,
                                    zigzag_period=zigzag_period,
                                    max_setup_age_bars=max_setup_age_bars,
                                    ema50_value=ema50_all[t],
                                    atr14_value=atr14_all[t],
                                    pivots=pivots,
                                )
                            if short_sig.get("signal") == "short":
                                global_b = win_start + int(short_sig["b"]["index"])
                                if ("SHORT", global_b) not in traded_swings:
                                    short_sig["b"]["index"] = global_b
                                    candidates.append(short_sig)

            if candidates:
                candidates.sort(key=lambda item: int(item["b"]["index"]), reverse=True)
                chosen = candidates[0]
                direction = "LONG" if chosen["signal"] == "long" else "SHORT"
                b_idx = int(chosen["b"]["index"])

                if t >= b_idx + zigzag_period:
                    stop_loss = float(chosen["stop_loss"])
                    take_profit = float(chosen["take_profit"])
                    if eff_delayed_entry:
                        trigger_price = (
                            closes[t] * (1.0 + eff_offset_pct)
                            if direction == "LONG"
                            else closes[t] * (1.0 - eff_offset_pct)
                        )
                        traded_swings.add((direction, b_idx))
                        pending_order = {
                            "direction": direction,
                            "pattern": chosen.get("pattern", ""),
                            "signal_bar": t,
                            "expires_bar": t + eff_delay_bars,
                            "pivot_b_idx": b_idx,
                            "trigger_price": trigger_price,
                            "stop_loss": stop_loss,
                            "take_profit": take_profit,
                        }
                    else:
                        raw_entry = closes[t]
                        exec_entry = (
                            raw_entry * (1.0 + slippage_rate)
                            if direction == "LONG"
                            else raw_entry * (1.0 - slippage_rate)
                        )
                        new_pos = _open_position(
                            direction=direction,
                            pattern=chosen.get("pattern", ""),
                            entry_bar=t,
                            pivot_b_idx=b_idx,
                            exec_entry=exec_entry,
                            stop_loss=stop_loss,
                            take_profit=take_profit,
                        )
                        if new_pos is not None:
                            traded_swings.add((direction, b_idx))
                            open_pos = new_pos

        # 3. Record mark-to-market equity
        if open_pos is not None:
            unrealized = (
                open_pos["qty"] * (closes[t] - open_pos["entry_price"])
                if open_pos["direction"] == "LONG"
                else open_pos["qty"] * (open_pos["entry_price"] - closes[t])
            )
            equity_curve.append(round(max(0.0, equity + unrealized - open_pos["entry_fee"]), 6))
        else:
            equity_curve.append(round(equity, 6))

    if open_pos is not None:
        _close_position(open_pos, closes[-1], n_bars - 1, "end_of_data")
        equity_curve[-1] = round(equity, 6)

    result = summarize_trades_and_equity(initial_capital, equity, total_fees, trades, equity_curve)
    result.update(
        {
            "trades": trades,
            "equity_curve": equity_curve,
            "strategy_version": version,
            "mtf_enabled": bool(mtf_enabled),
            "macro_regime_enabled": eff_macro_regime_enabled,
            "delayed_entry": eff_delayed_entry,
            "breakeven_r": eff_breakeven_r,
            "chandelier_atr_mult": eff_chandelier_mult,
            "trailing_entry_offset_pct": eff_offset_pct,
            "entry_delay_bars": eff_delay_bars,
            "adx_min": float(adx_min),
            "trailing_stop": bool(trailing_stop),
            "zigzag_period": int(zigzag_period),
            "fee_bps": float(fee_bps),
            "slippage_bps": float(slippage_bps),
            "use_symbol_profile": bool(use_symbol_profile),
        }
    )
    if resolved_profile is not None:
        result["v3_profile"] = resolved_profile.to_dict()
    return result


run_backtest = run_zigzag_fib_backtest
