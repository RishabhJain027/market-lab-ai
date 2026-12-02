from __future__ import annotations

from datetime import datetime
import httpx

from app.core.config import get_settings
from app.data.providers.base import BaseProviderAdapter
from app.data.schemas import Candle, FeedMode, NormalizedQuote


class UpstoxMarketDataProvider(BaseProviderAdapter):
    """Upstox Developer API v2/v3 adapter (fails closed when unauthenticated)."""

    BASE_URL = "https://api.upstox.com/v2"

    def __init__(self, access_token: str | None = None) -> None:
        super().__init__(name="upstox", feed_mode=FeedMode.REALTIME, is_execution_grade=True)
        settings = get_settings()
        self._access_token = access_token if access_token is not None else settings.upstox_access_token
        self._client: httpx.AsyncClient | None = None

    async def connect(self) -> None:
        if not self._access_token:
            self._health.authenticated = False
            self._health.connected = False
            self._record_error("Upstox access token missing.")
            raise PermissionError("Upstox requires UPSTOX_ACCESS_TOKEN in .env.")
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            timeout=10.0,
            headers={"Authorization": f"Bearer {self._access_token}", "Accept": "application/json"},
        )
        self._health.authenticated = True
        self._health.connected = True

    async def subscribe(self, instruments: list[str]) -> None:
        if not self._health.authenticated:
            raise PermissionError("Upstox provider not authenticated.")

    async def get_quote(self, instrument: str, exchange: str = "NSE") -> NormalizedQuote:
        if not self._health.authenticated or self._client is None:
            raise PermissionError("Upstox provider not authenticated.")
        raise NotImplementedError("Upstox live quote requires instrument_key mapping and active OAuth token.")

    async def get_historical(
        self, instrument: str, start: datetime, end: datetime, interval: str = "1d", exchange: str = "NSE"
    ) -> list[Candle]:
        if not self._health.authenticated or self._client is None:
            raise PermissionError("Upstox provider not authenticated.")
        raise NotImplementedError("Upstox historical endpoint requires instrument_key mapping.")

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._health.connected = False
