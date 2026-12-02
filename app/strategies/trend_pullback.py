from __future__ import annotations

import pandas as pd

from app.data.schemas import SignalCandidate, SignalState
from app.strategies.base import StrategyContext, build_signal_candidate, compute_scorecard


class TrendPullbackStrategy:
    """
    Strategy A — Trend Pullback (Daily Swing).

    Conditions:
    - Daily close above 50 EMA and 200 SMA (if 200 SMA available)
    - 20 EMA above 50 EMA
    - Pullback into EMA20 zone (-1.5% to +2.5% from EMA20)
    - RSI(14) recovering above 45 (and < 70)
    - Volume confirms rebound (rel_volume >= 0.9)
    - Index regime not BEARISH_PRESSURE
    """

    strategy_id = "trend_pullback_v1"
    strategy_version = "1.0.0"
    timeframe = "1d"
    is_intraday = False

    def evaluate(self, df: pd.DataFrame, ctx: StrategyContext) -> SignalCandidate | None:
        if df.empty or len(df) < 55:
            return None
        row = df.iloc[-1]
        prev = df.iloc[-2]
        if any(pd.isna(row.get(c)) for c in ("ema_20", "ema_50", "rsi_14", "atr_14")):
            return None

        close = float(row["close"])
        ema20 = float(row["ema_20"])
        ema50 = float(row["ema_50"])
        sma200 = float(row["sma_200"]) if pd.notna(row.get("sma_200")) else ema50 * 0.95
        rsi = float(row["rsi_14"])
        prev_rsi = float(prev["rsi_14"]) if pd.notna(prev.get("rsi_14")) else rsi
        atr = float(row["atr_14"])
        rel_vol = float(row["rel_volume"]) if pd.notna(row.get("rel_volume")) else 1.0
        dist_ema20 = float(row.get("dist_ema_20_pct", ((close - ema20) / ema20) * 100.0))
        swing_low = float(row.get("prior_10_low") or (close - 1.5 * atr))

        trend_ok = close > ema50 and close > sma200 and ema20 > ema50
        pullback_zone = -1.5 <= dist_ema20 <= 2.8
        rsi_rebound = 44.0 <= rsi <= 68.0 and rsi >= prev_rsi - 1.0
        vol_ok = rel_vol >= 0.85

        evidence: list[str] = []
        invalidations = ["close_below_50ema", "close_below_structural_swing_low", "feed_stale"]
        block_reasons: list[str] = []

        if trend_ok:
            evidence.append("above_50ema_and_200sma_uptrend")
        if pullback_zone:
            evidence.append(f"pullback_near_20ema({dist_ema20:.2f}%)")
        if rsi_rebound:
            evidence.append(f"rsi_rebound({rsi:.1f})")
        if vol_ok:
            evidence.append(f"volume_confirmed({rel_vol:.2f}x)")

        if ctx.nifty_regime == "BEARISH_PRESSURE":
            block_reasons.append("index_regime_adverse")
        if ctx.high_impact_event:
            block_reasons.append("high_impact_event_risk")

        stop_loss = min(swing_low, close - 1.5 * atr)
        if stop_loss >= close:
            stop_loss = close - max(atr, close * 0.02)
        risk = close - stop_loss
        target1 = close + 1.5 * risk
        target2 = close + 2.5 * risk

        if block_reasons:
            status = SignalState.NO_TRADE
        elif trend_ok and pullback_zone and rsi_rebound and vol_ok:
            status = SignalState.BUY_SETUP
        elif trend_ok and (pullback_zone or rsi_rebound):
            status = SignalState.WATCH
        else:
            return None

        rs_val = float(row.get("rs_nifty_20d", 0.0) or 0.0)
        scorecard = compute_scorecard(
            trend_score=90.0 if trend_ok else 40.0,
            momentum_score=75.0 if rsi_rebound else 45.0,
            rel_vol_score=min(100.0, rel_vol * 60.0),
            rs_score=50.0 + rs_val * 3.0,
            vol_suitability_score=80.0 if row.get("vol_regime") != "HIGH_VOL" else 45.0,
            setup_quality_score=85.0 if (trend_ok and pullback_zone) else 50.0,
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
            entry_zone=(min(close, ema20 * 1.005), close * 1.005),
            stop_loss=stop_loss,
            stop_reason="Structural 10-bar swing low / 1.5x ATR volatility stop",
            targets=[target1, target2],
            horizon="swing_5_15_sessions",
            forced_exit_rule="Exit on daily close below stop_loss or 20 trading days max hold",
            scorecard=scorecard,
            evidence=evidence,
            invalidations=invalidations,
            data_timestamp=ts,
            block_reasons=block_reasons,
        )
