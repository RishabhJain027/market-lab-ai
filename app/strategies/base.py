from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
import uuid
import pandas as pd

from app.core.clock import default_clock
from app.data.schemas import (
    FeedMode,
    FreshnessState,
    QualityStatus,
    ScorecardBreakdown,
    SignalCandidate,
    SignalState,
    round_to_tick,
)


@dataclass
class StrategyContext:
    exchange: str
    symbol: str
    timeframe: str
    source: str
    feed_mode: FeedMode
    freshness: FreshnessState
    quality_status: QualityStatus
    tick_size: float = 0.05
    nifty_regime: str = "NEUTRAL"
    sector_rs_20d: float = 0.0
    high_impact_event: bool = False


class BaseStrategy(Protocol):
    strategy_id: str
    strategy_version: str
    timeframe: str
    is_intraday: bool

    def evaluate(self, df: pd.DataFrame, ctx: StrategyContext) -> SignalCandidate | None: ...


def compute_scorecard(
    trend_score: float,
    momentum_score: float,
    rel_vol_score: float,
    rs_score: float,
    vol_suitability_score: float,
    setup_quality_score: float,
    event_risk_score: float,
) -> ScorecardBreakdown:
    """
    Transparent heuristic scorecard using Section 10 weights:
    20% trend + 15% momentum + 15% rel_vol + 15% rs + 10% volatility + 15% setup + 10% event.
    Each component is clamped to [0, 100]. Total is a ranking heuristic, NOT profit probability.
    """
    clamp = lambda x: max(0.0, min(100.0, float(x)))
    t = clamp(trend_score)
    m = clamp(momentum_score)
    rv = clamp(rel_vol_score)
    rs = clamp(rs_score)
    vs = clamp(vol_suitability_score)
    sq = clamp(setup_quality_score)
    er = clamp(event_risk_score)
    total = round(
        0.20 * t + 0.15 * m + 0.15 * rv + 0.15 * rs + 0.10 * vs + 0.15 * sq + 0.10 * er,
        2,
    )
    return ScorecardBreakdown(
        trend_alignment=round(t, 1),
        momentum=round(m, 1),
        relative_volume=round(rv, 1),
        relative_strength=round(rs, 1),
        volatility_suitability=round(vs, 1),
        setup_quality=round(sq, 1),
        event_news_risk=round(er, 1),
        total_score=total,
    )


def build_signal_candidate(
    strategy_id: str,
    strategy_version: str,
    ctx: StrategyContext,
    status: SignalState,
    side: str,
    entry_price: float,
    entry_zone: tuple[float, float],
    stop_loss: float,
    stop_reason: str,
    targets: list[float],
    horizon: str,
    forced_exit_rule: str,
    scorecard: ScorecardBreakdown,
    evidence: list[str],
    invalidations: list[str],
    data_timestamp: datetime,
    block_reasons: list[str] | None = None,
) -> SignalCandidate:
    tick = ctx.tick_size or 0.05
    ep = round_to_tick(entry_price, tick)
    sl = round_to_tick(stop_loss, tick)
    ez = (round_to_tick(entry_zone[0], tick), round_to_tick(entry_zone[1], tick))
    tgts = [round_to_tick(t, tick) for t in targets]

    risk_per_share = (ep - sl) if side == "BUY" else (sl - ep)
    if risk_per_share <= 0:
        status = SignalState.NO_TRADE
        block_reasons = list(block_reasons or []) + ["non_positive_risk_per_share"]
        reward_risk = 0.0
    else:
        primary_target = tgts[0] if tgts else ep
        reward = (primary_target - ep) if side == "BUY" else (ep - primary_target)
        reward_risk = round(max(0.0, reward / risk_per_share), 2)

    return SignalCandidate(
        signal_id=f"{strategy_id}_{ctx.symbol}_{uuid.uuid4().hex[:8]}",
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        exchange=ctx.exchange,
        symbol=ctx.symbol,
        side=side,
        status=status,
        timeframe=ctx.timeframe,
        current_price=ep,
        entry_zone=ez,
        stop_loss=sl,
        stop_reason=stop_reason,
        targets=tgts,
        risk_per_share=round(max(0.0, risk_per_share), 4),
        reward_risk=reward_risk,
        horizon=horizon,
        forced_exit_rule=forced_exit_rule,
        scorecard=scorecard,
        evidence=evidence,
        invalidations=invalidations,
        block_reasons=block_reasons or [],
        data_timestamp=data_timestamp,
        source=ctx.source,
        feed_mode=ctx.feed_mode,
        freshness=ctx.freshness,
        quality_status=ctx.quality_status,
        created_at=default_clock.now_utc(),
    )
