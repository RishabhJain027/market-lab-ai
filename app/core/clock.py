from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


class Clock:
    """Timezone-aware clock: stores/computes in UTC internally and renders in Asia/Kolkata."""

    def __init__(self, now_fn: Callable[[], datetime] | None = None) -> None:
        self._now_fn = now_fn

    def now_utc(self) -> datetime:
        if self._now_fn is not None:
            dt = self._now_fn()
            if dt.tzinfo is None:
                return dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC)
        return datetime.now(UTC)

    def now_ist(self) -> datetime:
        return self.now_utc().astimezone(IST)

    @staticmethod
    def ensure_utc(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            raise ValueError("Naive datetime is not permitted; provide timezone-aware datetime.")
        return dt.astimezone(UTC)

    @staticmethod
    def to_ist(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            raise ValueError("Naive datetime is not permitted; provide timezone-aware datetime.")
        return dt.astimezone(IST)

    @staticmethod
    def format_ist(dt: datetime) -> str:
        ist_dt = Clock.to_ist(dt)
        return ist_dt.strftime("%Y-%m-%d %H:%M:%S IST")


default_clock = Clock()
