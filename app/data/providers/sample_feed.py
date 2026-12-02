from __future__ import annotations

from datetime import datetime, time, timedelta
import math
import numpy as np

from app.core.calendar import ExchangeCalendar
from app.core.clock import IST, Clock, default_clock
from app.data.providers.base import BaseProviderAdapter
from app.data.schemas import Candle, FeedMode, FreshnessState, NormalizedQuote, QualityStatus, round_to_tick
from app.data.symbol_master import SymbolMaster


class SampleReplayProvider(BaseProviderAdapter):
    """
    Deterministic offline NSE research/replay provider.

    Generates reproducible daily & 5-minute OHLCV history for all symbols in SymbolMaster
    with realistic regime shifts, sector co-movement, and volume spikes.
    Strictly marked as `feed_mode=FeedMode.HISTORICAL` (never falsely marked LIVE).
    """

    def __init__(
        self,
        symbol_master: SymbolMaster,
        calendar: ExchangeCalendar,
        clock: Clock = default_clock,
    ) -> None:
        super().__init__(name="sample_replay", feed_mode=FeedMode.HISTORICAL, is_execution_grade=False)
        self.symbol_master = symbol_master
        self.calendar = calendar
        self.clock = clock
        self._subscribed: list[str] = []

    async def connect(self) -> None:
        self._health.connected = True
        self._health.authenticated = True
        self._record_success(1.0)

    async def subscribe(self, instruments: list[str]) -> None:
        self._subscribed = list(instruments)

    async def close(self) -> None:
        self._health.connected = False

    def _seed_for_symbol(self, symbol: str) -> int:
        return sum((idx + 1) * ord(ch) for idx, ch in enumerate(symbol.upper())) + 42

    def _generate_daily_series(
        self, symbol: str, start: datetime, end: datetime, exchange: str = "NSE"
    ) -> list[Candle]:
        inst = self.symbol_master.get(symbol, exchange)
        if inst is None:
            raise ValueError(f"Unknown instrument: {exchange}:{symbol}")

        base_price = inst.base_price if inst.base_price > 0 else (24200.0 if "NIFTY 50" in symbol else 1200.0)
        if inst.is_index and "BANK" in symbol:
            base_price = 52100.0
        elif inst.is_index and "IT" in symbol:
            base_price = 43200.0
        elif inst.is_index and base_price == 1200.0:
            base_price = 24200.0

        rng = np.random.default_rng(self._seed_for_symbol(symbol))
        start_d = Clock.to_ist(start).date()
        end_d = Clock.to_ist(end).date()

        trading_days = []
        cur = start_d
        while cur <= end_d:
            if self.calendar.is_trading_day(cur):
                trading_days.append(cur)
            cur += timedelta(days=1)

        if not trading_days:
            return []

        n = len(trading_days)
        # Create realistic trending + pullback cycles so strategies have realistic setups to detect
        t = np.linspace(0, 6.0 * math.pi, n)
        drift = 0.00035 if not inst.is_index else 0.00028
        cycle = 0.0018 * np.sin(t + (self._seed_for_symbol(symbol) % 7))
        noise = rng.normal(0.0, 0.0115 if not inst.is_index else 0.0075, size=n)
        rets = drift + cycle + noise

        # Compute backward-scaled prices so final price is near base_price
        log_path = np.cumsum(rets)
        log_path = log_path - log_path[-1]
        closes = base_price * np.exp(log_path)

        now_utc = self.clock.now_utc()
        candles: list[Candle] = []
        base_vol = 2_500_000 if not inst.is_index else 0

        for i, d in enumerate(trading_days):
            c = round_to_tick(float(closes[i]), inst.tick_size)
            prev_c = round_to_tick(float(closes[i - 1]), inst.tick_size) if i > 0 else c
            gap = float(rng.normal(0.0, 0.0025))
            o = round_to_tick(max(1.0, prev_c * (1.0 + gap)), inst.tick_size)
            spread_up = abs(float(rng.normal(0.006, 0.004)))
            spread_dn = abs(float(rng.normal(0.006, 0.004)))
            h = round_to_tick(max(o, c) * (1.0 + spread_up), inst.tick_size)
            l = round_to_tick(max(0.5, min(o, c) * (1.0 - spread_dn)), inst.tick_size)
            vol = int(max(1000, base_vol * float(rng.lognormal(0.0, 0.35)))) if not inst.is_index else 0

            bar_open_ist = datetime.combine(d, time(9, 15), tzinfo=IST)
            bar_open_utc = Clock.ensure_utc(bar_open_ist)
            is_complete = self.calendar.is_candle_complete(bar_open_utc, 1440, now_utc)
            candles.append(
                Candle(
                    exchange=exchange,
                    symbol=inst.symbol,
                    instrument_id=inst.instrument_id,
                    interval="1d",
                    timestamp=bar_open_utc,
                    open=o,
                    high=h,
                    low=l,
                    close=c,
                    volume=vol,
                    provider=self.name,
                    feed_mode=self.feed_mode,
                    is_adjusted=True,
                    is_complete=is_complete,
                    quality_status=QualityStatus.VALID,
                )
            )
        return candles

    def _generate_intraday_series(
        self, symbol: str, start: datetime, end: datetime, interval: str = "5m", exchange: str = "NSE"
    ) -> list[Candle]:
        inst = self.symbol_master.get(symbol, exchange)
        if inst is None:
            raise ValueError(f"Unknown instrument: {exchange}:{symbol}")

        step_mins = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}.get(interval, 5)
        daily = self._generate_daily_series(symbol, start - timedelta(days=5), end, exchange)
        daily_by_date = {Clock.to_ist(c.timestamp).date(): c for c in daily}

        start_d = Clock.to_ist(start).date()
        end_d = Clock.to_ist(end).date()
        now_utc = self.clock.now_utc()
        rng = np.random.default_rng(self._seed_for_symbol(symbol) + step_mins)

        candles: list[Candle] = []
        cur_d = start_d
        while cur_d <= end_d:
            day_bar = daily_by_date.get(cur_d)
            expected_bars = self.calendar.expected_intraday_bars(cur_d, step_mins)
            if day_bar and expected_bars:
                n_bars = len(expected_bars)
                path = np.linspace(day_bar.open, day_bar.close, n_bars)
                wiggle = rng.normal(0.0, day_bar.close * 0.0018, size=n_bars)
                wiggle[0] = 0.0
                wiggle[-1] = 0.0
                prices = np.maximum(1.0, path + wiggle)

                # U-shaped intraday volume profile
                x = np.linspace(-1.0, 1.0, n_bars)
                u_shape = 1.0 + 1.4 * (x**2)
                weights = u_shape / u_shape.sum()

                for idx, bar_ist in enumerate(expected_bars):
                    bar_utc = Clock.ensure_utc(bar_ist)
                    if bar_utc < Clock.ensure_utc(start) or bar_utc > Clock.ensure_utc(end):
                        continue
                    o = round_to_tick(float(prices[idx - 1] if idx > 0 else day_bar.open), inst.tick_size)
                    c = round_to_tick(float(prices[idx]), inst.tick_size)
                    pad = max(inst.tick_size, round_to_tick(c * 0.0012, inst.tick_size))
                    h = round_to_tick(max(o, c) + pad, inst.tick_size)
                    l = round_to_tick(max(0.5, min(o, c) - pad), inst.tick_size)
                    vol = int(max(100, day_bar.volume * weights[idx])) if day_bar.volume > 0 else 0
                    candles.append(
                        Candle(
                            exchange=exchange,
                            symbol=inst.symbol,
                            instrument_id=inst.instrument_id,
                            interval=interval,
                            timestamp=bar_utc,
                            open=o,
                            high=h,
                            low=l,
                            close=c,
                            volume=vol,
                            provider=self.name,
                            feed_mode=self.feed_mode,
                            is_adjusted=True,
                            is_complete=self.calendar.is_candle_complete(bar_utc, step_mins, now_utc),
                            quality_status=QualityStatus.VALID,
                        )
                    )
            cur_d += timedelta(days=1)
        return candles

    def get_historical_sync(
        self, instrument: str, start: datetime, end: datetime, interval: str = "1d", exchange: str = "NSE"
    ) -> list[Candle]:
        if interval == "1d":
            return self._generate_daily_series(instrument, start, end, exchange)
        return self._generate_intraday_series(instrument, start, end, interval, exchange)

    def get_quote_sync(self, instrument: str, exchange: str = "NSE") -> NormalizedQuote:
        inst = self.symbol_master.get(instrument, exchange)
        if inst is None:
            raise ValueError(f"Unknown instrument: {exchange}:{instrument}")
        now_utc = self.clock.now_utc()
        hist = self._generate_daily_series(instrument, now_utc - timedelta(days=15), now_utc, exchange)
        if len(hist) < 2:
            raise RuntimeError(f"Insufficient sample data for {instrument}")
        latest = hist[-1]
        prev = hist[-2]
        return NormalizedQuote(
            exchange=exchange,
            symbol=inst.symbol,
            instrument_id=inst.instrument_id,
            ltp=latest.close,
            open=latest.open,
            high=latest.high,
            low=latest.low,
            previous_close=prev.close,
            volume=latest.volume,
            vwap=round_to_tick((latest.high + latest.low + latest.close) / 3.0, inst.tick_size),
            exchange_timestamp=latest.timestamp,
            received_at=now_utc,
            provider=self.name,
            feed_mode=self.feed_mode,
            is_stale=False,
            freshness=FreshnessState.HISTORICAL,
            quality_status=QualityStatus.VALID,
            provider_event_id=f"{self.name}:{inst.symbol}:{latest.timestamp.isoformat()}",
        )

    async def get_historical(
        self, instrument: str, start: datetime, end: datetime, interval: str = "1d", exchange: str = "NSE"
    ) -> list[Candle]:
        async def _op():
            return self.get_historical_sync(instrument, start, end, interval, exchange)

        return await self.with_backoff(_op)

    async def get_quote(self, instrument: str, exchange: str = "NSE") -> NormalizedQuote:
        async def _op():
            return self.get_quote_sync(instrument, exchange)

        return await self.with_backoff(_op)
