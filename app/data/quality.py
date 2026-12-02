from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

from app.core.calendar import ExchangeCalendar
from app.core.clock import Clock, default_clock
from app.data.schemas import (
    Candle,
    FeedMode,
    FreshnessState,
    InstrumentStatus,
    NormalizedQuote,
    QualityStatus,
)
from app.data.symbol_master import SymbolMaster


INTERVAL_TO_MINUTES = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "1h": 60,
    "1d": 1440,
}


@dataclass
class QualityReport:
    valid_candles: list[Candle] = field(default_factory=list)
    quarantined_candles: list[tuple[Candle, list[str]]] = field(default_factory=list)
    missing_bar_timestamps: list[datetime] = field(default_factory=list)
    duplicate_count: int = 0
    out_of_order_count: int = 0


class DataQualityGate:
    """Validates quotes and candles before any feature or strategy executes."""

    def __init__(
        self,
        symbol_master: SymbolMaster,
        calendar: ExchangeCalendar,
        clock: Clock = default_clock,
        stale_threshold_seconds: int = 90,
    ) -> None:
        self.symbol_master = symbol_master
        self.calendar = calendar
        self.clock = clock
        self.stale_threshold_seconds = stale_threshold_seconds
        self._seen_event_keys: set[str] = set()

    def reset_dedup_cache(self) -> None:
        self._seen_event_keys.clear()

    def compute_freshness(
        self,
        exchange_timestamp: datetime,
        feed_mode: FeedMode,
        exchange: str = "NSE",
        now: datetime | None = None,
    ) -> tuple[FreshnessState, bool]:
        now_utc = Clock.ensure_utc(now or self.clock.now_utc())
        ts_utc = Clock.ensure_utc(exchange_timestamp)

        if feed_mode == FeedMode.UNOFFICIAL:
            age = (now_utc - ts_utc).total_seconds()
            is_stale = age > self.stale_threshold_seconds
            return FreshnessState.UNOFFICIAL, is_stale

        if feed_mode == FeedMode.HISTORICAL:
            return FreshnessState.HISTORICAL, False

        session = self.calendar.get_session_info(now_utc, exchange=exchange)
        if not self.calendar.is_market_open(now_utc, exchange=exchange):
            return FreshnessState.MARKET_CLOSED, False

        age = (now_utc - ts_utc).total_seconds()
        if age > self.stale_threshold_seconds:
            return FreshnessState.STALE, True

        if feed_mode == FeedMode.DELAYED:
            return FreshnessState.DELAYED, False

        if feed_mode == FeedMode.REALTIME:
            return FreshnessState.LIVE, False

        return FreshnessState.STALE, True

    def validate_quote(
        self, quote: NormalizedQuote, now: datetime | None = None, check_duplicate: bool = True
    ) -> NormalizedQuote:
        notes: list[str] = []
        status = QualityStatus.VALID

        inst = self.symbol_master.get(quote.symbol, quote.exchange)
        if inst is None:
            notes.append(f"unknown_instrument:{quote.exchange}:{quote.symbol}")
            status = QualityStatus.INVALID
        elif inst.status != InstrumentStatus.ACTIVE:
            notes.append(f"instrument_not_active:{inst.status.value}")
            status = QualityStatus.INVALID

        # Price & volume sanity
        prices = [quote.ltp, quote.open, quote.high, quote.low, quote.previous_close]
        if any(p <= 0 for p in prices):
            notes.append("non_positive_price")
            status = QualityStatus.INVALID
        if quote.volume < 0:
            notes.append("negative_volume")
            status = QualityStatus.INVALID

        if quote.low > min(quote.open, quote.ltp) or quote.high < max(quote.open, quote.ltp) or quote.low > quote.high:
            notes.append("invalid_ohlc_envelope")
            status = QualityStatus.INVALID

        if quote.bid is not None and quote.ask is not None and quote.bid > quote.ask:
            notes.append("crossed_bid_ask")
            if status == QualityStatus.VALID:
                status = QualityStatus.WARNING

        if check_duplicate:
            dedup_key = quote.provider_event_id or (
                f"{quote.provider}:{quote.exchange}:{quote.symbol}:{quote.exchange_timestamp.isoformat()}"
            )
            if dedup_key in self._seen_event_keys:
                notes.append("duplicate_event")
                if status == QualityStatus.VALID:
                    status = QualityStatus.WARNING
            else:
                self._seen_event_keys.add(dedup_key)

        freshness, is_stale = self.compute_freshness(
            quote.exchange_timestamp, quote.feed_mode, quote.exchange, now=now
        )
        if is_stale and status == QualityStatus.VALID:
            notes.append("stale_feed")
            status = QualityStatus.WARNING

        return quote.model_copy(
            update={
                "freshness": freshness,
                "is_stale": is_stale,
                "quality_status": status,
                "quality_notes": notes,
            }
        )

    def validate_candles(
        self,
        candles: Iterable[Candle],
        now: datetime | None = None,
        detect_missing: bool = False,
    ) -> QualityReport:
        now_utc = Clock.ensure_utc(now or self.clock.now_utc())
        report = QualityReport()
        seen_keys: set[tuple[str, str, str, datetime]] = set()
        last_ts: datetime | None = None

        for candle in candles:
            reasons: list[str] = []
            ts_utc = Clock.ensure_utc(candle.timestamp)

            inst = self.symbol_master.get(candle.symbol, candle.exchange)
            if inst is None:
                reasons.append("unknown_instrument")
            elif inst.status != InstrumentStatus.ACTIVE:
                reasons.append(f"instrument_{inst.status.value.lower()}")

            if any(p <= 0 for p in (candle.open, candle.high, candle.low, candle.close)):
                reasons.append("non_positive_price")
            if candle.volume < 0:
                reasons.append("negative_volume")

            if (
                candle.low > min(candle.open, candle.close)
                or candle.high < max(candle.open, candle.close)
                or candle.low > candle.high
            ):
                reasons.append("impossible_ohlc")

            key = (candle.exchange, candle.symbol, candle.interval, ts_utc)
            if key in seen_keys:
                report.duplicate_count += 1
                reasons.append("duplicate_candle")

            if last_ts is not None and ts_utc < last_ts:
                report.out_of_order_count += 1
                reasons.append("out_of_order_timestamp")

            interval_mins = INTERVAL_TO_MINUTES.get(candle.interval, 1440)
            is_complete = self.calendar.is_candle_complete(ts_utc, interval_mins, now_utc)

            if reasons:
                quarantined = candle.model_copy(
                    update={"quality_status": QualityStatus.INVALID, "is_complete": is_complete}
                )
                report.quarantined_candles.append((quarantined, reasons))
            else:
                seen_keys.add(key)
                last_ts = ts_utc
                valid = candle.model_copy(
                    update={
                        "timestamp": ts_utc,
                        "quality_status": QualityStatus.VALID,
                        "is_complete": is_complete,
                    }
                )
                report.valid_candles.append(valid)

        if detect_missing and report.valid_candles:
            sample = report.valid_candles[0]
            interval_mins = INTERVAL_TO_MINUTES.get(sample.interval, 1440)
            if interval_mins < 1440:
                # Check expected intraday bars for each trading date present
                present_utc = {Clock.ensure_utc(c.timestamp) for c in report.valid_candles}
                dates = sorted({Clock.to_ist(c.timestamp).date() for c in report.valid_candles})
                for d in dates:
                    expected = self.calendar.expected_intraday_bars(d, interval_mins)
                    for bar_ist in expected:
                        bar_utc = Clock.ensure_utc(bar_ist)
                        if bar_utc <= now_utc and bar_utc not in present_utc:
                            report.missing_bar_timestamps.append(bar_utc)

        return report
