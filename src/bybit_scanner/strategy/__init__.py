"""Pure-Python ZigZag-Fibonacci v1/v2/v3 strategy, MTF/regime filters, backtester, and walk-forward suite."""

from .backtester import (
    generate_synthetic_bybit_candles,
    resample_ohlcv_candles,
    run_zigzag_fib_backtest,
    summarize_trades_and_equity,
)
from .mtf_confluence import (
    align_htf_biases_for_ltf,
    compute_htf_bias,
    passes_mtf_filter,
)
from .regime import (
    align_macro_regimes_for_ltf,
    compute_adx,
    compute_macro_4h_regime,
    passes_regime_gate,
)
from .walk_forward import (
    run_parameter_sensitivity_matrix,
    run_v3_finetune_grid,
    run_walk_forward_suite,
    run_walk_forward_validation,
)
from .zigzag_fib import (
    calculate_fib_levels_long,
    calculate_fib_levels_short,
    compute_atr,
    compute_ema,
    detect_alternating_zigzag,
    detect_zigzag_v1,
    evaluate_long_signal_v1,
    evaluate_long_signal_v2,
    evaluate_long_signal_v3,
    evaluate_short_signal_v1,
    evaluate_short_signal_v2,
    evaluate_short_signal_v3,
    evaluate_signals,
    normalize_candles,
)

__all__ = [
    "align_htf_biases_for_ltf",
    "align_macro_regimes_for_ltf",
    "calculate_fib_levels_long",
    "calculate_fib_levels_short",
    "compute_adx",
    "compute_atr",
    "compute_ema",
    "compute_htf_bias",
    "compute_macro_4h_regime",
    "detect_alternating_zigzag",
    "detect_zigzag_v1",
    "evaluate_long_signal_v1",
    "evaluate_long_signal_v2",
    "evaluate_long_signal_v3",
    "evaluate_short_signal_v1",
    "evaluate_short_signal_v2",
    "evaluate_short_signal_v3",
    "evaluate_signals",
    "generate_synthetic_bybit_candles",
    "normalize_candles",
    "passes_mtf_filter",
    "passes_regime_gate",
    "resample_ohlcv_candles",
    "run_parameter_sensitivity_matrix",
    "run_v3_finetune_grid",
    "run_walk_forward_suite",
    "run_walk_forward_validation",
    "run_zigzag_fib_backtest",
    "summarize_trades_and_equity",
]
