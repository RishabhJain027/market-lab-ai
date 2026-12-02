from __future__ import annotations

import pandas as pd

from app.data.schemas import SignalCandidate, SignalState
from app.strategies.base import StrategyContext, build_signal_candidate, compute_scorecard


class RelativeStrengthMomentumStrategy:
    """
    Strategy D — Relative-Strength Momentum (Daily Swing).

    Stock outperforms NIFTY 50 over 20d/60d and breaks prior 20-day high with volume >= 1.2x.
    """

    strategy_id = "relative_strength_momentum_v1"
    strategy_version = "1.0.0"
    timeframe = "1d"
    is_intraday = False

    def evaluate(self, df: pd.DataFrame, ctx: StrategyContext) -> SignalCandidate | None:
        if df.empty or len(df) < 60:
            return None
        row = df.iloc[-1]
        if pd.isna(row.get("prior_20_high")) or pd.isna(row.get("atr_14")):
            return None

        close = float(row["close"])
        prior_20_high = float(row["prior_20_high"])
        atr = float(row["atr_14"])
        rel_vol = float(row.get("rel_volume", 1.0) or 1.0)
        rs20 = float(row.get("rs_nifty_20d", 0.0) or 0.0)
        rs60 = float(row.get("rs_nifty_60d", 0.0) or 0.0)

        outperforming = rs20 > 1.5 and rs60 > 2.0
        breakout = close > prior_20_high
        near_breakout = close >= prior_20_high * 0.985
        vol_ok = rel_vol >= 1.15

        if not (outperforming and near_breakout):
            return None

        evidence = [f"rs_nifty_20d({rs20:+.2f}%)", f"rs_nifty_60d({rs60:+.2f}%)"]
        if breakout:
            evidence.append(f"20d_high_breakout({prior_20_high:.2f})")
        if vol_ok:
            evidence.append(f"volume_expansion({rel_vol:.2f}x)")

        block_reasons: list[str] = []
        if ctx.high_impact_event:
            block_reasons.append("high_impact_event_risk")
        if ctx.nifty_regime == "BEARISH_PRESSURE":
            block_reasons.append("index_regime_adverse")

        stop_loss = max(float(row.get("prior_10_low") or (close - 2.0 * atr)), close - 2.0 * atr)
        risk = max(0.5, close - stop_loss)

        if block_reasons:
            status = SignalState.NO_TRADE
        elif breakout and vol_ok:
            status = SignalState.BUY_SETUP
        else:
            status = SignalState.WATCH

        scorecard = compute_scorecard(
            trend_score=88.0 if breakout else 70.0,
            momentum_score=85.0,
            rel_vol_score=min(100.0, rel_vol * 55.0),
            rs_score=min(100.0, 60.0 + rs20 * 3.0),
            vol_suitability_score=75.0,
            setup_quality_score=88.0 if (breakout and vol_ok) else 60.0,
            event_risk_score=15.0 if ctx.high_impact_event else 85.0,
        )
        ts = pd.to_datetime(row["timestamp"], utc=True).to_pydatetime()
        return build_signal_candidate(
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            ctx=ctx,
            status=status,
            side="BUY",
            entry_price=close,
            entry_zone=(prior_20_high, round(close * 1.008, 2)),
            stop_loss=stop_loss,
            stop_reason="Prior 10-bar swing low / 2.0x ATR trailing stop",
            targets=[close + 1.5 * risk, close + 3.0 * risk],
            horizon="swing_10_30_sessions",
            forced_exit_rule="Exit on close below 20 EMA or stop_loss",
            scorecard=scorecard,
            evidence=evidence,
            invalidations=["failed_breakout_close_below_prior_20_high", "high_impact_event"],
            data_timestamp=ts,
            block_reasons=block_reasons,
        )
