from __future__ import annotations

import pandas as pd

from app.data.schemas import SignalCandidate, SignalState
from app.features.order_blocks import compute_smc_analysis
from app.strategies.base import StrategyContext, build_signal_candidate, compute_scorecard


class OrderBlockSMCStrategy:
    """
    Order-Block & Smart Money Concepts (SMC) Strategy (`order_block_smc_v1`).

    Integrates Order-Block.com & market-lab SMC rules transparently:
    - Detects unbroken Bullish/Bearish Order Blocks formed prior to BOS/CHoCH.
    - Checks Discount/Premium alignment, Fair Value Gap (FVG) confluence, and liquidity sweeps.
    - Emits BUY_SETUP when price taps/reacts inside or near a Bullish OB with bullish bias/sweep.
    - Emits SELL_SETUP when bearish structure / Bearish OB rejection occurs in Premium.
    - Emits WATCH when price approaches an active OB within 2.0%.
    """

    strategy_id = "order_block_smc_v1"
    strategy_version = "1.0.0"
    timeframe = "1d"
    is_intraday = False

    def evaluate(self, df: pd.DataFrame, ctx: StrategyContext) -> SignalCandidate | None:
        if df.empty or len(df) < 40:
            return None

        smc = compute_smc_analysis(df, swing_n=3, lookback=220)
        row = df.iloc[-1]
        close = float(row["close"])
        open_ = float(row["open"])
        low = float(row["low"])
        high = float(row["high"])
        atr = float(row["atr_14"]) if pd.notna(row.get("atr_14")) else close * 0.015
        rel_vol = float(row.get("rel_volume", 1.0) or 1.0)

        bull_obs = [ob for ob in smc.active_order_blocks if ob.direction == 1]
        bear_obs = [ob for ob in smc.active_order_blocks if ob.direction == -1]
        bull_fvgs = [f for f in smc.active_fvgs if f.direction == 1]
        bear_fvgs = [f for f in smc.active_fvgs if f.direction == -1]

        bull_sweep = any("Bullish Liquidity Sweep" in s or "Spring" in s for s in smc.sweeps)
        bear_sweep = any("Bearish Liquidity Sweep" in s or "Fakeout" in s for s in smc.sweeps)

        # Check bullish OB mitigation / tap
        active_bull_ob = None
        for ob in bull_obs:
            # Tapped or within 1.5% above OB
            if low <= ob.hi * 1.012 and close >= ob.lo * 0.99:
                active_bull_ob = ob
                break

        # Check bearish OB tap
        active_bear_ob = None
        for ob in bear_obs:
            if high >= ob.lo * 0.988 and close <= ob.hi * 1.01:
                active_bear_ob = ob
                break

        ts = pd.to_datetime(row["timestamp"], utc=True).to_pydatetime()

        if active_bull_ob is not None and (close >= open_ or bull_sweep or smc.bias == "BULLISH"):
            ob = active_bull_ob
            stop_loss = min(ob.lo - 0.3 * atr, close - 1.5 * atr)
            risk = max(0.5, close - stop_loss)
            t1 = smc.swing_high if (smc.swing_high and smc.swing_high > close + risk) else (close + 1.8 * risk)
            t2 = max(t1 + 0.8 * risk, close + 2.8 * risk)
            evidence = [
                f"bullish_ob_tap([{ob.lo:.2f}-{ob.hi:.2f}])",
                f"structure_bias={smc.bias}",
                f"zone={smc.premium_discount_zone}",
            ]
            if bull_fvgs:
                evidence.append(f"fvg_confluence([{bull_fvgs[0].lo:.2f}-{bull_fvgs[0].hi:.2f}])")
            if bull_sweep:
                evidence.append("bullish_liquidity_sweep")

            block_reasons: list[str] = []
            if ctx.high_impact_event:
                block_reasons.append("high_impact_event_risk")
            if ctx.nifty_regime == "BEARISH_PRESSURE" and smc.bias != "BULLISH":
                block_reasons.append("index_regime_adverse")

            is_confirmed = (close > open_ or bull_sweep) and (smc.premium_discount_zone in {"DISCOUNT", "EQUILIBRIUM"} or smc.bias == "BULLISH")
            status = (
                SignalState.NO_TRADE if block_reasons
                else (SignalState.BUY_SETUP if is_confirmed else SignalState.WATCH)
            )
            scorecard = compute_scorecard(
                trend_score=85.0 if smc.bias == "BULLISH" else 55.0,
                momentum_score=78.0 if close > open_ else 50.0,
                rel_vol_score=min(100.0, rel_vol * 58.0),
                rs_score=65.0 + ctx.sector_rs_20d * 2.0,
                vol_suitability_score=80.0,
                setup_quality_score=90.0 if (bull_fvgs or bull_sweep) else 75.0,
                event_risk_score=20.0 if ctx.high_impact_event else 85.0,
            )
            return build_signal_candidate(
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                ctx=ctx,
                status=status,
                side="BUY",
                entry_price=close,
                entry_zone=(ob.eq_50, ob.hi),
                stop_loss=stop_loss,
                stop_reason=f"Below Bullish Order Block ({ob.lo:.2f}) minus 0.3x ATR buffer",
                targets=[t1, t2],
                horizon="smc_swing_5_20_sessions",
                forced_exit_rule="Invalidate on daily close below Bullish Order Block low",
                scorecard=scorecard,
                evidence=evidence,
                invalidations=[f"close_below_ob_low({ob.lo:.2f})", "bearish_CHoCH", "feed_stale"],
                data_timestamp=ts,
                block_reasons=block_reasons,
            )

        if active_bear_ob is not None and (close < open_ or bear_sweep or smc.bias == "BEARISH"):
            ob = active_bear_ob
            stop_loss = max(ob.hi + 0.3 * atr, close + 1.5 * atr)
            risk = max(0.5, stop_loss - close)
            t1 = smc.swing_low if (smc.swing_low and smc.swing_low < close - risk) else max(1.0, close - 1.8 * risk)
            t2 = max(1.0, min(t1, close - 2.8 * risk))
            evidence = [
                f"bearish_ob_rejection([{ob.lo:.2f}-{ob.hi:.2f}])",
                f"structure_bias={smc.bias}",
                f"zone={smc.premium_discount_zone}",
            ]
            if bear_fvgs:
                evidence.append(f"bear_fvg([{bear_fvgs[0].lo:.2f}-{bear_fvgs[0].hi:.2f}])")
            if bear_sweep:
                evidence.append("bearish_liquidity_sweep")

            scorecard = compute_scorecard(
                trend_score=80.0 if smc.bias == "BEARISH" else 50.0,
                momentum_score=75.0 if close < open_ else 45.0,
                rel_vol_score=min(100.0, rel_vol * 55.0),
                rs_score=50.0,
                vol_suitability_score=78.0,
                setup_quality_score=85.0 if (bear_fvgs or bear_sweep) else 72.0,
                event_risk_score=80.0,
            )
            return build_signal_candidate(
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                ctx=ctx,
                status=SignalState.SELL_SETUP,
                side="SELL",
                entry_price=close,
                entry_zone=(ob.lo, ob.eq_50),
                stop_loss=stop_loss,
                stop_reason=f"Above Bearish Order Block ({ob.hi:.2f}) plus 0.3x ATR buffer",
                targets=[t1, t2],
                horizon="smc_exit_or_short_hedge",
                forced_exit_rule="Exit/reduce holding if price rejects Bearish OB; CNC shorting blocked unless holding",
                scorecard=scorecard,
                evidence=evidence,
                invalidations=[f"close_above_ob_high({ob.hi:.2f})", "bullish_BOS"],
                data_timestamp=ts,
            )

        # Otherwise emit WATCH if price is within 2.5% of nearest Bullish OB
        if bull_obs and abs(bull_obs[0].dist_pct) <= 2.5:
            ob = bull_obs[0]
            stop_loss = ob.lo - 0.3 * atr
            risk = max(0.5, close - stop_loss)
            scorecard = compute_scorecard(65, 55, 55, 60, 75, 68, 80)
            return build_signal_candidate(
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                ctx=ctx,
                status=SignalState.WATCH,
                side="BUY",
                entry_price=close,
                entry_zone=(ob.eq_50, ob.hi),
                stop_loss=stop_loss,
                stop_reason=f"Approaching Bullish OB [{ob.lo:.2f}-{ob.hi:.2f}] ({ob.dist_pct:+.2f}%)",
                targets=[close + 1.8 * risk, close + 2.8 * risk],
                horizon="smc_watch_pullback",
                forced_exit_rule="Wait for tap into Bullish OB and bullish reaction candle",
                scorecard=scorecard,
                evidence=[f"approaching_bullish_ob({ob.dist_pct:+.2f}%)", f"bias={smc.bias}"],
                invalidations=[f"close_below_ob_low({ob.lo:.2f})"],
                data_timestamp=ts,
            )

        return None
