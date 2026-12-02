from __future__ import annotations

from app.core.calendar import ExchangeCalendar
from app.core.clock import Clock, default_clock
from app.core.config import get_settings
from app.data.providers.base import MarketDataProvider
from app.data.providers.dhan import DhanMarketDataProvider
from app.data.providers.fyers import FyersMarketDataProvider
from app.data.providers.kite import KiteMarketDataProvider
from app.data.providers.sample_feed import SampleReplayProvider
from app.data.providers.upstox import UpstoxMarketDataProvider
from app.data.providers.yahoo_research import YahooResearchProvider
from app.data.symbol_master import SymbolMaster


def create_provider(
    name: str | None = None,
    symbol_master: SymbolMaster | None = None,
    calendar: ExchangeCalendar | None = None,
    clock: Clock = default_clock,
) -> MarketDataProvider:
    """Create the explicitly requested MarketDataProvider without silent downgrade."""
    settings = get_settings()
    provider_name = (name or settings.active_data_provider).lower().strip()
    sm = symbol_master or SymbolMaster()
    cal = calendar or ExchangeCalendar()

    if provider_name == "sample_replay":
        return SampleReplayProvider(sm, cal, clock=clock)
    if provider_name == "yahoo_research":
        return YahooResearchProvider(sm, cal, clock=clock)
    if provider_name == "dhan":
        return DhanMarketDataProvider()
    if provider_name == "kite":
        return KiteMarketDataProvider()
    if provider_name == "upstox":
        return UpstoxMarketDataProvider()
    if provider_name == "fyers":
        return FyersMarketDataProvider()
    raise ValueError(f"Unsupported provider: {provider_name}")
