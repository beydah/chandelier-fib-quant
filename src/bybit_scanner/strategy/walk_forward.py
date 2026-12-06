"""Parameter sensitivity matrix and chronological walk-forward optimization (WFO) suite."""

from __future__ import annotations

from itertools import product
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .backtester import (
    resample_ohlcv_candles,
    run_zigzag_fib_backtest,
    summarize_trades_and_equity,
)
from .zigzag_fib import normalize_candles


def _to_candle_records(candles: Any) -> List[Dict[str, Any]]:
    """Convert any supported candles structure into canonical chronological OHLCV dicts."""
    opens, highs, lows, closes, volumes, timestamps = normalize_candles(candles)
    return [
        {
            "timestamp": timestamps[i],
            "open": opens[i],
            "high": highs[i],
            "low": lows[i],
            "close": closes[i],
            "volume": volumes[i],
        }
        for i in range(len(closes))
    ]


def _score_backtest(bt: Dict[str, Any]) -> Tuple[int, float, float, float]:
    """Rank backtest runs prioritizing active sample size and risk-adjusted return."""
    trades = int(bt.get("total_trades", 0))
    trade_tier = 2 if trades >= 2 else (1 if trades == 1 else 0)
    sharpe = float(bt.get("sharpe_ratio", 0.0))
    ret = float(bt.get("total_return_pct", 0.0))
    neg_dd = -float(bt.get("max_drawdown_pct", 0.0))
    return (trade_tier, sharpe, ret, neg_dd)


def run_parameter_sensitivity_matrix(
    candles: Any,
    zigzag_periods: Sequence[int] = (5, 8, 10, 13, 17, 21),
    fee_bps_grid: Sequence[float] = (2.0, 5.5, 10.0, 15.0),
    strategy_version: str = "v2",
    mtf_enabled: bool = True,
    htf_candles: Any = None,
    ltf_interval_ms: int = 900_000,
    htf_interval_ms: int = 3_600_000,
    htf_zigzag_period: int = 8,
    initial_capital: float = 10_000.0,
    position_size_pct: float = 1.0,
    slippage_bps: float = 2.0,
    allow_long: bool = True,
    allow_short: bool = True,
    trailing_stop: bool = True,
    max_bars_in_trade: Optional[int] = None,
    macro_regime_enabled: Optional[bool] = None,
    macro_candles: Optional[Any] = None,
    macro_interval_ms: int = 14_400_000,
    adx_min: float = 18.0,
    breakeven_r: Optional[float] = None,
    chandelier_atr_mult: Optional[float] = None,
    delayed_entry: Optional[bool] = None,
    trailing_entry_offset_pct: float = 0.003,
    entry_delay_bars: int = 3,
) -> Dict[str, Any]:
    """
    Evaluate a 2D grid over `zigzag_periods` x `fee_bps_grid` to locate stable parameter plateaus.

    Returns:
        {
            "cells": List[Dict[str, Any]],
            "best_cell": Dict[str, Any],
            "recommended_zigzag_period": int,
            "plateau_summary": Dict[str, Any],
        }
    """
    periods = sorted({int(p) for p in zigzag_periods})
    fees = sorted({float(f) for f in fee_bps_grid})
    if not periods:
        raise ValueError("zigzag_periods must not be empty")
    if not fees:
        raise ValueError("fee_bps_grid must not be empty")

    records = _to_candle_records(candles)
    effective_htf = htf_candles
    if mtf_enabled and effective_htf is None and records:
        ratio = max(1, int(htf_interval_ms) // max(1, int(ltf_interval_ms)))
        effective_htf = resample_ohlcv_candles(records, group_size=ratio)

    eff_macro_enabled = (
        bool(macro_regime_enabled)
        if macro_regime_enabled is not None
        else (strategy_version.lower().strip() == "v3")
    )
    effective_macro = macro_candles
    if eff_macro_enabled and effective_macro is None and records:
        macro_ratio = max(1, int(macro_interval_ms) // max(1, int(ltf_interval_ms)))
        effective_macro = resample_ohlcv_candles(records, group_size=macro_ratio)

    cells: List[Dict[str, Any]] = []
    by_period: Dict[int, List[Dict[str, Any]]] = {zp: [] for zp in periods}

    for zp in periods:
        for fee in fees:
            bt = run_zigzag_fib_backtest(
                candles=records,
                zigzag_period=zp,
                initial_capital=initial_capital,
                position_size_pct=position_size_pct,
                fee_bps=fee,
                slippage_bps=slippage_bps,
                allow_long=allow_long,
                allow_short=allow_short,
                max_bars_in_trade=max_bars_in_trade,
                strategy_version=strategy_version,
                mtf_enabled=mtf_enabled,
                htf_candles=effective_htf,
                ltf_interval_ms=ltf_interval_ms,
                htf_interval_ms=htf_interval_ms,
                htf_zigzag_period=htf_zigzag_period,
                trailing_stop=trailing_stop,
                breakeven_r=breakeven_r,
                chandelier_atr_mult=chandelier_atr_mult,
                delayed_entry=delayed_entry,
                trailing_entry_offset_pct=trailing_entry_offset_pct,
                entry_delay_bars=entry_delay_bars,
                macro_regime_enabled=macro_regime_enabled,
                macro_candles=effective_macro,
                macro_interval_ms=macro_interval_ms,
                adx_min=adx_min,
            )
            cell = {
                "zigzag_period": zp,
                "fee_bps": fee,
                "total_return_pct": bt["total_return_pct"],
                "sharpe_ratio": bt["sharpe_ratio"],
                "profit_factor": bt["profit_factor"],
                "max_drawdown_pct": bt["max_drawdown_pct"],
                "win_rate_pct": bt["win_rate_pct"],
                "total_trades": bt["total_trades"],
                "final_equity": bt["final_equity"],
                "total_fees": bt["total_fees"],
            }
            cells.append(cell)
            by_period[zp].append(cell)

    best_cell = max(
        cells,
        key=lambda c: (
            1 if c["total_trades"] >= 2 else 0,
            float(c["sharpe_ratio"]),
            float(c["total_return_pct"]),
            -float(c["max_drawdown_pct"]),
            -float(c["fee_bps"]),
        ),
    )

    period_stats: List[Dict[str, Any]] = []
    raw_scores: List[float] = []
    for zp in periods:
        p_cells = by_period[zp]
        n_cells = len(p_cells)
        mean_ret = sum(c["total_return_pct"] for c in p_cells) / n_cells
        mean_sharpe = sum(c["sharpe_ratio"] for c in p_cells) / n_cells
        mean_dd = sum(c["max_drawdown_pct"] for c in p_cells) / n_cells
        mean_trades = sum(c["total_trades"] for c in p_cells) / n_cells
        pos_cells = sum(1 for c in p_cells if c["total_return_pct"] > 0)
        trade_factor = 1.0 if mean_trades >= 2.0 else (0.25 if mean_trades > 0 else -1.0)
        raw_score = (mean_sharpe * 1.5 + mean_ret * 0.1 - mean_dd * 0.05) * (1.0 if trade_factor > 0 else 0.1)
        if mean_trades <= 0:
            raw_score = -1e6
        raw_scores.append(raw_score)
        period_stats.append(
            {
                "zigzag_period": zp,
                "mean_return_pct": round(mean_ret, 4),
                "mean_sharpe_ratio": round(mean_sharpe, 4),
                "mean_max_drawdown_pct": round(mean_dd, 4),
                "mean_trades": round(mean_trades, 2),
                "positive_fee_cells": pos_cells,
                "total_fee_cells": n_cells,
            }
        )

    # Neighbor-smoothed plateau scoring (0.25 / 0.50 / 0.25) avoids brittle spikes
    plateau_scores: List[Tuple[float, float, int]] = []
    for idx, zp in enumerate(periods):
        if len(periods) >= 3:
            left = raw_scores[idx - 1] if idx > 0 else raw_scores[idx]
            mid = raw_scores[idx]
            right = raw_scores[idx + 1] if idx < len(periods) - 1 else raw_scores[idx]
            smoothed = 0.25 * left + 0.50 * mid + 0.25 * right
        else:
            smoothed = raw_scores[idx]
        period_stats[idx]["plateau_score"] = round(smoothed, 4)
        plateau_scores.append((smoothed, raw_scores[idx], -abs(zp - 10)))

    best_idx = max(range(len(periods)), key=lambda i: plateau_scores[i])
    recommended_period = periods[best_idx]

    profitable_cells = sum(1 for c in cells if c["total_return_pct"] > 0)
    plateau_summary = {
        "best_plateau_period": recommended_period,
        "profitable_cells": profitable_cells,
        "total_cells": len(cells),
        "profitable_cell_ratio": round(profitable_cells / len(cells), 4),
        "by_zigzag_period": period_stats,
    }

    return {
        "strategy_version": strategy_version,
        "mtf_enabled": bool(mtf_enabled),
        "zigzag_periods": periods,
        "fee_bps_grid": fees,
        "cells": cells,
        "best_cell": best_cell,
        "recommended_zigzag_period": recommended_period,
        "plateau_summary": plateau_summary,
    }


def run_walk_forward_validation(
    candles: Any,
    n_splits: int = 4,
    in_sample_ratio: float = 0.7,
    zigzag_periods: Sequence[int] = (5, 8, 10, 13, 17, 21),
    strategy_version: str = "v2",
    mtf_enabled: bool = True,
    htf_candles: Any = None,
    ltf_interval_ms: int = 900_000,
    htf_interval_ms: int = 3_600_000,
    htf_zigzag_period: int = 8,
    initial_capital: float = 10_000.0,
    position_size_pct: float = 1.0,
    fee_bps: float = 5.5,
    slippage_bps: float = 2.0,
    allow_long: bool = True,
    allow_short: bool = True,
    trailing_stop: bool = True,
    max_bars_in_trade: Optional[int] = None,
    macro_regime_enabled: Optional[bool] = None,
    macro_candles: Optional[Any] = None,
    macro_interval_ms: int = 14_400_000,
    adx_min: float = 18.0,
    breakeven_r: Optional[float] = None,
    chandelier_atr_mult: Optional[float] = None,
    delayed_entry: Optional[bool] = None,
    trailing_entry_offset_pct: float = 0.003,
    entry_delay_bars: int = 3,
) -> Dict[str, Any]:
    """
    Run chronological rolling walk-forward optimization (IS parameter selection -> OOS test).

    Folds have non-overlapping, strictly chronological OOS segments stitched into a
    compounded `oos_equity_curve` alongside `oos_summary` and `stability_ratio`.
    """
    if n_splits < 1:
        raise ValueError("n_splits must be at least 1")
    if not (0.1 <= in_sample_ratio <= 0.95):
        raise ValueError("in_sample_ratio must be between 0.1 and 0.95")

    periods = sorted({int(p) for p in zigzag_periods})
    if not periods:
        raise ValueError("zigzag_periods must not be empty")

    records = _to_candle_records(candles)
    n_bars = len(records)
    if n_bars < n_splits + 2:
        raise ValueError("Insufficient candles for requested n_splits")

    ext_htf_records = _to_candle_records(htf_candles) if htf_candles is not None else None
    ratio = max(1, int(htf_interval_ms) // max(1, int(ltf_interval_ms)))
    eff_macro_enabled = (
        bool(macro_regime_enabled)
        if macro_regime_enabled is not None
        else (strategy_version.lower().strip() == "v3")
    )
    ext_macro_records = _to_candle_records(macro_candles) if macro_candles is not None else None
    macro_ratio = max(1, int(macro_interval_ms) // max(1, int(ltf_interval_ms)))

    denom = in_sample_ratio + n_splits * (1.0 - in_sample_ratio)
    unit = n_bars / denom
    is_len = max(1, int(round(unit * in_sample_ratio)))
    if is_len >= n_bars:
        is_len = max(1, int(n_bars * in_sample_ratio))
    oos_len = max(1, (n_bars - is_len) // n_splits)

    folds: List[Dict[str, Any]] = []
    oos_equity_curve: List[float] = []
    oos_trades: List[Dict[str, Any]] = []
    oos_total_fees = 0.0
    current_equity = float(initial_capital)

    is_sharpes: List[float] = []
    oos_sharpes: List[float] = []
    is_ret_per_bar: List[float] = []
    oos_ret_per_bar: List[float] = []

    for fold_idx in range(n_splits):
        oos_start = is_len + fold_idx * oos_len
        if oos_start >= n_bars:
            break
        oos_end = n_bars if fold_idx == n_splits - 1 else min(n_bars, oos_start + oos_len)
        is_start = max(0, oos_start - is_len)
        is_end = oos_start
        if is_end <= is_start or oos_end <= oos_start:
            break

        is_candles = records[is_start:is_end]
        oos_candles = records[oos_start:oos_end]

        is_end_ts = int(is_candles[-1]["timestamp"])
        oos_end_ts = int(oos_candles[-1]["timestamp"])

        is_htf: Any = None
        oos_htf: Any = None
        if mtf_enabled:
            if ext_htf_records is not None:
                is_htf = [
                    bar
                    for bar in ext_htf_records
                    if int(bar["timestamp"]) + htf_interval_ms <= is_end_ts + ltf_interval_ms
                ]
                oos_htf = [
                    bar
                    for bar in ext_htf_records
                    if int(bar["timestamp"]) + htf_interval_ms <= oos_end_ts + ltf_interval_ms
                ]
            else:
                is_htf = resample_ohlcv_candles(records[:is_end], group_size=ratio)
                oos_htf = resample_ohlcv_candles(records[:oos_end], group_size=ratio)

        is_macro: Any = None
        oos_macro: Any = None
        if eff_macro_enabled:
            if ext_macro_records is not None:
                is_macro = [
                    bar
                    for bar in ext_macro_records
                    if int(bar["timestamp"]) + macro_interval_ms <= is_end_ts + ltf_interval_ms
                ]
                oos_macro = [
                    bar
                    for bar in ext_macro_records
                    if int(bar["timestamp"]) + macro_interval_ms <= oos_end_ts + ltf_interval_ms
                ]
            else:
                is_macro = resample_ohlcv_candles(records[:is_end], group_size=macro_ratio)
                oos_macro = resample_ohlcv_candles(records[:oos_end], group_size=macro_ratio)

        best_is_bt: Optional[Dict[str, Any]] = None
        best_zp = periods[0]
        for zp in periods:
            cand_bt = run_zigzag_fib_backtest(
                candles=is_candles,
                zigzag_period=zp,
                initial_capital=initial_capital,
                position_size_pct=position_size_pct,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
                allow_long=allow_long,
                allow_short=allow_short,
                max_bars_in_trade=max_bars_in_trade,
                strategy_version=strategy_version,
                mtf_enabled=mtf_enabled,
                htf_candles=is_htf,
                ltf_interval_ms=ltf_interval_ms,
                htf_interval_ms=htf_interval_ms,
                htf_zigzag_period=htf_zigzag_period,
                trailing_stop=trailing_stop,
                breakeven_r=breakeven_r,
                chandelier_atr_mult=chandelier_atr_mult,
                delayed_entry=delayed_entry,
                trailing_entry_offset_pct=trailing_entry_offset_pct,
                entry_delay_bars=entry_delay_bars,
                macro_regime_enabled=macro_regime_enabled,
                macro_candles=is_macro,
                macro_interval_ms=macro_interval_ms,
                adx_min=adx_min,
            )
            if best_is_bt is None or _score_backtest(cand_bt) > _score_backtest(best_is_bt):
                best_is_bt = cand_bt
                best_zp = zp

        assert best_is_bt is not None
        fold_start_equity = max(1.0, current_equity) if current_equity > 0 else 1.0
        oos_bt = run_zigzag_fib_backtest(
            candles=oos_candles,
            zigzag_period=best_zp,
            initial_capital=fold_start_equity,
            position_size_pct=position_size_pct,
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            allow_long=allow_long,
            allow_short=allow_short,
            max_bars_in_trade=max_bars_in_trade,
            strategy_version=strategy_version,
            mtf_enabled=mtf_enabled,
            htf_candles=oos_htf,
            ltf_interval_ms=ltf_interval_ms,
            htf_interval_ms=htf_interval_ms,
            htf_zigzag_period=htf_zigzag_period,
            trailing_stop=trailing_stop,
            breakeven_r=breakeven_r,
            chandelier_atr_mult=chandelier_atr_mult,
            delayed_entry=delayed_entry,
            trailing_entry_offset_pct=trailing_entry_offset_pct,
            entry_delay_bars=entry_delay_bars,
            macro_regime_enabled=macro_regime_enabled,
            macro_candles=oos_macro,
            macro_interval_ms=macro_interval_ms,
            adx_min=adx_min,
        )

        current_equity = float(oos_bt["final_equity"])
        oos_total_fees += float(oos_bt["total_fees"])
        oos_equity_curve.extend(oos_bt["equity_curve"])
        for tr in oos_bt["trades"]:
            stitched_tr = dict(tr)
            stitched_tr["fold_index"] = fold_idx
            stitched_tr["entry_bar"] = oos_start + int(tr["entry_bar"])
            stitched_tr["exit_bar"] = oos_start + int(tr["exit_bar"])
            stitched_tr["pivot_b_idx"] = oos_start + int(tr["pivot_b_idx"])
            oos_trades.append(stitched_tr)

        is_sharpes.append(float(best_is_bt["sharpe_ratio"]))
        oos_sharpes.append(float(oos_bt["sharpe_ratio"]))
        is_ret_per_bar.append(float(best_is_bt["total_return_pct"]) / max(1, len(is_candles)))
        oos_ret_per_bar.append(float(oos_bt["total_return_pct"]) / max(1, len(oos_candles)))

        folds.append(
            {
                "fold_index": fold_idx,
                "is_range": [is_start, is_end],
                "oos_range": [oos_start, oos_end],
                "is_bars": len(is_candles),
                "oos_bars": len(oos_candles),
                "selected_zigzag_period": best_zp,
                "is_metrics": {
                    "total_return_pct": best_is_bt["total_return_pct"],
                    "sharpe_ratio": best_is_bt["sharpe_ratio"],
                    "max_drawdown_pct": best_is_bt["max_drawdown_pct"],
                    "profit_factor": best_is_bt["profit_factor"],
                    "win_rate_pct": best_is_bt["win_rate_pct"],
                    "total_trades": best_is_bt["total_trades"],
                },
                "oos_metrics": {
                    "total_return_pct": oos_bt["total_return_pct"],
                    "sharpe_ratio": oos_bt["sharpe_ratio"],
                    "max_drawdown_pct": oos_bt["max_drawdown_pct"],
                    "profit_factor": oos_bt["profit_factor"],
                    "win_rate_pct": oos_bt["win_rate_pct"],
                    "total_trades": oos_bt["total_trades"],
                },
            }
        )

    oos_summary = summarize_trades_and_equity(
        initial_capital=initial_capital,
        final_equity=current_equity,
        total_fees=oos_total_fees,
        trades=oos_trades,
        equity_curve=oos_equity_curve,
    )
    folds_positive = sum(1 for f in folds if f["oos_metrics"]["total_return_pct"] > 0)
    oos_summary["n_folds"] = len(folds)
    oos_summary["folds_positive_oos"] = folds_positive
    oos_summary["selected_zigzag_periods"] = [f["selected_zigzag_period"] for f in folds]

    mean_is_sharpe = sum(is_sharpes) / len(is_sharpes) if is_sharpes else 0.0
    mean_oos_sharpe = sum(oos_sharpes) / len(oos_sharpes) if oos_sharpes else 0.0
    mean_is_rpb = sum(is_ret_per_bar) / len(is_ret_per_bar) if is_ret_per_bar else 0.0
    mean_oos_rpb = sum(oos_ret_per_bar) / len(oos_ret_per_bar) if oos_ret_per_bar else 0.0

    if mean_is_sharpe > 1e-6:
        stability_ratio = round(mean_oos_sharpe / mean_is_sharpe, 4)
    elif mean_is_rpb > 1e-9:
        stability_ratio = round(mean_oos_rpb / mean_is_rpb, 4)
    else:
        stability_ratio = 1.0 if mean_oos_rpb >= 0 else 0.0

    return {
        "strategy_version": strategy_version,
        "mtf_enabled": bool(mtf_enabled),
        "n_splits": len(folds),
        "in_sample_ratio": float(in_sample_ratio),
        "folds": folds,
        "oos_trades": oos_trades,
        "oos_equity_curve": oos_equity_curve,
        "oos_summary": oos_summary,
        "stability_ratio": stability_ratio,
    }


def run_walk_forward_suite(
    candles: Any,
    zigzag_periods: Sequence[int] = (5, 8, 10, 13, 17, 21),
    fee_bps_grid: Sequence[float] = (2.0, 5.5, 10.0, 15.0),
    n_splits: int = 4,
    in_sample_ratio: float = 0.7,
    strategy_version: str = "v2",
    mtf_enabled: bool = True,
    htf_candles: Any = None,
    ltf_interval_ms: int = 900_000,
    htf_interval_ms: int = 3_600_000,
    htf_zigzag_period: int = 8,
    initial_capital: float = 10_000.0,
    position_size_pct: float = 1.0,
    fee_bps: float = 5.5,
    slippage_bps: float = 2.0,
    allow_long: bool = True,
    allow_short: bool = True,
    trailing_stop: bool = True,
    max_bars_in_trade: Optional[int] = None,
    macro_regime_enabled: Optional[bool] = None,
    macro_candles: Optional[Any] = None,
    macro_interval_ms: int = 14_400_000,
    adx_min: float = 18.0,
    breakeven_r: Optional[float] = None,
    chandelier_atr_mult: Optional[float] = None,
    delayed_entry: Optional[bool] = None,
    trailing_entry_offset_pct: float = 0.003,
    entry_delay_bars: int = 3,
) -> Dict[str, Any]:
    """Run both the 2D parameter sensitivity matrix and rolling walk-forward validation."""
    matrix = run_parameter_sensitivity_matrix(
        candles=candles,
        zigzag_periods=zigzag_periods,
        fee_bps_grid=fee_bps_grid,
        strategy_version=strategy_version,
        mtf_enabled=mtf_enabled,
        htf_candles=htf_candles,
        ltf_interval_ms=ltf_interval_ms,
        htf_interval_ms=htf_interval_ms,
        htf_zigzag_period=htf_zigzag_period,
        initial_capital=initial_capital,
        position_size_pct=position_size_pct,
        slippage_bps=slippage_bps,
        allow_long=allow_long,
        allow_short=allow_short,
        trailing_stop=trailing_stop,
        max_bars_in_trade=max_bars_in_trade,
        macro_regime_enabled=macro_regime_enabled,
        macro_candles=macro_candles,
        macro_interval_ms=macro_interval_ms,
        adx_min=adx_min,
        breakeven_r=breakeven_r,
        chandelier_atr_mult=chandelier_atr_mult,
        delayed_entry=delayed_entry,
        trailing_entry_offset_pct=trailing_entry_offset_pct,
        entry_delay_bars=entry_delay_bars,
    )
    walk_forward = run_walk_forward_validation(
        candles=candles,
        n_splits=n_splits,
        in_sample_ratio=in_sample_ratio,
        zigzag_periods=zigzag_periods,
        strategy_version=strategy_version,
        mtf_enabled=mtf_enabled,
        htf_candles=htf_candles,
        ltf_interval_ms=ltf_interval_ms,
        htf_interval_ms=htf_interval_ms,
        htf_zigzag_period=htf_zigzag_period,
        initial_capital=initial_capital,
        position_size_pct=position_size_pct,
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        allow_long=allow_long,
        allow_short=allow_short,
        trailing_stop=trailing_stop,
        max_bars_in_trade=max_bars_in_trade,
        macro_regime_enabled=macro_regime_enabled,
        macro_candles=macro_candles,
        macro_interval_ms=macro_interval_ms,
        adx_min=adx_min,
        breakeven_r=breakeven_r,
        chandelier_atr_mult=chandelier_atr_mult,
        delayed_entry=delayed_entry,
        trailing_entry_offset_pct=trailing_entry_offset_pct,
        entry_delay_bars=entry_delay_bars,
    )
    return {
        "strategy_version": strategy_version,
        "mtf_enabled": bool(mtf_enabled),
        "sensitivity_matrix": matrix,
        "walk_forward": walk_forward,
        "recommended_zigzag_period": matrix["recommended_zigzag_period"],
        "oos_summary": walk_forward["oos_summary"],
        "stability_ratio": walk_forward["stability_ratio"],
    }


def run_v3_finetune_grid(
    candles: Any,
    zigzag_period: int = 10,
    chandelier_atr_mults: Sequence[float] = (2.5, 3.0, 3.2, 3.8),
    breakeven_rs: Sequence[float] = (1.2, 1.5, 1.8),
    trailing_entry_offsets: Sequence[float] = (0.002, 0.003, 0.005),
    adx_mins: Sequence[float] = (15.0, 18.0, 22.0),
    mtf_enabled: bool = True,
    htf_candles: Any = None,
    macro_candles: Optional[Any] = None,
    ltf_interval_ms: int = 900_000,
    htf_interval_ms: int = 3_600_000,
    macro_interval_ms: int = 14_400_000,
    htf_zigzag_period: int = 8,
    initial_capital: float = 10_000.0,
    position_size_pct: float = 1.0,
    fee_bps: float = 5.5,
    slippage_bps: float = 2.0,
    allow_long: bool = True,
    allow_short: bool = True,
    trailing_stop: bool = True,
    delayed_entry: bool = True,
    entry_delay_bars: int = 3,
    macro_regime_enabled: bool = True,
    max_bars_in_trade: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Sweep v3 fine-tune hyperparameters:
    `chandelier_atr_mult`, `breakeven_r`, `trailing_entry_offset_pct`, and `adx_min`.
    """
    mults = sorted({float(m) for m in chandelier_atr_mults})
    bes = sorted({float(b) for b in breakeven_rs})
    offsets = sorted({float(o) for o in trailing_entry_offsets})
    adxs = sorted({float(a) for a in adx_mins})
    if not mults or not bes or not offsets or not adxs:
        raise ValueError("All v3 fine-tune parameter grids must be non-empty")

    records = _to_candle_records(candles)
    effective_htf = htf_candles
    if mtf_enabled and effective_htf is None and records:
        ratio = max(1, int(htf_interval_ms) // max(1, int(ltf_interval_ms)))
        effective_htf = resample_ohlcv_candles(records, group_size=ratio)

    effective_macro = macro_candles
    if macro_regime_enabled and effective_macro is None and records:
        macro_ratio = max(1, int(macro_interval_ms) // max(1, int(ltf_interval_ms)))
        effective_macro = resample_ohlcv_candles(records, group_size=macro_ratio)

    cells: List[Dict[str, Any]] = []
    for mult, be_r, offset, adx_min in product(mults, bes, offsets, adxs):
        bt = run_zigzag_fib_backtest(
            candles=records,
            zigzag_period=zigzag_period,
            initial_capital=initial_capital,
            position_size_pct=position_size_pct,
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
            allow_long=allow_long,
            allow_short=allow_short,
            max_bars_in_trade=max_bars_in_trade,
            strategy_version="v3",
            mtf_enabled=mtf_enabled,
            htf_candles=effective_htf,
            ltf_interval_ms=ltf_interval_ms,
            htf_interval_ms=htf_interval_ms,
            htf_zigzag_period=htf_zigzag_period,
            trailing_stop=trailing_stop,
            breakeven_r=be_r,
            chandelier_atr_mult=mult,
            delayed_entry=delayed_entry,
            trailing_entry_offset_pct=offset,
            entry_delay_bars=entry_delay_bars,
            macro_regime_enabled=macro_regime_enabled,
            macro_candles=effective_macro,
            macro_interval_ms=macro_interval_ms,
            adx_min=adx_min,
        )
        cells.append(
            {
                "chandelier_atr_mult": mult,
                "breakeven_r": be_r,
                "trailing_entry_offset_pct": offset,
                "adx_min": adx_min,
                "total_return_pct": bt["total_return_pct"],
                "sharpe_ratio": bt["sharpe_ratio"],
                "profit_factor": bt["profit_factor"],
                "max_drawdown_pct": bt["max_drawdown_pct"],
                "win_rate_pct": bt["win_rate_pct"],
                "total_trades": bt["total_trades"],
                "final_equity": bt["final_equity"],
                "total_fees": bt["total_fees"],
            }
        )

    sorted_cells = sorted(cells, key=_score_backtest, reverse=True)
    best_cell = sorted_cells[0]
    return {
        "strategy_version": "v3",
        "zigzag_period": int(zigzag_period),
        "total_combinations": len(cells),
        "cells": cells,
        "best_cell": best_cell,
        "recommended_params": {
            "chandelier_atr_mult": best_cell["chandelier_atr_mult"],
            "breakeven_r": best_cell["breakeven_r"],
            "trailing_entry_offset_pct": best_cell["trailing_entry_offset_pct"],
            "adx_min": best_cell["adx_min"],
        },
        "top_cells": sorted_cells[:10],
    }
