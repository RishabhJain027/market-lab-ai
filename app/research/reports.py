from __future__ import annotations

from dataclasses import asdict
from app.research.backtest import BacktestResult


def backtest_to_markdown(res: BacktestResult) -> str:
    m = res.metrics
    lines = [
        f"# Backtest Report — {res.strategy_id} ({res.symbol})",
        "",
        "## Summary Metrics",
        f"- Initial Capital: ₹{res.initial_capital_inr:,.2f}",
        f"- Final Equity: ₹{res.final_equity_inr:,.2f}",
        f"- Total Return: {m.total_return_pct:.2f}% (Buy & Hold Benchmark: {m.benchmark_return_pct:.2f}%)",
        f"- CAGR: {m.cagr_pct:.2f}%",
        f"- Max Drawdown: {m.max_drawdown_pct:.2f}% (Duration: {m.max_drawdown_duration_bars} bars)",
        f"- Sharpe / Sortino: {m.sharpe_ratio:.2f} / {m.sortino_ratio:.2f}",
        f"- Trade Count: {m.trade_count} | Win Rate: {m.win_rate_pct:.2f}% | Profit Factor: {m.profit_factor:.2f}",
        f"- Expectancy / Trade: ₹{m.expectancy_per_trade_inr:,.2f}",
        f"- Cost as % of Gross Edge: {m.cost_pct_of_gross_edge:.2f}%",
        f"- Worst Trade / 5th Pct Tail: ₹{m.worst_trade_inr:,.2f} / ₹{m.tail_loss_p05_inr:,.2f}",
        "",
        "## Monte Carlo Resampling",
        f"- Median Return (P50): {res.monte_carlo.get('p50_return_pct', 0.0):.2f}%",
        f"- P05 / P95 Return: {res.monte_carlo.get('p05_return_pct', 0.0):.2f}% / {res.monte_carlo.get('p95_return_pct', 0.0):.2f}%",
        f"- P95 Max Drawdown: {res.monte_carlo.get('p95_max_drawdown_pct', 0.0):.2f}%",
        "",
        "> Disclaimer: Historical simulation after estimated Indian statutory charges and slippage is not a forecast.",
    ]
    return "\n".join(lines)


def backtest_to_dict(res: BacktestResult) -> dict:
    return {
        "strategy_id": res.strategy_id,
        "symbol": res.symbol,
        "initial_capital_inr": res.initial_capital_inr,
        "final_equity_inr": res.final_equity_inr,
        "metrics": asdict(res.metrics),
        "monte_carlo": res.monte_carlo,
        "trades": [asdict(t) for t in res.trades],
        "equity_curve": res.equity_curve,
    }
