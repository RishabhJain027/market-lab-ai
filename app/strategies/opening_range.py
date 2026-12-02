from __future__ import annotations

import pandas as pd

from app.core.clock import Clock
from app.data.schemas import SignalCandidate, SignalState
from app.strategies.base import StrategyContext, build_signal_candidate, compute_scorecard


class OpeningRangeBreakoutStrategy:
    """
    Strategy B — Opening Range Breakout (5m intraday).

    Uses completed 5-minute candles on the current IST trading day:
    - Opening range = first 3 completed 5m candles (09:15–09:30 IST).
    - Trigger when a subsequent completed candle closes above ORH with relative volume >= 1.2x.
    - Mandatory intraday square-off at 15:15 IST (no overnight carry).
    """

    strategy_id = "opening_range_breakout_v1"
    strategy_version = "1.0.0"
    timeframe = "5m"
    is_intraday = True

    def evaluate(self, df: pd.DataFrame, ctx: StrategyContext) -> SignalCandidate | None:
        if df.empty or len(df) < 5:
            return None

        work = df.copy()
        work["_ist"] = pd.to_datetime(work["timestamp"], utc=True).dt.tz_convert("Asia/Kolkata")
        latest_date = work["_ist"].dt.date.iloc[-1]
        day_df = work[work["_ist"].dt.date == latest_date].reset_index(drop=True)
        if len(day_df) < 4:
            return None

        # Opening range: first 3 completed 5m bars (15 minutes)
        or_bars = day_df.iloc[:3]
        orh = float(or_bars["high"].max())
        orl = float(or_bars["low"].min())
        or_width = orh - orl
        if or_width <= 0:
            return None

        row = day_df.iloc[-1]
        close = float(row["close"])
        atr = float(row["atr_14"]) if pd.notna(row.get("atr_14")) else or_width
        rel_vol = float(row.get("rel_volume_tod", row.get("rel_volume", 1.0)) or 1.0)
        vwap = float(row["vwap"]) if pd.notna(row.get("vwap")) else close

        bar_time_ist = row["_ist"].time()
        late_cutoff = bar_time_ist.hour > 14 or (bar_time_ist.hour == 14 and bar_time_ist.minute >= 45)

        breakout = close > orh and close > vwap
        too_extended = (close - orh) > 1.5 * atr
        vol_ok = rel_vol >= 1.2

        evidence: list[str] = []
        block_reasons: list[str] = []
        invalidations = ["close_back_inside_opening_range", "feed_stale", "mandatory_1515_ist_exit"]

        if breakout:
            evidence.append(f"completed_5m_close_above_ORH({orh:.2f})")
        if close > vwap:
            evidence.append("above_session_vwap")
        if vol_ok:
            evidence.append(f"relative_volume_confirmed({rel_vol:.2f}x)")

        if late_cutoff:
            block_reasons.append("after_intraday_entry_cutoff_1445_ist")
        if too_extended:
            block_reasons.append("breakout_too_extended_above_ORH")
        if ctx.nifty_regime == "BEARISH_PRESSURE":
            block_reasons.append("index_regime_adverse")
        if ctx.high_impact_event:
            block_reasons.append("high_impact_event_risk")

        stop_loss = max(orl, close - 1.2 * atr)
        if stop_loss >= close:
            stop_loss = close - max(0.5 * or_width, atr * 0.8)
        risk = close - stop_loss
        target1 = close + 1.5 * risk
        target2 = close + 2.5 * risk

        if block_reasons and breakout:
            status = SignalState.NO_TRADE
        elif breakout and vol_ok and not block_reasons:
            status = SignalState.BUY_SETUP
        elif close >= orh * 0.997:
            status = SignalState.WATCH
        else:
            return None

        scorecard = compute_scorecard(
            trend_score=80.0 if close > vwap else 45.0,
            momentum_score=85.0 if breakout else 50.0,
            rel_vol_score=min(100.0, rel_vol * 55.0),
            rs_score=65.0 + ctx.sector_rs_20d * 2.0,
            vol_suitability_score=80.0 if not too_extended else 30.0,
            setup_quality_score=85.0 if (breakout and vol_ok) else 55.0,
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
            entry_zone=(orh, round(orh + 0.3 * atr, 2)),
            stop_loss=stop_loss,
            stop_reason="Opening range low / 1.2x ATR boundary",
            targets=[target1, target2],
            horizon="intraday_same_session",
            forced_exit_rule="Mandatory intraday square-off at 15:15 IST; no overnight carry",
            scorecard=scorecard,
            evidence=evidence,
            invalidations=invalidations,
            data_timestamp=ts,
            block_reasons=block_reasons,
        )
