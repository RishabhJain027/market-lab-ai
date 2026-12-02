from __future__ import annotations

import pandas as pd

from app.data.schemas import SignalCandidate, SignalState
from app.strategies.base import StrategyContext, build_signal_candidate, compute_scorecard


class MeanReversionStrategy:
    """
    Strategy E — Range-Bound Mean Reversion (Separate smaller risk bucket).

    Only active in range-bound conditions (ADX < 24) when price z-score <= -1.6
    and reverses upward on a closed candle. Never runs in high-trend/event-gap days.
    """

    strategy_id = "mean_reversion_v1"
    strategy_version = "1.0.0"
    timeframe = "1d"
    is_intraday = False

    def evaluate(self, df: pd.DataFrame, ctx: StrategyContext) -> SignalCandidate | None:
        if df.empty or len(df) < 30:
            return None
        row = df.iloc[-1]
        prev = df.iloc[-2]
        if any(pd.isna(row.get(c)) for c in ("zscore_20", "adx_14", "rsi_14", "sma_20", "atr_14")):
            return None

        close = float(row["close"])
        open_ = float(row["open"])
        z = float(row["zscore_20"])
        adx = float(row["adx_14"])
        rsi = float(row["rsi_14"])
        sma20 = float(row["sma_20"])
        atr = float(row["atr_14"])
        gap_pct = abs(float(row.get("gap_pct", 0.0) or 0.0))

        range_regime = adx < 24.0
        oversold = z <= -1.5 and rsi <= 36.0
        reversal_candle = close > open_ or close > float(prev["close"])

        if not oversold:
            return None

        evidence = [f"zscore_20({z:.2f})", f"rsi_14({rsi:.1f})", f"adx_14({adx:.1f})"]
        if reversal_candle:
            evidence.append("bullish_reversal_close")

        block_reasons: list[str] = []
        if not range_regime:
            block_reasons.append("trending_regime_adx_too_high")
        if gap_pct >= 3.0:
            block_reasons.append("large_event_gap_detected")
        if ctx.high_impact_event:
            block_reasons.append("high_impact_event_risk")

        stop_loss = min(float(row["low"]), close - 1.2 * atr)
        risk = max(0.5, close - stop_loss)

        if block_reasons:
            status = SignalState.NO_TRADE
        elif range_regime and reversal_candle:
            status = SignalState.BUY_SETUP
        else:
            status = SignalState.WATCH

        scorecard = compute_scorecard(
            trend_score=45.0,
            momentum_score=65.0 if reversal_candle else 35.0,
            rel_vol_score=60.0,
            rs_score=45.0,
            vol_suitability_score=80.0 if range_regime else 25.0,
            setup_quality_score=78.0 if (range_regime and reversal_candle) else 45.0,
            event_risk_score=15.0 if (ctx.high_impact_event or gap_pct >= 3.0) else 80.0,
        )
        ts = pd.to_datetime(row["timestamp"], utc=True).to_pydatetime()
        return build_signal_candidate(
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            ctx=ctx,
            status=status,
            side="BUY",
            entry_price=close,
            entry_zone=(round(close * 0.995, 2), round(close * 1.003, 2)),
            stop_loss=stop_loss,
            stop_reason="Mean-reversion breakdown stop (below bar low / 1.2x ATR)",
            targets=[sma20, round(sma20 + 0.5 * atr, 2)],
            horizon="mean_reversion_2_6_sessions",
            forced_exit_rule="Exit at 20 SMA mean target, stop_loss, or 6 sessions max hold",
            scorecard=scorecard,
            evidence=evidence,
            invalidations=["adx_trend_expansion", "event_gap", "feed_stale"],
            data_timestamp=ts,
            block_reasons=block_reasons,
        )
