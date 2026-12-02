from __future__ import annotations

import asyncio
import random
import time
from datetime import datetime
from typing import Protocol, runtime_checkable

from app.core.clock import default_clock
from app.core.logging import get_logger
from app.data.schemas import Candle, FeedMode, NormalizedQuote, ProviderHealth


logger = get_logger(__name__)


@runtime_checkable
class MarketDataProvider(Protocol):
    name: str
    feed_mode: FeedMode
    is_execution_grade: bool

    async def connect(self) -> None: ...
    async def subscribe(self, instruments: list[str]) -> None: ...
    async def get_quote(self, instrument: str, exchange: str = "NSE") -> NormalizedQuote: ...
    async def get_historical(
        self, instrument: str, start: datetime, end: datetime, interval: str, exchange: str = "NSE"
    ) -> list[Candle]: ...
    def health(self) -> ProviderHealth: ...
    async def close(self) -> None: ...


class BaseProviderAdapter:
    """Shared retry, backoff + jitter, and health telemetry for market data adapters."""

    def __init__(self, name: str, feed_mode: FeedMode, is_execution_grade: bool = False) -> None:
        self.name = name
        self.feed_mode = feed_mode
        self.is_execution_grade = is_execution_grade
        self._health = ProviderHealth(
            provider=name,
            feed_mode=feed_mode,
            is_execution_grade=is_execution_grade,
            connected=False,
            authenticated=False,
        )

    def _record_success(self, latency_ms: float) -> None:
        self._health.last_success_at = default_clock.now_utc()
        self._health.latency_ms = round(latency_ms, 2)
        self._health.last_error = None

    def _record_error(self, message: str, is_rate_limit: bool = False) -> None:
        self._health.last_error = message
        if is_rate_limit:
            self._health.rate_limit_errors += 1

    def health(self) -> ProviderHealth:
        return self._health.model_copy()

    async def with_backoff(self, coro_fn, max_attempts: int = 3, base_delay: float = 0.25):
        last_exc: Exception | None = None
        for attempt in range(max_attempts):
            t0 = time.perf_counter()
            try:
                res = await coro_fn()
                self._record_success((time.perf_counter() - t0) * 1000.0)
                return res
            except Exception as exc:
                last_exc = exc
                is_rl = "429" in str(exc) or "rate" in str(exc).lower()
                self._record_error(str(exc), is_rate_limit=is_rl)
                if attempt < max_attempts - 1:
                    delay = base_delay * (2**attempt) + random.uniform(0, 0.1)
                    await asyncio.sleep(delay)
        assert last_exc is not None
        raise last_exc
