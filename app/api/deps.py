from __future__ import annotations

from functools import lru_cache
from app.service import MarketLabService


@lru_cache(maxsize=1)
def _cached_service() -> MarketLabService:
    return MarketLabService()


def get_service() -> MarketLabService:
    svc = _cached_service()
    if not svc.storage.list_latest_quotes():
        svc.bootstrap_sync()
    return svc
