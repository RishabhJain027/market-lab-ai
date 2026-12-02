from __future__ import annotations

from datetime import datetime
import httpx

from app.core.config import get_settings
from app.core.clock import default_clock
from app.data.providers.base import BaseProviderAdapter
from app.data.schemas import Candle, FeedMode, FreshnessState, NormalizedQuote, QualityStatus


class DhanMarketDataProvider(BaseProviderAdapter):
    """
    DhanHQ v2 Market Data adapter (Authorised Broker Feed).

    Requires valid DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in .env (paid Dhan Data API plan).
    Fails closed when credentials are missing or expired — never silently falls back to unofficial sources.
    """

    BASE_URL = "https://api.dhan.co/v2"

    def __init__(self, client_id: str | None = None, access_token: str | None = None) -> None:
        super().__init__(name="dhan", feed_mode=FeedMode.REALTIME, is_execution_grade=True)
        settings = get_settings()
        self._client_id = client_id if client_id is not None else settings.dhan_client_id
        self._access_token = access_token if access_token is not None else settings.dhan_access_token
        self._client: httpx.AsyncClient | None = None

    async def connect(self) -> None:
        if not self._client_id or not self._access_token:
            self._health.authenticated = False
            self._health.connected = False
            self._record_error("Dhan credentials not configured; re-authentication required.")
            raise PermissionError("Dhan credentials missing. Configure DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in .env.")
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            timeout=10.0,
            headers={
                "access-token": self._access_token,
                "client-id": self._client_id,
                "Content-Type": "application/json",
            },
        )
        self._health.authenticated = True
        self._health.connected = True

    async def subscribe(self, instruments: list[str]) -> None:
        if not self._health.authenticated:
            raise PermissionError("Dhan provider not authenticated.")

    async def get_quote(self, instrument: str, exchange: str = "NSE") -> NormalizedQuote:
        if not self._health.authenticated or self._client is None:
            raise PermissionError("Dhan provider not authenticated.")
        raise NotImplementedError(
            "Dhan live quote requires mapped securityId from Dhan scrip master and active Data API entitlement."
        )

    async def get_historical(
        self, instrument: str, start: datetime, end: datetime, interval: str = "1d", exchange: str = "NSE"
    ) -> list[Candle]:
        if not self._health.authenticated or self._client is None:
            raise PermissionError("Dhan provider not authenticated.")
        raise NotImplementedError("Dhan historical endpoint requires mapped Dhan securityId.")

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._health.connected = False
