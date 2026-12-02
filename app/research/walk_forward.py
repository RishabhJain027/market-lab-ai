from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
import pandas as pd

from app.research.backtest import BacktestMetrics, run_backtest
from app.strategies.base import BaseStrategy, StrategyContext


@dataclass
class WalkForwardFold:
    fold_index: int
    test_start: str
    test_end: str
    metrics: BacktestMetrics


def run_walk_forward(
    df: pd.DataFrame,
    strategy: BaseStrategy,
    ctx_factory: Callable[[pd.Series], StrategyContext],
    n_folds: int = 3,
    warmup_bars: int = 60,
    initial_capital_inr: float = 500000.0,
) -> list[WalkForwardFold]:
    """
    Chronological walk-forward evaluation across sequential out-of-sample folds.
    Each fold uses strictly prior data as context/warmup and evaluates on the unseen forward window.
    """
    work = df.sort_values("timestamp").reset_index(drop=True)
    usable = len(work) - warmup_bars
    if usable < n_folds * 30:
        raise ValueError("Insufficient historical bars for requested walk-forward folds.")

    fold_len = usable // n_folds
    folds: list[WalkForwardFold] = []

    for f in range(n_folds):
        test_start_idx = warmup_bars + f * fold_len
        test_end_idx = len(work) if f == n_folds - 1 else (test_start_idx + fold_len)
        slice_start = max(0, test_start_idx - warmup_bars)
        fold_df = work.iloc[slice_start:test_end_idx].reset_index(drop=True)
        local_warmup = test_start_idx - slice_start

        res = run_backtest(
            fold_df,
            strategy=strategy,
            ctx_factory=ctx_factory,
            initial_capital_inr=initial_capital_inr,
            warmup_bars=local_warmup,
        )
        folds.append(
            WalkForwardFold(
                fold_index=f + 1,
                test_start=str(work.iloc[test_start_idx]["timestamp"]),
                test_end=str(work.iloc[test_end_idx - 1]["timestamp"]),
                metrics=res.metrics,
            )
        )
    return folds


def run_parameter_sensitivity(
    df: pd.DataFrame,
    strategy: BaseStrategy,
    ctx_factory: Callable[[pd.Series], StrategyContext],
    slippage_grid_bps: tuple[float, ...] = (2.0, 5.0, 10.0, 20.0),
    holding_grid_bars: tuple[int, ...] = (10, 15, 20, 30),
    warmup_bars: int = 60,
) -> list[dict[str, float | int]]:
    """Test strategy stability across slippage & holding-window grids to detect brittle peaks."""
    results: list[dict[str, float | int]] = []
    for slip in slippage_grid_bps:
        for hold in holding_grid_bars:
            res = run_backtest(
                df,
                strategy=strategy,
                ctx_factory=ctx_factory,
                slippage_bps=slip,
                max_holding_bars=hold,
                warmup_bars=warmup_bars,
            )
            results.append({
                "slippage_bps": slip,
                "max_holding_bars": hold,
                "total_return_pct": res.metrics.total_return_pct,
                "max_drawdown_pct": res.metrics.max_drawdown_pct,
                "profit_factor": res.metrics.profit_factor,
                "trade_count": res.metrics.trade_count,
            })
    return results
