"""Run a 1-year real Bybit V5 linear perpetual study across v1/v2/v3, fine-tune grid, and WFO."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bybit_scanner.market.bybit_client import fetch_historical_klines  # noqa: E402
from bybit_scanner.strategy.backtester import (  # noqa: E402
    _compute_max_drawdown_pct,
    run_zigzag_fib_backtest,
)
from bybit_scanner.strategy.walk_forward import (  # noqa: E402
    run_v3_finetune_grid,
    run_walk_forward_suite,
)

SYMBOLS: tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
OUTPUT_PATH = Path(r"D:\Self\05_Temp\bybit_1y_study_v02.json")
KLINES_CACHE_DIR = Path(r"D:\Self\05_Temp\bybit_1y_klines_cache")

INITIAL_CAPITAL = 10_000.0
FEE_BPS = 5.5
SLIPPAGE_BPS = 2.0
ZIGZAG_PERIOD = 10
LTF_INTERVAL = "15"
HTF_INTERVAL = "60"
MACRO_INTERVAL = "240"
LTF_INTERVAL_MS = 900_000
HTF_INTERVAL_MS = 3_600_000
MACRO_INTERVAL_MS = 14_400_000
DAYS = 365

# 5 progressive variants:
# (variant_key, strategy_version, mtf_enabled, macro_regime_enabled, delayed_entry, trailing_stop, be_r, chand_mult)
VARIANTS: tuple[tuple[str, str, bool, bool, bool, bool, float | None, float | None], ...] = (
    ("v1_legacy", "v1", False, False, False, False, None, None),
    ("v2_mtf", "v2", True, False, False, False, None, None),
    ("v2_mtf_tuned_trail", "v2", True, False, False, True, 1.5, 3.2),
    ("v3_regime_4h_adx", "v3", True, True, False, False, 1.5, 3.2),
    ("v3_smart_full", "v3", True, True, True, True, 1.5, 3.2),
)

WFO_ZIGZAG_PERIODS = (5, 8, 10, 13, 17, 21)
WFO_FEE_BPS_GRID = (2.0, 5.5, 10.0, 15.0)
WFO_SPLITS = 4

V3_CHANDELIER_MULTS = (2.5, 3.0, 3.2, 3.8)
V3_BREAKEVEN_RS = (1.2, 1.5, 1.8)
V3_ENTRY_OFFSETS = (0.002, 0.003, 0.005)
V3_ADX_MIN = 18.0
V3_ENTRY_DELAY_BARS = 3


def _compute_daily_equity(
    timestamps: Sequence[int],
    equity_curve: Sequence[float],
) -> Tuple[List[str], List[float]]:
    """Collapse bar-level equity into end-of-day UTC series."""
    daily_map: Dict[str, float] = {}
    for ts, eq in zip(timestamps, equity_curve, strict=False):
        day = datetime.fromtimestamp(ts / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
        daily_map[day] = round(float(eq), 2)
    dates = sorted(daily_map.keys())
    values = [daily_map[d] for d in dates]
    return dates, values


def _compute_monthly_returns(dates: Sequence[str], daily_equity: Sequence[float]) -> Dict[str, float]:
    """Compute calendar-month percentage returns from daily equity."""
    if not dates or not daily_equity:
        return {}
    month_end: Dict[str, float] = {}
    for d, eq in zip(dates, daily_equity, strict=False):
        month_end[d[:7]] = float(eq)

    months = sorted(month_end.keys())
    monthly_returns: Dict[str, float] = {}
    prev_eq = float(daily_equity[0])
    for ym in months:
        end_eq = month_end[ym]
        ret = ((end_eq - prev_eq) / prev_eq) * 100.0 if prev_eq > 0 else 0.0
        monthly_returns[ym] = round(ret, 2)
        prev_eq = end_eq
    return monthly_returns


def _compute_daily_var_cvar(daily_equity: Sequence[float]) -> Dict[str, Any]:
    """Compute daily volatility, historical 95%/99% VaR and CVaR (loss percentages)."""
    if len(daily_equity) < 3:
        return {
            "daily_vol_pct": 0.0,
            "var_95": 0.0,
            "cvar_95": 0.0,
            "var_99": 0.0,
            "cvar_99": 0.0,
        }

    rets: List[float] = []
    for i in range(1, len(daily_equity)):
        prev = float(daily_equity[i - 1])
        curr = float(daily_equity[i])
        if prev > 0:
            rets.append(((curr - prev) / prev) * 100.0)

    if len(rets) < 2:
        return {
            "daily_vol_pct": 0.0,
            "var_95": 0.0,
            "cvar_95": 0.0,
            "var_99": 0.0,
            "cvar_99": 0.0,
        }

    mean_r = sum(rets) / len(rets)
    var_r = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
    vol_pct = math.sqrt(var_r)

    losses = sorted(-r for r in rets)

    def _hist_var_cvar(alpha: float) -> Tuple[float, float]:
        idx = min(len(losses) - 1, max(0, int(math.ceil(alpha * len(losses))) - 1))
        var_val = max(0.0, losses[idx])
        tail = [x for x in losses if x >= var_val]
        cvar_val = sum(tail) / len(tail) if tail else var_val
        return round(var_val, 2), round(max(0.0, cvar_val), 2)

    var95, cvar95 = _hist_var_cvar(0.95)
    var99, cvar99 = _hist_var_cvar(0.99)
    return {
        "daily_vol_pct": round(vol_pct, 2),
        "var_95": var95,
        "cvar_95": cvar95,
        "var_99": var99,
        "cvar_99": cvar99,
    }


def _compute_buy_and_hold(
    timestamps: Sequence[int],
    closes: Sequence[float],
    initial_capital: float = INITIAL_CAPITAL,
    fee_bps: float = FEE_BPS,
    slippage_bps: float = SLIPPAGE_BPS,
) -> Dict[str, Any]:
    """Compute passive Buy & Hold benchmark over the exact same evaluation window."""
    if not closes:
        return {"final_equity": initial_capital, "total_return_pct": 0.0, "max_drawdown_pct": 0.0}
    entry_px = float(closes[0]) * (1.0 + slippage_bps / 10_000.0)
    fee_rate = fee_bps / 10_000.0
    qty = (initial_capital * (1.0 - fee_rate)) / entry_px
    eq_curve = [round(qty * float(c), 4) for c in closes]
    final_eq = round(qty * float(closes[-1]) * (1.0 - slippage_bps / 10_000.0) * (1.0 - fee_rate), 2)
    eq_curve[-1] = final_eq
    roi_pct = round(((final_eq - initial_capital) / initial_capital) * 100.0, 2)
    max_dd = round(_compute_max_drawdown_pct(eq_curve), 2)
    dates, daily_eq = _compute_daily_equity(timestamps, eq_curve)
    return {
        "final_equity": final_eq,
        "total_return_pct": roi_pct,
        "max_drawdown_pct": max_dd,
        "daily_dates": dates,
        "daily_equity": daily_eq,
        "monthly_returns": _compute_monthly_returns(dates, daily_eq),
        "risk": _compute_daily_var_cvar(daily_eq),
    }


def _summarize_trade_breakdown(trades: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute exit-reason, direction, and average holding-bar statistics."""
    exit_reasons: Dict[str, int] = {}
    long_trades = 0
    short_trades = 0
    long_wins = 0
    short_wins = 0
    hold_bars: List[int] = []
    for tr in trades:
        reason = str(tr.get("exit_reason") or "unknown")
        exit_reasons[reason] = exit_reasons.get(reason, 0) + 1
        direction = str(tr.get("direction") or "").upper()
        net_pnl = float(tr.get("net_pnl", 0.0))
        if direction == "LONG":
            long_trades += 1
            if net_pnl > 0:
                long_wins += 1
        elif direction == "SHORT":
            short_trades += 1
            if net_pnl > 0:
                short_wins += 1
        hold_bars.append(max(1, int(tr.get("exit_bar", 0)) - int(tr.get("entry_bar", 0))))

    return {
        "exit_reasons": exit_reasons,
        "long_trades": long_trades,
        "long_wins": long_wins,
        "short_trades": short_trades,
        "short_wins": short_wins,
        "avg_holding_bars": round(sum(hold_bars) / len(hold_bars), 1) if hold_bars else 0.0,
    }


def _extract_anatomy_trade(
    symbol: str,
    klines_15m: Dict[str, List[Any]],
    trades: Sequence[Dict[str, Any]],
) -> Dict[str, Any] | None:
    """Pick a representative winning v3 trailing_stop or take_profit trade with surrounding bars."""
    if not trades:
        return None
    preferred = [
        tr
        for tr in trades
        if tr.get("exit_reason") == "trailing_stop" and float(tr.get("net_pnl", 0.0)) > 0
    ]
    chosen = (
        max(preferred, key=lambda t: float(t["pnl_pct"]))
        if preferred
        else max(trades, key=lambda t: float(t["pnl_pct"]))
    )
    entry_bar = int(chosen["entry_bar"])
    exit_bar = int(chosen["exit_bar"])
    start_bar = max(0, entry_bar - 8)
    end_bar = min(len(klines_15m["closes"]) - 1, exit_bar + 4)
    if end_bar - start_bar > 52:
        end_bar = start_bar + 52

    bars = []
    for idx in range(start_bar, end_bar + 1):
        ts = int(klines_15m["timestamps"][idx])
        bars.append(
            {
                "bar_idx": idx,
                "ts": datetime.fromtimestamp(ts / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
                "open": round(float(klines_15m["opens"][idx]), 4),
                "high": round(float(klines_15m["highs"][idx]), 4),
                "low": round(float(klines_15m["lows"][idx]), 4),
                "close": round(float(klines_15m["closes"][idx]), 4),
            }
        )

    return {
        "symbol": symbol,
        "direction": chosen["direction"],
        "pattern": chosen["pattern"],
        "exit_reason": chosen["exit_reason"],
        "entry_bar_offset": entry_bar - start_bar,
        "exit_bar_offset": min(len(bars) - 1, exit_bar - start_bar),
        "entry_price": round(float(chosen["entry_price"]), 4),
        "exit_price": round(float(chosen["exit_price"]), 4),
        "initial_stop_loss": round(float(chosen["stop_loss"]), 4),
        "take_profit": round(float(chosen["take_profit"]), 4),
        "pnl_pct": round(float(chosen["pnl_pct"]), 2),
        "net_pnl": round(float(chosen["net_pnl"]), 2),
        "bars": bars,
    }


def _load_or_fetch_klines(
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    max_pages: int,
) -> Dict[str, List[Any]]:
    """Reuse cached 1-year Bybit V5 historical klines if present, else fetch and persist."""
    KLINES_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = KLINES_CACHE_DIR / f"{symbol}_{interval}.json"
    if cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and len(cached.get("closes", [])) >= 1800:
                return cached
        except (OSError, json.JSONDecodeError):
            pass

    klines = fetch_historical_klines(symbol, interval, start_ms, end_ms, max_pages=max_pages)
    cache_file.write_text(json.dumps(klines, separators=(",", ":")), encoding="utf-8")
    return klines


def main() -> int:
    """Execute the 1-year Bybit V5 v3 progressive study, fine-tune grid, and WFO."""
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - DAYS * 86_400 * 1000

    symbol_klines: Dict[str, Dict[str, Dict[str, List[Any]]]] = {}
    for sym in SYMBOLS:
        print(f"[{sym}] Loading/fetching {DAYS}d historical klines (15m, 1h, 4h)...", flush=True)
        t0 = time.perf_counter()
        k15 = _load_or_fetch_klines(sym, LTF_INTERVAL, start_ms, end_ms, max_pages=60)
        k60 = _load_or_fetch_klines(sym, HTF_INTERVAL, start_ms, end_ms, max_pages=20)
        k240 = _load_or_fetch_klines(sym, MACRO_INTERVAL, start_ms, end_ms, max_pages=10)
        symbol_klines[sym] = {"15": k15, "60": k60, "240": k240}
        print(
            f"[{sym}] Ready: {len(k15['closes'])}x15m, {len(k60['closes'])}x1h, "
            f"{len(k240['closes'])}x4h in {time.perf_counter() - t0:.1f}s",
            flush=True,
        )

    actual_start_ms = min(int(symbol_klines[s]["15"]["timestamps"][0]) for s in SYMBOLS)
    actual_end_ms = max(int(symbol_klines[s]["15"]["timestamps"][-1]) for s in SYMBOLS)

    study: Dict[str, Any] = {
        "meta": {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "exchange": "Bybit V5 Public Linear Perpetuals",
            "symbols": list(SYMBOLS),
            "ltf_interval": LTF_INTERVAL,
            "htf_interval": HTF_INTERVAL,
            "macro_interval": MACRO_INTERVAL,
            "days": DAYS,
            "start_ms": actual_start_ms,
            "end_ms": actual_end_ms,
            "start_date_utc": datetime.fromtimestamp(actual_start_ms / 1000.0, tz=timezone.utc).strftime(
                "%Y-%m-%d"
            ),
            "end_date_utc": datetime.fromtimestamp(actual_end_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d"),
            "initial_capital": INITIAL_CAPITAL,
            "portfolio_capital": INITIAL_CAPITAL * len(SYMBOLS),
            "fee_bps": FEE_BPS,
            "slippage_bps": SLIPPAGE_BPS,
            "zigzag_period": ZIGZAG_PERIOD,
            "variants_order": [v[0] for v in VARIANTS],
            "v3_defaults": {
                "breakeven_r": 1.5,
                "chandelier_atr_mult": 3.2,
                "trailing_entry_offset_pct": 0.003,
                "entry_delay_bars": V3_ENTRY_DELAY_BARS,
                "adx_min": V3_ADX_MIN,
            },
            "v3_finetune_axes": {
                "chandelier_atr_mults": list(V3_CHANDELIER_MULTS),
                "breakeven_rs": list(V3_BREAKEVEN_RS),
                "trailing_entry_offsets": list(V3_ENTRY_OFFSETS),
                "adx_min": V3_ADX_MIN,
            },
            "wfo_zigzag_periods": list(WFO_ZIGZAG_PERIODS),
            "wfo_fee_bps_grid": list(WFO_FEE_BPS_GRID),
            "wfo_splits": WFO_SPLITS,
        },
        "symbols": {},
    }

    anatomy_candidates: List[Dict[str, Any]] = []

    for sym in SYMBOLS:
        klines_15m = symbol_klines[sym]["15"]
        klines_60m = symbol_klines[sym]["60"]
        klines_240m = symbol_klines[sym]["240"]
        n15 = len(klines_15m["closes"])
        n60 = len(klines_60m["closes"])
        n240 = len(klines_240m["closes"])

        bh = _compute_buy_and_hold(klines_15m["timestamps"], klines_15m["closes"])
        variants_out: Dict[str, Any] = {}

        for variant_key, strat_ver, mtf_on, macro_on, delay_on, ts_on, be_r, chand_mult in VARIANTS:
            tv0 = time.perf_counter()
            res = run_zigzag_fib_backtest(
                candles=klines_15m,
                zigzag_period=ZIGZAG_PERIOD,
                initial_capital=INITIAL_CAPITAL,
                position_size_pct=1.0,
                fee_bps=FEE_BPS,
                slippage_bps=SLIPPAGE_BPS,
                strategy_version=strat_ver,
                mtf_enabled=mtf_on,
                htf_candles=klines_60m if mtf_on else None,
                ltf_interval_ms=LTF_INTERVAL_MS,
                htf_interval_ms=HTF_INTERVAL_MS,
                trailing_stop=ts_on,
                breakeven_r=be_r,
                chandelier_atr_mult=chand_mult,
                delayed_entry=delay_on,
                trailing_entry_offset_pct=0.003,
                entry_delay_bars=V3_ENTRY_DELAY_BARS,
                macro_regime_enabled=macro_on,
                macro_candles=klines_240m if macro_on else None,
                macro_interval_ms=MACRO_INTERVAL_MS,
                adx_min=V3_ADX_MIN,
            )
            dates, daily_eq = _compute_daily_equity(klines_15m["timestamps"], res["equity_curve"])
            summary = {
                "variant": variant_key,
                "strategy_version": strat_ver,
                "mtf_enabled": mtf_on,
                "macro_regime_enabled": macro_on,
                "delayed_entry": delay_on,
                "trailing_stop": ts_on,
                "breakeven_r": res["breakeven_r"],
                "chandelier_atr_mult": res["chandelier_atr_mult"],
                "initial_capital": res["initial_capital"],
                "final_equity": round(float(res["final_equity"]), 2),
                "total_return_pct": round(float(res["total_return_pct"]), 2),
                "total_trades": int(res["total_trades"]),
                "winning_trades": int(res["winning_trades"]),
                "losing_trades": int(res["losing_trades"]),
                "win_rate_pct": round(float(res["win_rate_pct"]), 2),
                "max_drawdown_pct": round(float(res["max_drawdown_pct"]), 2),
                "profit_factor": round(float(res["profit_factor"]), 2),
                "sharpe_ratio": round(float(res["sharpe_ratio"]), 2),
                "total_fees": round(float(res["total_fees"]), 2),
                "breakdown": _summarize_trade_breakdown(res["trades"]),
                "risk": _compute_daily_var_cvar(daily_eq),
                "daily_dates": dates,
                "daily_equity": daily_eq,
                "monthly_returns": _compute_monthly_returns(dates, daily_eq),
            }
            variants_out[variant_key] = summary
            print(
                f"  [{sym}] {variant_key:20s}: ROI={summary['total_return_pct']:+6.2f}% "
                f"DD={summary['max_drawdown_pct']:5.2f}% Trades={summary['total_trades']:3d} "
                f"WR={summary['win_rate_pct']:5.1f}% PF={summary['profit_factor']:4.2f} "
                f"({time.perf_counter() - tv0:.1f}s)",
                flush=True,
            )

            if variant_key == "v3_smart_full":
                anat = _extract_anatomy_trade(sym, klines_15m, res["trades"])
                if anat is not None:
                    anatomy_candidates.append(anat)

        print(f"[{sym}] Running 36-cell v3 fine-tune grid...", flush=True)
        tg0 = time.perf_counter()
        finetune = run_v3_finetune_grid(
            candles=klines_15m,
            zigzag_period=ZIGZAG_PERIOD,
            chandelier_atr_mults=V3_CHANDELIER_MULTS,
            breakeven_rs=V3_BREAKEVEN_RS,
            trailing_entry_offsets=V3_ENTRY_OFFSETS,
            adx_mins=(V3_ADX_MIN,),
            mtf_enabled=True,
            htf_candles=klines_60m,
            macro_candles=klines_240m,
            ltf_interval_ms=LTF_INTERVAL_MS,
            htf_interval_ms=HTF_INTERVAL_MS,
            macro_interval_ms=MACRO_INTERVAL_MS,
            initial_capital=INITIAL_CAPITAL,
            fee_bps=FEE_BPS,
            slippage_bps=SLIPPAGE_BPS,
            trailing_stop=True,
            delayed_entry=True,
            entry_delay_bars=V3_ENTRY_DELAY_BARS,
            macro_regime_enabled=True,
        )
        print(
            f"  [{sym}] v3 grid ({finetune['total_combinations']} cells) done in {time.perf_counter() - tg0:.1f}s | "
            f"Best={finetune['recommended_params']} ROI={finetune['best_cell']['total_return_pct']:+.2f}%",
            flush=True,
        )

        print(f"[{sym}] Running v3 2D parameter matrix + {WFO_SPLITS}-fold Walk-Forward Suite...", flush=True)
        tw0 = time.perf_counter()
        wfo_suite = run_walk_forward_suite(
            candles=klines_15m,
            zigzag_periods=WFO_ZIGZAG_PERIODS,
            fee_bps_grid=WFO_FEE_BPS_GRID,
            n_splits=WFO_SPLITS,
            in_sample_ratio=0.7,
            strategy_version="v3",
            mtf_enabled=True,
            htf_candles=klines_60m,
            ltf_interval_ms=LTF_INTERVAL_MS,
            htf_interval_ms=HTF_INTERVAL_MS,
            initial_capital=INITIAL_CAPITAL,
            fee_bps=FEE_BPS,
            slippage_bps=SLIPPAGE_BPS,
            trailing_stop=True,
            macro_regime_enabled=True,
            macro_candles=klines_240m,
            macro_interval_ms=MACRO_INTERVAL_MS,
            adx_min=V3_ADX_MIN,
            breakeven_r=1.5,
            chandelier_atr_mult=3.2,
            delayed_entry=True,
            trailing_entry_offset_pct=0.003,
            entry_delay_bars=V3_ENTRY_DELAY_BARS,
        )
        wf_raw = wfo_suite["walk_forward"]
        oos_start_idx = wf_raw["folds"][0]["oos_range"][0] if wf_raw["folds"] else 0
        oos_timestamps = klines_15m["timestamps"][oos_start_idx : oos_start_idx + len(wf_raw["oos_equity_curve"])]
        oos_dates, oos_daily_eq = _compute_daily_equity(oos_timestamps, wf_raw["oos_equity_curve"])

        study["symbols"][sym] = {
            "symbol": sym,
            "bars_15m": n15,
            "bars_1h": n60,
            "bars_4h": n240,
            "first_bar_utc": datetime.fromtimestamp(klines_15m["timestamps"][0] / 1000.0, tz=timezone.utc).strftime(
                "%Y-%m-%d %H:%M"
            ),
            "last_bar_utc": datetime.fromtimestamp(klines_15m["timestamps"][-1] / 1000.0, tz=timezone.utc).strftime(
                "%Y-%m-%d %H:%M"
            ),
            "buy_and_hold": bh,
            "variants": variants_out,
            "v3_finetune_grid": finetune,
            "walk_forward_suite": {
                "recommended_zigzag_period": wfo_suite["recommended_zigzag_period"],
                "stability_ratio": wfo_suite["stability_ratio"],
                "oos_summary": wfo_suite["oos_summary"],
                "sensitivity_matrix": wfo_suite["sensitivity_matrix"],
                "folds": wf_raw["folds"],
                "oos_daily_dates": oos_dates,
                "oos_daily_equity": oos_daily_eq,
            },
        }
        print(
            f"  [{sym}] WFO done in {time.perf_counter() - tw0:.1f}s | "
            f"RecZZ={wfo_suite['recommended_zigzag_period']} | "
            f"OOS ROI={wfo_suite['oos_summary']['total_return_pct']:+.2f}% | "
            f"Stability={wfo_suite['stability_ratio']:.2f}",
            flush=True,
        )

    if anatomy_candidates:
        study["anatomy_example"] = max(anatomy_candidates, key=lambda item: float(item["pnl_pct"]))

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(study, indent=2), encoding="utf-8")
    print(f"Saved 1-year Bybit v3 study results to {OUTPUT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
