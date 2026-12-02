from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum
from pathlib import Path
from typing import Any

from app.core.clock import IST, Clock
from app.core.config import get_settings


class MarketSessionState(str, Enum):
    PRE_OPEN = "PRE_OPEN"
    REGULAR = "REGULAR"
    CLOSING = "CLOSING"
    MARKET_CLOSED = "MARKET_CLOSED"
    HOLIDAY = "HOLIDAY"
    WEEKEND = "WEEKEND"


@dataclass(frozen=True)
class SessionInfo:
    exchange: str
    trading_date: date
    state: MarketSessionState
    is_trading_day: bool
    is_special_session: bool
    session_name: str
    regular_open_ist: datetime | None
    regular_close_ist: datetime | None
    intraday_square_off_ist: datetime | None


def _parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


class ExchangeCalendar:
    """Versioned Indian exchange calendar (NSE/BSE) using IST sessions, holidays, and special sessions."""

    def __init__(
        self,
        holidays_path: Path | None = None,
        sessions_config: dict[str, Any] | None = None,
    ) -> None:
        settings = get_settings()
        self.sessions_config = sessions_config or settings.market_sessions_config()
        hpath = holidays_path
        if hpath is None:
            rel = self.sessions_config.get("holidays_file", "data/reference/nse_holidays_2025_2026.json")
            hpath = settings.root_dir / rel

        self.holidays: dict[date, str] = {}
        self.special_sessions: dict[date, dict[str, Any]] = {}
        self.version: str = "unknown"

        if hpath.exists():
            raw = json.loads(hpath.read_text(encoding="utf-8"))
            self.version = raw.get("version", "1.0")
            for item in raw.get("holidays", []):
                self.holidays[date.fromisoformat(item["date"])] = item["name"]
            for sp in raw.get("special_sessions", []):
                self.special_sessions[date.fromisoformat(sp["date"])] = sp

        sessions = self.sessions_config.get("sessions", {})
        self.pre_open_start = _parse_hhmm(sessions.get("pre_open", {}).get("start", "09:00"))
        self.regular_start = _parse_hhmm(sessions.get("regular", {}).get("start", "09:15"))
        self.regular_end = _parse_hhmm(sessions.get("regular", {}).get("end", "15:30"))
        self.closing_end = _parse_hhmm(sessions.get("closing", {}).get("end", "16:00"))

        intraday = self.sessions_config.get("intraday_rules", {})
        self.no_new_intraday_after = _parse_hhmm(intraday.get("no_new_intraday_after", "14:45"))
        self.mandatory_square_off = _parse_hhmm(intraday.get("mandatory_intraday_square_off", "15:15"))

    def get_session_info(self, dt: datetime, exchange: str = "NSE") -> SessionInfo:
        dt_ist = Clock.to_ist(dt)
        d = dt_ist.date()

        if d in self.special_sessions:
            sp = self.special_sessions[d]
            reg_start = _parse_hhmm(sp["regular_start"])
            reg_end = _parse_hhmm(sp["regular_end"])
            open_dt = datetime.combine(d, reg_start, tzinfo=IST)
            close_dt = datetime.combine(d, reg_end, tzinfo=IST)
            sq_dt = close_dt - timedelta(minutes=10)
            t = dt_ist.time()
            if reg_start <= t < reg_end:
                state = MarketSessionState.REGULAR
            else:
                state = MarketSessionState.MARKET_CLOSED
            return SessionInfo(
                exchange=exchange,
                trading_date=d,
                state=state,
                is_trading_day=True,
                is_special_session=True,
                session_name=sp.get("name", "Special Session"),
                regular_open_ist=open_dt,
                regular_close_ist=close_dt,
                intraday_square_off_ist=sq_dt,
            )

        if d in self.holidays:
            return SessionInfo(
                exchange=exchange,
                trading_date=d,
                state=MarketSessionState.HOLIDAY,
                is_trading_day=False,
                is_special_session=False,
                session_name=f"Holiday: {self.holidays[d]}",
                regular_open_ist=None,
                regular_close_ist=None,
                intraday_square_off_ist=None,
            )

        if d.weekday() >= 5:
            return SessionInfo(
                exchange=exchange,
                trading_date=d,
                state=MarketSessionState.WEEKEND,
                is_trading_day=False,
                is_special_session=False,
                session_name="Weekend",
                regular_open_ist=None,
                regular_close_ist=None,
                intraday_square_off_ist=None,
            )

        open_dt = datetime.combine(d, self.regular_start, tzinfo=IST)
        close_dt = datetime.combine(d, self.regular_end, tzinfo=IST)
        sq_dt = datetime.combine(d, self.mandatory_square_off, tzinfo=IST)
        t = dt_ist.time()

        if self.pre_open_start <= t < self.regular_start:
            state = MarketSessionState.PRE_OPEN
        elif self.regular_start <= t < self.regular_end:
            state = MarketSessionState.REGULAR
        elif self.regular_end <= t < self.closing_end:
            state = MarketSessionState.CLOSING
        else:
            state = MarketSessionState.MARKET_CLOSED

        return SessionInfo(
            exchange=exchange,
            trading_date=d,
            state=state,
            is_trading_day=True,
            is_special_session=False,
            session_name="Regular Equity Session",
            regular_open_ist=open_dt,
            regular_close_ist=close_dt,
            intraday_square_off_ist=sq_dt,
        )

    def is_market_open(self, dt: datetime, exchange: str = "NSE") -> bool:
        return self.get_session_info(dt, exchange).state == MarketSessionState.REGULAR

    def is_trading_day(self, d: date) -> bool:
        if d in self.special_sessions:
            return True
        if d in self.holidays or d.weekday() >= 5:
            return False
        return True

    def is_intraday_entry_allowed(self, dt: datetime, exchange: str = "NSE") -> bool:
        info = self.get_session_info(dt, exchange)
        if info.state != MarketSessionState.REGULAR:
            return False
        if info.is_special_session:
            return True
        dt_ist = Clock.to_ist(dt)
        return dt_ist.time() <= self.no_new_intraday_after

    def is_candle_complete(
        self, candle_start: datetime, interval_minutes: int, now: datetime
    ) -> bool:
        """Return True iff the candle starting at candle_start has fully closed by `now`."""
        start_utc = Clock.ensure_utc(candle_start)
        now_utc = Clock.ensure_utc(now)
        if interval_minutes >= 1440:
            # Daily candle closes at regular session close on that IST date
            info = self.get_session_info(start_utc)
            if not info.is_trading_day or info.regular_close_ist is None:
                return False
            return now_utc >= Clock.ensure_utc(info.regular_close_ist)
        candle_end = start_utc + timedelta(minutes=interval_minutes)
        return now_utc >= candle_end

    def expected_intraday_bars(self, trading_date: date, interval_minutes: int) -> list[datetime]:
        """Generate expected IST bar open timestamps for a trading day."""
        probe = datetime.combine(trading_date, time(12, 0), tzinfo=IST)
        info = self.get_session_info(probe)
        if not info.is_trading_day or info.regular_open_ist is None or info.regular_close_ist is None:
            return []
        bars: list[datetime] = []
        cur = info.regular_open_ist
        step = timedelta(minutes=interval_minutes)
        while cur < info.regular_close_ist:
            bars.append(cur)
            cur += step
        return bars
