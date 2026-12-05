# ----- HEADER --------------------------------------------------
# File: backtester.py
# Description: Zero-repainting ZigZag Fibonacci backtesting engine and synthetic data generator.

# ----- LIBRARY --------------------------------------------------

import math
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.trade import signal_logic as S_Strategy

# ----- FUNCTION --------------------------------------------------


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
        # Multi-frequency wave + bounded noise creates clean ZigZag swing highs/lows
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


def _normalize_candles(candles: Any) -> Tuple[List[float], List[float], List[float], List[float], List[Any]]:
    """Normalize dict-list, column-dict, or DataFrame candles into parallel OHLC lists."""
    if candles is None:
        return [], [], [], [], []

    if isinstance(candles, dict):
        closes = [float(x) for x in candles.get("closes", candles.get("close", []))]
        highs = [float(x) for x in candles.get("highs", candles.get("high", []))]
        lows = [float(x) for x in candles.get("lows", candles.get("low", []))]
        opens = [float(x) for x in candles.get("opens", candles.get("open", closes))]
        timestamps = list(candles.get("timestamps", candles.get("timestamp", range(len(closes)))))
        return opens, highs, lows, closes, timestamps

    # Handle pandas DataFrame without requiring hard pandas dependency at import time
    if hasattr(candles, "to_dict") and callable(candles.to_dict):
        records = candles.to_dict(orient="records")
    elif isinstance(candles, Sequence):
        records = list(candles)
    else:
        raise TypeError("Unsupported candles format for backtester.")

    opens: List[float] = []
    highs: List[float] = []
    lows: List[float] = []
    closes: List[float] = []
    timestamps: List[Any] = []
    for idx, bar in enumerate(records):
        close_val = float(bar["close"])
        opens.append(float(bar.get("open", close_val)))
        highs.append(float(bar["high"]))
        lows.append(float(bar["low"]))
        closes.append(close_val)
        timestamps.append(bar.get("timestamp", idx))

    return opens, highs, lows, closes, timestamps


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
    """Compute per-trade/bar Sharpe-like ratio safely."""
    if len(returns) < 2:
        return 0.0
    mean_r = sum(returns) / len(returns)
    variance = sum((r - mean_r) ** 2 for r in returns) / (len(returns) - 1)
    std_r = math.sqrt(variance)
    if std_r <= 1e-12:
        return 0.0
    return round((mean_r / std_r) * math.sqrt(len(returns)), 4)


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
) -> Dict[str, Any]:
    """
    Run a causal, non-repainting ZigZag-Fibonacci backtest.

    Guarantees:
    - Pivot b_idx is only visible when t >= b_idx + zigzag_period (via prefix slicing closes[:t+1]).
    - Conservative intrabar ordering: stop_loss is always evaluated before take_profit.
    - Fees (fee_bps) and slippage (slippage_bps) are applied on both entry and exit.
    """
    if zigzag_period <= 0:
        raise ValueError("zigzag_period must be positive")
    if initial_capital <= 0:
        raise ValueError("initial_capital must be positive")

    _, highs, lows, closes, timestamps = _normalize_candles(candles)
    n_bars = len(closes)
    if n_bars == 0:
        return {
            "initial_capital": float(initial_capital),
            "final_equity": float(initial_capital),
            "total_return_pct": 0.0,
            "total_trades": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "win_rate_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "profit_factor": 0.0,
            "sharpe_ratio": 0.0,
            "total_fees": 0.0,
            "trades": [],
            "equity_curve": [],
        }

    fee_rate = max(0.0, float(fee_bps)) / 10_000.0
    slippage_rate = max(0.0, float(slippage_bps)) / 10_000.0
    size_fraction = max(0.01, min(float(position_size_pct), 1.0))

    equity = float(initial_capital)
    total_fees = 0.0
    trades: List[Dict[str, Any]] = []
    equity_curve: List[float] = []
    traded_swings: set[Tuple[str, int]] = set()
    open_pos: Optional[Dict[str, Any]] = None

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
        # 1. Evaluate exit on open position first (conservative SL-before-TP ordering)
        if open_pos is not None and t > open_pos["entry_bar"]:
            bars_held = t - open_pos["entry_bar"]
            if open_pos["direction"] == "LONG":
                if lows[t] <= open_pos["stop_loss"]:
                    _close_position(open_pos, open_pos["stop_loss"], t, "stop_loss")
                    open_pos = None
                elif highs[t] >= open_pos["take_profit"]:
                    _close_position(open_pos, open_pos["take_profit"], t, "take_profit")
                    open_pos = None
                elif max_bars_in_trade is not None and bars_held >= max_bars_in_trade:
                    _close_position(open_pos, closes[t], t, "max_bars")
                    open_pos = None
            else:
                if highs[t] >= open_pos["stop_loss"]:
                    _close_position(open_pos, open_pos["stop_loss"], t, "stop_loss")
                    open_pos = None
                elif lows[t] <= open_pos["take_profit"]:
                    _close_position(open_pos, open_pos["take_profit"], t, "take_profit")
                    open_pos = None
                elif max_bars_in_trade is not None and bars_held >= max_bars_in_trade:
                    _close_position(open_pos, closes[t], t, "max_bars")
                    open_pos = None

        # 2. Evaluate new signal causally on prefix [:t + 1] (zero repainting)
        if open_pos is None and equity > 0 and t >= zigzag_period * 2 and t < n_bars - 1:
            c_slice = closes[: t + 1]
            h_slice = highs[: t + 1]
            l_slice = lows[: t + 1]

            candidates: List[Dict[str, Any]] = []
            if allow_long:
                long_sig = S_Strategy.F_Get_Long_Signal(c_slice, h_slice, l_slice, zigzag_period)
                if long_sig.get("signal") == "long":
                    b_idx = int(long_sig["b"]["index"])
                    if ("LONG", b_idx) not in traded_swings:
                        candidates.append(long_sig)

            if allow_short:
                short_sig = S_Strategy.F_Get_Short_Signal(c_slice, h_slice, l_slice, zigzag_period)
                if short_sig.get("signal") == "short":
                    b_idx = int(short_sig["b"]["index"])
                    if ("SHORT", b_idx) not in traded_swings:
                        candidates.append(short_sig)

            if candidates:
                candidates.sort(key=lambda item: int(item["b"]["index"]), reverse=True)
                chosen = candidates[0]
                direction = "LONG" if chosen["signal"] == "long" else "SHORT"
                b_idx = int(chosen["b"]["index"])

                # Causal guarantee: pivot b_idx must be confirmed by bar t
                if t >= b_idx + zigzag_period:
                    raw_entry = closes[t]
                    exec_entry = (
                        raw_entry * (1.0 + slippage_rate)
                        if direction == "LONG"
                        else raw_entry * (1.0 - slippage_rate)
                    )
                    notional = equity * size_fraction
                    qty = notional / exec_entry if exec_entry > 0 else 0.0
                    entry_fee = notional * fee_rate
                    if qty > 0:
                        traded_swings.add((direction, b_idx))
                        open_pos = {
                            "direction": direction,
                            "pattern": chosen.get("pattern", ""),
                            "entry_bar": t,
                            "entry_timestamp": timestamps[t],
                            "pivot_b_idx": b_idx,
                            "entry_price": exec_entry,
                            "stop_loss": float(chosen["stop_loss"]),
                            "take_profit": float(chosen["take_profit"]),
                            "qty": qty,
                            "entry_fee": entry_fee,
                        }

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

    total_trades = len(trades)
    winning_trades = sum(1 for tr in trades if tr["net_pnl"] > 0)
    losing_trades = sum(1 for tr in trades if tr["net_pnl"] <= 0)
    win_rate_pct = round((winning_trades / total_trades) * 100.0, 2) if total_trades > 0 else 0.0
    total_return_pct = round(((equity - initial_capital) / initial_capital) * 100.0, 4)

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
        "final_equity": round(equity, 6),
        "total_return_pct": total_return_pct,
        "total_trades": total_trades,
        "winning_trades": winning_trades,
        "losing_trades": losing_trades,
        "win_rate_pct": win_rate_pct,
        "max_drawdown_pct": _compute_max_drawdown_pct(equity_curve),
        "profit_factor": profit_factor,
        "sharpe_ratio": _compute_sharpe(trade_returns),
        "total_fees": round(total_fees, 6),
        "trades": trades,
        "equity_curve": equity_curve,
    }
