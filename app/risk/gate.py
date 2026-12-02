from __future__ import annotations

from app.core.calendar import ExchangeCalendar
from app.core.clock import Clock, default_clock
from app.data.schemas import (
    FreshnessState,
    Instrument,
    InstrumentStatus,
    QualityStatus,
    RiskDecision,
    SignalCandidate,
    SignalState,
)
from app.research.costs import compute_round_trip_cost
from app.risk.limits import PortfolioSnapshot, RiskLimits
from app.risk.sizing import calculate_position_size


class RiskGate:
    """
    Fail-closed Risk Gate.

    Every trade candidate passes through here before surfacing as actionable or entering
    the paper executor. Any exception or rule violation returns `BLOCK`, never `PASS`.
    """

    def __init__(
        self,
        limits: RiskLimits | None = None,
        calendar: ExchangeCalendar | None = None,
        clock: Clock = default_clock,
    ) -> None:
        self.limits = limits or RiskLimits.from_config()
        self.calendar = calendar or ExchangeCalendar()
        self.clock = clock

    def evaluate(
        self,
        signal: SignalCandidate,
        portfolio: PortfolioSnapshot,
        instrument: Instrument | None = None,
        is_intraday_strategy: bool = False,
        high_impact_event: bool = False,
        avg_daily_volume: float | None = None,
        allow_research_historical: bool = False,
    ) -> RiskDecision:
        now_utc = self.clock.now_utc()
        try:
            reasons: list[str] = []

            if self.limits.kill_switch_active or portfolio.kill_switch_active:
                reasons.append("kill_switch_active")

            if portfolio.daily_loss_locked:
                reasons.append("daily_loss_lock_active")

            daily_pnl = portfolio.realised_pnl_today_inr + portfolio.unrealised_pnl_inr
            max_loss_allowed = -(portfolio.equity_inr * self.limits.max_daily_loss_fraction)
            if daily_pnl <= max_loss_allowed:
                reasons.append(f"daily_loss_limit_breached({daily_pnl:.2f}<= {max_loss_allowed:.2f})")

            # Instrument & shorting checks
            if instrument is not None and instrument.status != InstrumentStatus.ACTIVE:
                reasons.append(f"instrument_status_{instrument.status.value.lower()}")

            if signal.side.upper() == "SELL" and signal.symbol.upper() not in portfolio.open_symbols:
                if not self.limits.allow_short_equity_cnc:
                    reasons.append("short_selling_disabled_for_cash_equity")

            # No averaging down
            if (
                not self.limits.allow_averaging_down
                and signal.side.upper() == "BUY"
                and signal.symbol.upper() in portfolio.open_symbols
            ):
                reasons.append("averaging_down_blocked_existing_position")

            # Data quality & freshness checks
            if signal.quality_status == QualityStatus.INVALID:
                reasons.append("invalid_data_quality")

            if self.limits.block_on_stale_data and signal.freshness == FreshnessState.STALE:
                reasons.append("stale_data_feed")

            if (
                not allow_research_historical
                and signal.freshness == FreshnessState.HISTORICAL
                and is_intraday_strategy
            ):
                reasons.append("intraday_blocked_on_historical_feed")

            if (
                self.limits.block_on_market_closed_intraday
                and is_intraday_strategy
                and not allow_research_historical
                and signal.freshness == FreshnessState.MARKET_CLOSED
            ):
                reasons.append("market_closed_for_intraday_entry")

            if self.limits.block_on_high_impact_event and high_impact_event:
                reasons.append("high_impact_event_block")

            if signal.status == SignalState.NO_TRADE:
                reasons.extend(signal.block_reasons or ["strategy_marked_no_trade"])

            if signal.risk_per_share <= 0:
                reasons.append("non_positive_risk_per_share")

            if portfolio.open_positions_count >= self.limits.max_open_positions and signal.side.upper() == "BUY":
                reasons.append(f"max_open_positions_reached({self.limits.max_open_positions})")

            # Risk budget selection (smaller bucket for mean reversion)
            risk_frac = (
                self.limits.mean_reversion_risk_fraction
                if "mean_reversion" in signal.strategy_id
                else self.limits.risk_per_trade_fraction
            )
            lot_size = instrument.lot_size if instrument else 1

            sizing = calculate_position_size(
                account_equity_inr=portfolio.equity_inr,
                available_cash_inr=portfolio.available_cash_inr,
                entry_price=signal.current_price,
                stop_price=signal.stop_loss,
                side=signal.side,
                risk_fraction=risk_frac,
                max_single_stock_allocation=self.limits.max_single_stock_allocation,
                avg_daily_volume=avg_daily_volume,
                max_liquidity_participation=self.limits.max_liquidity_participation,
                lot_size=lot_size,
            )

            if sizing.quantity <= 0:
                reasons.append(f"position_size_zero({sizing.limiting_factor})")

            # Total open planned risk limit
            projected_open_risk = portfolio.open_planned_risk_inr + sizing.planned_loss_inr
            max_open_risk = portfolio.equity_inr * self.limits.max_total_open_risk_fraction
            if projected_open_risk > max_open_risk:
                reasons.append(
                    f"max_total_open_risk_exceeded({projected_open_risk:.2f}>{max_open_risk:.2f})"
                )

            # Sector concentration limit
            if instrument is not None and instrument.sector != "UNKNOWN":
                cur_sec_val = portfolio.sector_exposure_inr.get(instrument.sector, 0.0)
                if portfolio.equity_inr > 0:
                    new_sec_pct = (cur_sec_val + sizing.position_value_inr) / portfolio.equity_inr
                    if new_sec_pct > self.limits.max_sector_allocation:
                        reasons.append(
                            f"sector_concentration_exceeded({instrument.sector}:{new_sec_pct:.2%})"
                        )

            product = "MIS" if is_intraday_strategy else "CNC"
            target_ref = signal.targets[0] if signal.targets else signal.current_price
            charges, slippage = compute_round_trip_cost(
                signal.current_price, target_ref, max(1, sizing.quantity), product=product
            )

            # Deduplicate reasons preserving order
            uniq_reasons = list(dict.fromkeys(reasons))
            approved = len(uniq_reasons) == 0
            return RiskDecision(
                approved=approved,
                decision="PASS" if approved else "BLOCK",
                reasons=uniq_reasons,
                adjusted_qty=sizing.quantity if approved else 0,
                max_planned_loss_inr=sizing.planned_loss_inr if approved else 0.0,
                estimated_charges_inr=round(charges + slippage, 2),
                checked_at=now_utc,
            )
        except Exception as exc:
            # Fail-closed mandate: risk engine error MUST return BLOCK, never PASS
            return RiskDecision(
                approved=False,
                decision="BLOCK",
                reasons=[f"risk_engine_exception:{type(exc).__name__}:{exc}"],
                adjusted_qty=0,
                max_planned_loss_inr=0.0,
                estimated_charges_inr=0.0,
                checked_at=now_utc,
            )
