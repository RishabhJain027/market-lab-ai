from __future__ import annotations

from datetime import date, datetime, timezone
import pandas as pd
import pytest

from app.core.calendar import ExchangeCalendar, MarketSessionState
from app.core.clock import IST, Clock
from app.core.logging import redact_secrets
from app.data.corporate_actions import adjust_ohlcv_for_actions
from app.data.quality import DataQualityGate
from app.data.schemas import (
    Candle,
    CorporateAction,
    FeedMode,
    FreshnessState,
    InstrumentStatus,
    NormalizedQuote,
    QualityStatus,
    round_to_tick,
)
from app.data.symbol_master import SymbolMaster


def test_clock_and_secret_redaction():
    naive = datetime(2026, 12, 2, 10, 0)
    with pytest.raises(ValueError):
        Clock.ensure_utc(naive)

    utc_dt = datetime(2026, 12, 2, 4, 0, tzinfo=timezone.utc)
    ist_dt = Clock.to_ist(utc_dt)
    assert ist_dt.hour == 9 and ist_dt.minute == 30

    msg = "Connecting with access_token=secret123456789 and Bearer abcdefghijk"
    red = redact_secrets(msg)
    assert "secret123456789" not in red
    assert "abcdefghijk" not in red


def test_exchange_calendar_sessions_and_holidays():
    cal = ExchangeCalendar()
    # Republic Day holiday
    hol_dt = datetime(2026, 1, 26, 11, 0, tzinfo=IST)
    assert cal.get_session_info(hol_dt).state == MarketSessionState.HOLIDAY
    assert not cal.is_market_open(hol_dt)

    # Regular session weekday (2026-12-02 is Wednesday)
    reg_dt = datetime(2026, 12, 2, 10, 30, tzinfo=IST)
    assert cal.get_session_info(reg_dt).state == MarketSessionState.REGULAR
    assert cal.is_market_open(reg_dt)
    assert cal.is_intraday_entry_allowed(reg_dt)

    # After 14:45 IST intraday entry cutoff
    late_dt = datetime(2026, 12, 2, 14, 50, tzinfo=IST)
    assert cal.is_market_open(late_dt)
    assert not cal.is_intraday_entry_allowed(late_dt)

    # Pre-open
    pre_dt = datetime(2026, 12, 2, 9, 5, tzinfo=IST)
    assert cal.get_session_info(pre_dt).state == MarketSessionState.PRE_OPEN

    # Candle completeness check
    bar_start = datetime(2026, 12, 2, 9, 15, tzinfo=IST)
    assert not cal.is_candle_complete(bar_start, 5, datetime(2026, 12, 2, 9, 18, tzinfo=IST))
    assert cal.is_candle_complete(bar_start, 5, datetime(2026, 12, 2, 9, 20, tzinfo=IST))


def test_tick_rounding_and_split_adjustment():
    assert round_to_tick(1310.13, 0.05) == 1310.15
    assert round_to_tick(1310.12, 0.05) == 1310.10

    df = pd.DataFrame([
        {"timestamp": "2026-06-01T09:15:00+05:30", "open": 1000.0, "high": 1050.0, "low": 990.0, "close": 1020.0, "volume": 1000},
        {"timestamp": "2026-06-02T09:15:00+05:30", "open": 204.0, "high": 210.0, "low": 200.0, "close": 208.0, "volume": 5000},
    ])
    actions = [
        CorporateAction(
            exchange="NSE",
            symbol="TEST",
            action_type="SPLIT",
            ex_date=date(2026, 6, 2),
            ratio_numerator=5.0,
            ratio_denominator=1.0,
        )
    ]
    adj = adjust_ohlcv_for_actions(df, actions)
    assert adj.iloc[0]["close"] == pytest.approx(204.0)
    assert adj.iloc[0]["volume"] == 5000
    assert adj.iloc[1]["close"] == pytest.approx(208.0)


def test_data_quality_gate_rejects_bad_bars_and_stale_quotes():
    sm = SymbolMaster()
    cal = ExchangeCalendar()
    fixed_now = datetime(2026, 12, 2, 10, 30, tzinfo=IST)
    gate = DataQualityGate(sm, cal, clock=Clock(lambda: fixed_now), stale_threshold_seconds=60)

    # Stale realtime quote
    stale_q = NormalizedQuote(
        exchange="NSE",
        symbol="RELIANCE",
        instrument_id="NSE_EQ_RELIANCE",
        ltp=1310.0,
        open=1300.0,
        high=1315.0,
        low=1298.0,
        previous_close=1302.0,
        volume=100000,
        exchange_timestamp=datetime(2026, 12, 2, 10, 20, tzinfo=IST),
        received_at=fixed_now,
        provider="dhan",
        feed_mode=FeedMode.REALTIME,
    )
    vq = gate.validate_quote(stale_q, now=fixed_now)
    assert vq.is_stale is True
    assert vq.freshness == FreshnessState.STALE
    assert vq.quality_status == QualityStatus.WARNING

    # Suspended symbol invalid
    sm.set_status("TCS", InstrumentStatus.SUSPENDED, "NSE")
    susp_q = stale_q.model_copy(update={"symbol": "TCS", "exchange_timestamp": fixed_now})
    vq2 = gate.validate_quote(susp_q, now=fixed_now)
    assert vq2.quality_status == QualityStatus.INVALID

    # Candles: valid + impossible OHLC + duplicate + missing intraday bars
    t1 = datetime(2026, 12, 2, 9, 15, tzinfo=IST)
    t3 = datetime(2026, 12, 2, 9, 25, tzinfo=IST)  # skipped 09:20
    candles = [
        Candle(symbol="RELIANCE", interval="5m", timestamp=t1, open=1300, high=1310, low=1295, close=1305, volume=1000),
        Candle(symbol="RELIANCE", interval="5m", timestamp=t1, open=1300, high=1310, low=1295, close=1305, volume=1000),  # dup
        Candle(symbol="RELIANCE", interval="5m", timestamp=t3, open=1305, high=1300, low=1295, close=1302, volume=1000),  # high < open
        Candle(symbol="RELIANCE", interval="5m", timestamp=t3, open=1305, high=1312, low=1300, close=1310, volume=1200),
    ]
    rep = gate.validate_candles(candles, now=fixed_now, detect_missing=True)
    assert len(rep.valid_candles) == 2
    assert len(rep.quarantined_candles) == 2
    assert rep.duplicate_count == 1
    assert len(rep.missing_bar_timestamps) > 0
