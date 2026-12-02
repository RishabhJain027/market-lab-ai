from __future__ import annotations

from datetime import datetime, timezone
import httpx

from app.core.calendar import ExchangeCalendar
from app.core.clock import Clock, default_clock
from app.data.providers.base import BaseProviderAdapter
from app.data.schemas import Candle, FeedMode, FreshnessState, NormalizedQuote, QualityStatus
from app.data.symbol_master import SymbolMaster


class YahooResearchProvider(BaseProviderAdapter):
    """
    Unofficial Yahoo Finance research/fallback provider.

    IMPORTANT: Strictly marked `feed_mode=FeedMode.UNOFFICIAL` and `is_execution_grade=False`.
    Never display as exchange-grade LIVE data.
    """

    CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

    def __init__(
        self,
        symbol_master: SymbolMaster,
        calendar: ExchangeCalendar,
        clock: Clock = default_clock,
    ) -> None:
        super().__init__(name="yahoo_research", feed_mode=FeedMode.UNOFFICIAL, is_execution_grade=False)
        self.symbol_master = symbol_master
        self.calendar = calendar
        self.clock = clock
        self._client: httpx.AsyncClient | None = None

    async def connect(self) -> None:
        self._client = httpx.AsyncClient(
            timeout=10.0,
            headers={"User-Agent": "MarketLabAI-Research/0.1 (non-commercial)"},
        )
        self._health.connected = True
        self._health.authenticated = True

    async def subscribe(self, instruments: list[str]) -> None:
        # Yahoo chart endpoint is pull-only
        return None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        self._health.connected = False

    def _yahoo_ticker(self, instrument: str, exchange: str) -> str:
        inst = self.symbol_master.get(instrument, exchange)
        if inst and inst.yahoo_symbol:
            return inst.yahoo_symbol
        suffix = ".NS" if exchange.upper() == "NSE" else ".BO"
        return instrument if "." in instrument or instrument.startswith("^") else f"{instrument.upper()}{suffix}"

    async def get_quote(self, instrument: str, exchange: str = "NSE") -> NormalizedQuote:
        if self._client is None:
            await self.connect()
        assert self._client is not None

        ticker = self._yahoo_ticker(instrument, exchange)
        inst = self.symbol_master.get(instrument, exchange)
        inst_id = inst.instrument_id if inst else f"{exchange}:{instrument}"

        async def _op() -> NormalizedQuote:
            resp = await self._client.get(self.CHART_URL.format(symbol=ticker), params={"interval": "1d", "range": "5d"})
            resp.raise_for_status()
            payload = resp.json()
            result = payload["chart"]["result"][0]
            meta = result["meta"]
            quote_arr = result["indicators"]["quote"][0]
            timestamps = result.get("timestamp", [])

            idx = len(timestamps) - 1
            ltp = float(meta.get("regularMarketPrice") or quote_arr["close"][idx])
            prev_close = float(meta.get("chartPreviousClose") or meta.get("previousClose") or ltp)
            o = float(quote_arr["open"][idx] or ltp)
            h = float(quote_arr["high"][idx] or ltp)
            l = float(quote_arr["low"][idx] or ltp)
            vol = int(quote_arr["volume"][idx] or 0)
            ts = datetime.fromtimestamp(int(meta.get("regularMarketTime") or timestamps[idx]), tz=timezone.utc)
            now_utc = self.clock.now_utc()

            return NormalizedQuote(
                exchange=exchange,
                symbol=inst.symbol if inst else instrument.upper(),
                instrument_id=inst_id,
                ltp=ltp,
                open=o,
                high=h,
                low=l,
                previous_close=prev_close,
                volume=vol,
                exchange_timestamp=ts,
                received_at=now_utc,
                provider=self.name,
                feed_mode=FeedMode.UNOFFICIAL,
                is_stale=True,
                freshness=FreshnessState.UNOFFICIAL,
                quality_status=QualityStatus.WARNING,
                quality_notes=["unofficial_yahoo_research_source"],
                provider_event_id=f"yahoo:{ticker}:{ts.isoformat()}",
            )

        return await self.with_backoff(_op)

    async def get_historical(
        self, instrument: str, start: datetime, end: datetime, interval: str = "1d", exchange: str = "NSE"
    ) -> list[Candle]:
        if self._client is None:
            await self.connect()
        assert self._client is not None

        ticker = self._yahoo_ticker(instrument, exchange)
        inst = self.symbol_master.get(instrument, exchange)
        inst_id = inst.instrument_id if inst else f"{exchange}:{instrument}"
        sym = inst.symbol if inst else instrument.upper()
        p1 = int(Clock.ensure_utc(start).timestamp())
        p2 = int(Clock.ensure_utc(end).timestamp())

        async def _op() -> list[Candle]:
            resp = await self._client.get(
                self.CHART_URL.format(symbol=ticker),
                params={"period1": p1, "period2": p2, "interval": interval},
            )
            resp.raise_for_status()
            payload = resp.json()
            result = payload["chart"]["result"][0]
            timestamps = result.get("timestamp", [])
            q = result["indicators"]["quote"][0]
            now_utc = self.clock.now_utc()
            step_mins = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "1d": 1440}.get(interval, 1440)
            out: list[Candle] = []
            for i, ts_sec in enumerate(timestamps):
                o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
                v = q["volume"][i]
                if None in (o, h, l, c):
                    continue
                ts = datetime.fromtimestamp(int(ts_sec), tz=timezone.utc)
                out.append(
                    Candle(
                        exchange=exchange,
                        symbol=sym,
                        instrument_id=inst_id,
                        interval=interval,
                        timestamp=ts,
                        open=float(o),
                        high=float(h),
                        low=float(l),
                        close=float(c),
                        volume=int(v or 0),
                        provider=self.name,
                        feed_mode=FeedMode.UNOFFICIAL,
                        is_adjusted=False,
                        is_complete=self.calendar.is_candle_complete(ts, step_mins, now_utc),
                        quality_status=QualityStatus.VALID,
                    )
                )
            return out

        return await self.with_backoff(_op)
