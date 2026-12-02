from __future__ import annotations

from datetime import datetime
import httpx

from app.core.config import get_settings
from app.data.providers.base import BaseProviderAdapter
from app.data.schemas import Candle, FeedMode, NormalizedQuote


class FyersMarketDataProvider(BaseProviderAdapter):
    """FYERS API v3 adapter (fails closed when unauthenticated)."""

    BASE_URL = "https://api-t1.fyers.in/api/v3"

    def __init__(self, app_id: str | None = None, access_token: str | None = None) -> None:
        super().__init__(name="fyers", feed_mode=FeedMode.REALTIME, is_execution_grade=True)
        settings = get_settings()
        self._app_id = app_id if app_id is not None else settings.fyers_app_id
        self._access_token = access_token if access_token is not None else settings.fyers_access_token
        self._client: httpx.AsyncClient | None = None

    async def connect(self) -> None:
        if not self._app_id or not self._access_token:
            self._health.authenticated = False
            self._health.connected = False
            self._record_error("FYERS credentials missing.")
            raise PermissionError("FYERS requires FYERS_APP_ID and FYERS_ACCESS_TOKEN in .env.")
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            timeout=10.0,
            headers={"Authorization": f"{self._app_id}:{self._access_token}"},
        )
        self._health.authenticated = True
        self._health.connected = True

    async def subscribe(self, instruments: list[str]) -> None:
        if not self._health.authenticated:
            raise PermissionError("FYERS provider not authenticated.")

    async def get_quote(self, instrument: str, exchange: str = "NSE") -> NormalizedQuote:
        if not self._health.authenticated or self._client is None:
            raise PermissionError("FYERS provider not authenticated.")
        raise NotImplementedError("FYERS live quote requires active session token.")

    async def get_historical(
        self, instrument: str, start: datetime, end: datetime, interval: str = "1d", exchange: str = "NSE"
    ) -> list[Candle]:
        if not self._health.authenticated or self._client is None:
            raise PermissionError("FYERS provider not authenticated.")
        raise NotImplementedError("FYERS historical endpoint requires active session token.")

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._health.connected = False
