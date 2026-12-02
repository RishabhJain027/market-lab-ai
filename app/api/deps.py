from __future__ import annotations

from functools import lru_cache
from app.service import MarketLabService


@lru_cache(maxsize=1)
def get_service() -> MarketLabService:
    return MarketLabService()
