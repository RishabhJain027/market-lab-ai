from __future__ import annotations

from datetime import datetime
import httpx

from app.core.config import get_settings
from app.data.providers.base import BaseProviderAdapter
from app.data.schemas import Candle, FeedMode, NormalizedQuote


class KiteMarketDataProvider(BaseProviderAdapter):
    """Zerodha Kite Connect v3 adapter (fails closed when unauthenticated)."""

    BASE_URL = "https://api.kite.trade"

    def __init__(self, api_key: str | None = None, access_token: str | None = None) -> None:
        super().__init__(name="kite", feed_mode=FeedMode.REALTIME, is_execution_grade=True)
        settings = get_settings()
        self._api_key = api_key if api_key is not None else settings.kite_api_key
        self._access_token = access_token if access_token is not None else settings.kite_access_token
        self._client: httpx.AsyncClient | None = None

    async def connect(self) -> None:
        if not self._api_key or not self._access_token:
            self._health.authenticated = False
            self._health.connected = False
            self._record_error("Kite Connect credentials missing; re-authentication required.")
            raise PermissionError("Kite Connect requires KITE_API_KEY and KITE_ACCESS_TOKEN in .env.")
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            timeout=10.0,
            headers={
                "X-Kite-Version": "3",
                "Authorization": f"token {self._api_key}:{self._access_token}",
            },
        )
        self._health.authenticated = True
        self._health.connected = True

    async def subscribe(self, instruments: list[str]) -> None:
        if not self._health.authenticated:
            raise PermissionError("Kite provider not authenticated.")

    async def get_quote(self, instrument: str, exchange: str = "NSE") -> NormalizedQuote:
        if not self._health.authenticated or self._client is None:
            raise PermissionError("Kite provider not authenticated.")
        raise NotImplementedError("Kite live quote requires active Kite session and instrument token.")

    async def get_historical(
        self, instrument: str, start: datetime, end: datetime, interval: str = "1d", exchange: str = "NSE"
    ) -> list[Candle]:
        if not self._health.authenticated or self._client is None:
            raise PermissionError("Kite provider not authenticated.")
        raise NotImplementedError("Kite historical endpoint requires active Kite historical add-on entitlement.")

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._health.connected = False
