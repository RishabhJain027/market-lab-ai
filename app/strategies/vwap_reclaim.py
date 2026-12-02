from __future__ import annotations

import pandas as pd

from app.data.schemas import SignalCandidate, SignalState
from app.strategies.base import StrategyContext, build_signal_candidate, compute_scorecard


class VwapReclaimStrategy:
    """
    Strategy C — VWAP Reclaim (5m intraday).

    Triggers when price traded below VWAP in the prior 1-3 bars and reclaims above VWAP
    on a completed candle with relative volume confirmation.
    """

    strategy_id = "vwap_reclaim_v1"
    strategy_version = "1.0.0"
    timeframe = "5m"
    is_intraday = True

    def evaluate(self, df: pd.DataFrame, ctx: StrategyContext) -> SignalCandidate | None:
        if df.empty or len(df) < 10:
            return None
        row = df.iloc[-1]
        prev = df.iloc[-2]
        if pd.isna(row.get("vwap")) or pd.isna(prev.get("vwap")):
            return None

        close = float(row["close"])
        low = float(row["low"])
        vwap = float(row["vwap"])
        prev_close = float(prev["close"])
        prev_vwap = float(prev["vwap"])
        atr = float(row["atr_14"]) if pd.notna(row.get("atr_14")) else close * 0.005
        rel_vol = float(row.get("rel_volume_tod", row.get("rel_volume", 1.0)) or 1.0)

        reclaimed = prev_close <= prev_vwap and close > vwap
        if not reclaimed and not (low < vwap <= close):
            return None

        vol_ok = rel_vol >= 1.0
        stop_loss = min(low, float(prev["low"])) - 0.3 * atr
        risk = close - stop_loss
        if risk <= 0 or (risk / close) > 0.025:
            block_reasons = ["excessive_stop_distance"]
            status = SignalState.NO_TRADE
        elif ctx.high_impact_event:
            block_reasons = ["high_impact_event_risk"]
            status = SignalState.NO_TRADE
        elif vol_ok:
            block_reasons = []
            status = SignalState.BUY_SETUP
        else:
            block_reasons = []
            status = SignalState.WATCH

        evidence = ["price_reclaimed_session_vwap_on_closed_bar"]
        if vol_ok:
            evidence.append(f"volume_confirmed({rel_vol:.2f}x)")

        scorecard = compute_scorecard(
            trend_score=72.0,
            momentum_score=75.0,
            rel_vol_score=min(100.0, rel_vol * 55.0),
            rs_score=60.0 + ctx.sector_rs_20d * 2.0,
            vol_suitability_score=78.0,
            setup_quality_score=80.0 if vol_ok else 55.0,
            event_risk_score=20.0 if ctx.high_impact_event else 85.0,
        )
        ts = pd.to_datetime(row["timestamp"], utc=True).to_pydatetime()
        return build_signal_candidate(
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            ctx=ctx,
            status=status,
            side="BUY",
            entry_price=close,
            entry_zone=(vwap, round(close * 1.002, 2)),
            stop_loss=stop_loss,
            stop_reason="Below VWAP reclaim swing low minus 0.3x ATR buffer",
            targets=[close + 1.5 * max(0.5, risk), close + 2.5 * max(0.5, risk)],
            horizon="intraday_same_session",
            forced_exit_rule="Exit on 5m close below VWAP or mandatory 15:15 IST square-off",
            scorecard=scorecard,
            evidence=evidence,
            invalidations=["close_below_vwap", "feed_stale"],
            data_timestamp=ts,
            block_reasons=block_reasons,
        )
