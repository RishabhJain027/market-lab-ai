from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Callable
import numpy as np
import pandas as pd

from app.data.schemas import SignalState
from app.research.costs import compute_round_trip_cost
from app.risk.sizing import calculate_position_size
from app.strategies.base import BaseStrategy, StrategyContext


@dataclass
class BacktestTrade:
    symbol: str
    strategy_id: str
    side: str
    signal_bar_ts: str
    entry_ts: str
    exit_ts: str
    entry_price: float
    exit_price: float
    quantity: int
    stop_loss: float
    target_price: float
    exit_reason: str  # STOP_LOSS | GAP_THROUGH_STOP | TARGET | TIME_STOP | EOD_END
    gross_pnl_inr: float
    charges_inr: float
    slippage_inr: float
    net_pnl_inr: float
    r_multiple: float
    holding_bars: int


@dataclass
class BacktestMetrics:
    total_return_pct: float
    cagr_pct: float
    max_drawdown_pct: float
    max_drawdown_duration_bars: int
    sharpe_ratio: float
    sortino_ratio: float
    win_rate_pct: float
    avg_win_inr: float
    avg_loss_inr: float
    expectancy_per_trade_inr: float
    profit_factor: float
    trade_count: int
    cost_pct_of_gross_edge: float
    worst_trade_inr: float
    tail_loss_p05_inr: float
    benchmark_return_pct: float


@dataclass
class BacktestResult:
    strategy_id: str
    symbol: str
    initial_capital_inr: float
    final_equity_inr: float
    metrics: BacktestMetrics
    trades: list[BacktestTrade] = field(default_factory=list)
    equity_curve: list[dict[str, float | str]] = field(default_factory=list)
    monte_carlo: dict[str, float] = field(default_factory=dict)


def run_monte_carlo_resampling(
    trade_pnls: list[float], initial_capital: float, n_simulations: int = 500, seed: int = 42
) -> dict[str, float]:
    """Bootstrap-shuffle trade sequence to estimate outcome & drawdown variability."""
    if not trade_pnls:
        return {
            "simulations": float(n_simulations),
            "p05_return_pct": 0.0,
            "p50_return_pct": 0.0,
            "p95_return_pct": 0.0,
            "p95_max_drawdown_pct": 0.0,
        }
    rng = np.random.default_rng(seed)
    arr = np.array(trade_pnls, dtype=float)
    n = len(arr)
    term_returns = []
    max_dds = []
    for _ in range(n_simulations):
        sample = rng.choice(arr, size=n, replace=True)
        eq = initial_capital + np.cumsum(sample)
        eq_full = np.concatenate(([initial_capital], eq))
        peaks = np.maximum.accumulate(eq_full)
        dd = np.where(peaks > 0, (peaks - eq_full) / peaks, 0.0)
        term_returns.append(((eq_full[-1] - initial_capital) / initial_capital) * 100.0)
        max_dds.append(float(np.max(dd) * 100.0))

    return {
        "simulations": float(n_simulations),
        "p05_return_pct": round(float(np.percentile(term_returns, 5)), 2),
        "p50_return_pct": round(float(np.percentile(term_returns, 50)), 2),
        "p95_return_pct": round(float(np.percentile(term_returns, 95)), 2),
        "p95_max_drawdown_pct": round(float(np.percentile(max_dds, 95)), 2),
    }


def run_backtest(
    df: pd.DataFrame,
    strategy: BaseStrategy,
    ctx_factory: Callable[[pd.Series], StrategyContext],
    initial_capital_inr: float = 500000.0,
    risk_fraction: float = 0.005,
    product: str = "CNC",
    slippage_bps: float = 5.0,
    max_holding_bars: int = 20,
    ambiguous_policy: str = "conservative",
    warmup_bars: int = 60,
) -> BacktestResult:
    """
    Chronological bar-by-bar backtester with realistic Indian execution rules:
    1. Signal evaluated ONLY on closed bar `i` using data `df.iloc[:i+1]`.
    2. Entry fills ONLY on next bar `i+1` open (no filling on signal bar's close).
    3. Gap-through-stop fills at bar open (not stop price).
    4. Same-bar stop & target hit conservatively assumes STOP_LOSS first by default.
    5. Deducts Indian brokerage + STT + exchange txn + SEBI + stamp duty + GST + slippage.
    """
    work = df.sort_values("timestamp").reset_index(drop=True).copy()
    if len(work) <= warmup_bars + 2:
        empty_metrics = BacktestMetrics(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        return BacktestResult(strategy.strategy_id, "", initial_capital_inr, initial_capital_inr, empty_metrics)

    cash = initial_capital_inr
    trades: list[BacktestTrade] = []
    equity_curve: list[dict[str, float | str]] = []

    pending_entry: dict | None = None
    open_pos: dict | None = None

    for i in range(warmup_bars, len(work)):
        bar = work.iloc[i]
        ts_str = str(bar["timestamp"])
        b_open = float(bar["open"])
        b_high = float(bar["high"])
        b_low = float(bar["low"])
        b_close = float(bar["close"])
        b_vol = float(bar["volume"])

        # 1. Execute pending entry on bar `i` open (signal came from bar `i-1` close)
        is_circuit_locked = (b_high == b_low and b_vol == 0)
        if pending_entry is not None and open_pos is None and not is_circuit_locked:
            sig = pending_entry["signal"]
            entry_price = b_open * (1.0 + (slippage_bps / 10000.0))
            if entry_price > sig.stop_loss:
                sizing = calculate_position_size(
                    account_equity_inr=cash,
                    available_cash_inr=cash,
                    entry_price=entry_price,
                    stop_price=sig.stop_loss,
                    side="BUY",
                    risk_fraction=risk_fraction,
                    avg_daily_volume=b_vol if b_vol > 0 else None,
                    max_liquidity_participation=0.05,
                )
                qty = sizing.quantity
                if qty > 0:
                    open_pos = {
                        "symbol": sig.symbol,
                        "strategy_id": sig.strategy_id,
                        "signal_bar_ts": pending_entry["signal_bar_ts"],
                        "entry_ts": ts_str,
                        "entry_idx": i,
                        "entry_price": entry_price,
                        "qty": qty,
                        "stop_loss": sig.stop_loss,
                        "target": sig.targets[0] if sig.targets else entry_price * 1.04,
                    }
            pending_entry = None

        # 2. Check open position exit on bar `i`
        if open_pos is not None:
            sl = open_pos["stop_loss"]
            tgt = open_pos["target"]
            bars_held = i - open_pos["entry_idx"]
            exit_price: float | None = None
            exit_reason = ""

            # Gap-through-stop check at open
            if b_open <= sl:
                exit_price = b_open
                exit_reason = "GAP_THROUGH_STOP"
            elif b_open >= tgt:
                exit_price = b_open
                exit_reason = "TARGET"
            else:
                hit_stop = b_low <= sl
                hit_target = b_high >= tgt
                if hit_stop and hit_target:
                    if ambiguous_policy == "conservative":
                        exit_price = sl
                        exit_reason = "STOP_LOSS"
                    else:
                        exit_price = tgt
                        exit_reason = "TARGET"
                elif hit_stop:
                    exit_price = sl
                    exit_reason = "STOP_LOSS"
                elif hit_target:
                    exit_price = tgt
                    exit_reason = "TARGET"
                elif bars_held >= max_holding_bars or i == len(work) - 1:
                    exit_price = b_close
                    exit_reason = "TIME_STOP" if bars_held >= max_holding_bars else "EOD_END"

            if exit_price is not None:
                qty = open_pos["qty"]
                ep = open_pos["entry_price"]
                gross_pnl = (exit_price - ep) * qty
                charges, slip = compute_round_trip_cost(ep, exit_price, qty, product=product, slippage_bps=slippage_bps)
                net_pnl = gross_pnl - charges - slip
                cash += net_pnl
                risk_init = max(0.01, (ep - sl) * qty)
                trades.append(
                    BacktestTrade(
                        symbol=open_pos["symbol"],
                        strategy_id=open_pos["strategy_id"],
                        side="BUY",
                        signal_bar_ts=open_pos["signal_bar_ts"],
                        entry_ts=open_pos["entry_ts"],
                        exit_ts=ts_str,
                        entry_price=round(ep, 2),
                        exit_price=round(exit_price, 2),
                        quantity=qty,
                        stop_loss=round(sl, 2),
                        target_price=round(tgt, 2),
                        exit_reason=exit_reason,
                        gross_pnl_inr=round(gross_pnl, 2),
                        charges_inr=round(charges, 2),
                        slippage_inr=round(slip, 2),
                        net_pnl_inr=round(net_pnl, 2),
                        r_multiple=round(net_pnl / risk_init, 2),
                        holding_bars=bars_held,
                    )
                )
                open_pos = None

        # Mark-to-market equity at bar close
        mtm = cash
        if open_pos is not None:
            mtm += (b_close - open_pos["entry_price"]) * open_pos["qty"]
        equity_curve.append({"timestamp": ts_str, "equity": round(mtm, 2)})

        # 3. Evaluate strategy on closed bar `i` if flat and not last bar
        if open_pos is None and pending_entry is None and i < len(work) - 1:
            hist_slice = work.iloc[: i + 1]
            ctx = ctx_factory(bar)
            sig = strategy.evaluate(hist_slice, ctx)
            if sig is not None and sig.status == SignalState.BUY_SETUP and sig.risk_per_share > 0:
                pending_entry = {"signal": sig, "signal_bar_ts": ts_str}

    # Metrics computation
    eq_vals = np.array([e["equity"] for e in equity_curve], dtype=float)
    final_equity = float(eq_vals[-1]) if len(eq_vals) else initial_capital_inr
    total_ret_pct = ((final_equity - initial_capital_inr) / initial_capital_inr) * 100.0

    # Max drawdown & duration
    peaks = np.maximum.accumulate(eq_vals)
    dd_pct_arr = np.where(peaks > 0, ((peaks - eq_vals) / peaks) * 100.0, 0.0)
    max_dd_pct = float(np.max(dd_pct_arr)) if len(dd_pct_arr) else 0.0
    max_dd_dur = 0
    cur_dur = 0
    for val, pk in zip(eq_vals, peaks):
        if val < pk:
            cur_dur += 1
            max_dd_dur = max(max_dd_dur, cur_dur)
        else:
            cur_dur = 0

    bar_rets = pd.Series(eq_vals).pct_change().dropna()
    sharpe = 0.0
    sortino = 0.0
    if len(bar_rets) > 2 and bar_rets.std() > 0:
        sharpe = float((bar_rets.mean() / bar_rets.std()) * math.sqrt(252.0))
        downside = bar_rets[bar_rets < 0]
        if len(downside) > 0 and downside.std() > 0:
            sortino = float((bar_rets.mean() / downside.std()) * math.sqrt(252.0))

    n_bars = len(eq_vals)
    years = max(1.0 / 252.0, n_bars / 252.0)
    cagr_pct = ((max(1.0, final_equity) / initial_capital_inr) ** (1.0 / years) - 1.0) * 100.0

    pnls = [t.net_pnl_inr for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    win_rate = (len(wins) / len(pnls)) * 100.0 if pnls else 0.0
    avg_win = float(np.mean(wins)) if wins else 0.0
    avg_loss = float(np.mean(losses)) if losses else 0.0
    expectancy = float(np.mean(pnls)) if pnls else 0.0
    gross_wins = sum(wins)
    gross_losses = abs(sum(losses))
    profit_factor = (gross_wins / gross_losses) if gross_losses > 0 else (float("inf") if gross_wins > 0 else 0.0)
    if math.isinf(profit_factor):
        profit_factor = 99.0

    gross_total = sum(abs(t.gross_pnl_inr) for t in trades)
    total_costs = sum(t.charges_inr + t.slippage_inr for t in trades)
    cost_pct = (total_costs / gross_total) * 100.0 if gross_total > 0 else 0.0

    bench_start = float(work.iloc[warmup_bars]["close"])
    bench_end = float(work.iloc[-1]["close"])
    bench_ret = ((bench_end - bench_start) / bench_start) * 100.0 if bench_start > 0 else 0.0

    metrics = BacktestMetrics(
        total_return_pct=round(total_ret_pct, 2),
        cagr_pct=round(cagr_pct, 2),
        max_drawdown_pct=round(max_dd_pct, 2),
        max_drawdown_duration_bars=max_dd_dur,
        sharpe_ratio=round(sharpe, 2),
        sortino_ratio=round(sortino, 2),
        win_rate_pct=round(win_rate, 2),
        avg_win_inr=round(avg_win, 2),
        avg_loss_inr=round(avg_loss, 2),
        expectancy_per_trade_inr=round(expectancy, 2),
        profit_factor=round(profit_factor, 2),
        trade_count=len(trades),
        cost_pct_of_gross_edge=round(cost_pct, 2),
        worst_trade_inr=round(min(pnls), 2) if pnls else 0.0,
        tail_loss_p05_inr=round(float(np.percentile(pnls, 5)), 2) if pnls else 0.0,
        benchmark_return_pct=round(bench_ret, 2),
    )
    mc = run_monte_carlo_resampling(pnls, initial_capital_inr)
    sym_name = str(work["symbol"].iloc[-1]) if "symbol" in work.columns else ""
    return BacktestResult(
        strategy_id=strategy.strategy_id,
        symbol=sym_name,
        initial_capital_inr=initial_capital_inr,
        final_equity_inr=round(final_equity, 2),
        metrics=metrics,
        trades=trades,
        equity_curve=equity_curve,
        monte_carlo=mc,
    )
