from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
import uuid
import pandas as pd

from app.core.calendar import ExchangeCalendar
from app.core.clock import Clock, default_clock
from app.core.config import get_settings
from app.data.providers.base import MarketDataProvider
from app.data.providers.factory import create_provider
from app.data.quality import DataQualityGate
from app.data.schemas import (
    FeedMode,
    FreshnessState,
    NormalizedQuote,
    QualityStatus,
    SignalCandidate,
    SignalState,
)
from app.data.storage import MarketStorage
from app.data.symbol_master import SymbolMaster
from app.execution.paper_broker import PaperBroker, PaperOrderRequest
from app.features.fundamentals import get_point_in_time_fundamental, load_reference_fundamentals
from app.features.news import has_active_high_impact_event, load_reference_news
from app.features.order_blocks import compute_smc_analysis
from app.features.relative_strength import compute_market_breadth, compute_relative_strength
from app.features.technical import compute_technical_features
from app.features.volume import compute_volume_features
from app.notifications.alerts import AlertEvent, alert_bus
from app.research.backtest import run_backtest
from app.research.reports import backtest_to_dict, backtest_to_markdown
from app.research.walk_forward import run_parameter_sensitivity, run_walk_forward
from app.risk.gate import RiskGate
from app.strategies.base import BaseStrategy, StrategyContext
from app.strategies.mean_reversion import MeanReversionStrategy
from app.strategies.opening_range import OpeningRangeBreakoutStrategy
from app.strategies.order_block_smc import OrderBlockSMCStrategy
from app.strategies.relative_strength import RelativeStrengthMomentumStrategy
from app.strategies.trend_pullback import TrendPullbackStrategy
from app.strategies.vwap_reclaim import VwapReclaimStrategy


class MarketLabService:
    """Unified application service coordinating data ingestion, quality gates, strategies, ML, backtesting, and paper execution."""

    def __init__(
        self,
        storage: MarketStorage | None = None,
        provider: MarketDataProvider | None = None,
        clock: Clock = default_clock,
    ) -> None:
        self.settings = get_settings()
        self.clock = clock
        self.calendar = ExchangeCalendar()
        self.symbol_master = SymbolMaster()
        self.storage = storage or MarketStorage()
        self.quality_gate = DataQualityGate(
            self.symbol_master,
            self.calendar,
            clock=self.clock,
            stale_threshold_seconds=self.settings.app_config().get("data", {}).get("stale_threshold_seconds_intraday", 90),
        )
        self.provider = provider or create_provider(
            self.settings.active_data_provider,
            symbol_master=self.symbol_master,
            calendar=self.calendar,
            clock=self.clock,
        )
        self.risk_gate = RiskGate(calendar=self.calendar, clock=self.clock)
        self.paper_broker = PaperBroker(self.storage, self.symbol_master, clock=self.clock)
        try:
            from app.ml.predict import ModelPredictor
            self.predictor = ModelPredictor()
        except ImportError:
            self.predictor = None

        self.strategies: dict[str, BaseStrategy] = {
            "trend_pullback_v1": TrendPullbackStrategy(),
            "opening_range_breakout_v1": OpeningRangeBreakoutStrategy(),
            "vwap_reclaim_v1": VwapReclaimStrategy(),
            "relative_strength_momentum_v1": RelativeStrengthMomentumStrategy(),
            "mean_reversion_v1": MeanReversionStrategy(),
            "order_block_smc_v1": OrderBlockSMCStrategy(),
        }
        self._watchlists: dict[str, list[str]] = {
            "NIFTY Core": ["RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY", "LT", "SUNPHARMA", "ITC"],
            "Banking & Auto": ["HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK", "TATAMOTORS", "M&M", "MARUTI"],
        }
        self._backtest_cache: dict[str, dict[str, Any]] = {}
        self._feature_cache: dict[tuple[str, str, str], pd.DataFrame] = {}

    def bootstrap_sync(self, days_daily: int = 480, days_intraday: int = 5, max_symbols: int = 30) -> dict[str, Any]:
        """Synchronous bootstrap for SampleReplayProvider (avoids nested/sandboxed event-loop overhead)."""
        from app.data.providers.sample_feed import SampleReplayProvider
        if self.settings.is_vercel:
            days_daily = min(days_daily, 240)
            days_intraday = min(days_intraday, 2)
            max_symbols = min(max_symbols, 20)
        if not isinstance(self.provider, SampleReplayProvider):
            import asyncio
            return asyncio.run(self.bootstrap(days_daily=days_daily, days_intraday=days_intraday, max_symbols=max_symbols))

        self.provider._health.connected = True
        self.provider._health.authenticated = True
        all_insts = self.symbol_master.list_indices() + self.symbol_master.list_equities()[:max_symbols]
        self.storage.upsert_instruments(all_insts)

        news = load_reference_news()
        if news:
            self.storage.save_news(news)
        funds = load_reference_fundamentals()
        if funds:
            self.storage.save_fundamentals(funds)

        now_utc = self.clock.now_utc()
        start_daily = now_utc - timedelta(days=days_daily)
        start_intra = now_utc - timedelta(days=days_intraday)

        all_valid_candles = []
        quarantined_count = 0
        quotes_updated = 0

        for inst in all_insts:
            raw_daily = self.provider.get_historical_sync(inst.symbol, start_daily, now_utc, "1d", inst.exchange)
            rep_d = self.quality_gate.validate_candles(raw_daily, now=now_utc)
            for q_c, reasons in rep_d.quarantined_candles:
                self.storage.quarantine("candle", inst.symbol, reasons, q_c.model_dump())
                quarantined_count += 1
            all_valid_candles.extend(rep_d.valid_candles)

            if not inst.is_index:
                raw_5m = self.provider.get_historical_sync(inst.symbol, start_intra, now_utc, "5m", inst.exchange)
                rep_5m = self.quality_gate.validate_candles(raw_5m, now=now_utc)
                all_valid_candles.extend(rep_5m.valid_candles)

            quote = self.provider.get_quote_sync(inst.symbol, inst.exchange)
            validated_q = self.quality_gate.validate_quote(quote, now=now_utc, check_duplicate=False)
            self.storage.save_raw_quote(self.provider.name, inst.exchange, inst.symbol, quote.model_dump(), quote.provider_event_id)
            self.storage.upsert_normalized_quote(validated_q)
            quotes_updated += 1

        candles_saved = self.storage.save_candles(all_valid_candles, also_write_parquet=(not self.settings.is_vercel))
        self._feature_cache.clear()
        self.storage.log_system_event(
            "service",
            "INFO",
            "bootstrap_complete",
            f"Ingested {quotes_updated} quotes, {candles_saved} candles, {quarantined_count} quarantined.",
        )
        return {
            "instruments": len(all_insts),
            "quotes_updated": quotes_updated,
            "candles_saved": candles_saved,
            "quarantined": quarantined_count,
            "provider": self.provider.name,
            "feed_mode": self.provider.feed_mode.value,
        }

    async def bootstrap(self, days_daily: int = 480, days_intraday: int = 5, max_symbols: int = 30) -> dict[str, Any]:
        """Populate instrument master, historical daily + intraday candles, quotes, fundamentals, and news."""
        from app.data.providers.sample_feed import SampleReplayProvider
        if isinstance(self.provider, SampleReplayProvider):
            return self.bootstrap_sync(days_daily=days_daily, days_intraday=days_intraday, max_symbols=max_symbols)

        await self.provider.connect()

        all_insts = self.symbol_master.list_indices() + self.symbol_master.list_equities()[:max_symbols]
        self.storage.upsert_instruments(all_insts)

        # Reference news & fundamentals
        news = load_reference_news()
        if news:
            self.storage.save_news(news)
        funds = load_reference_fundamentals()
        if funds:
            self.storage.save_fundamentals(funds)

        now_utc = self.clock.now_utc()
        start_daily = now_utc - timedelta(days=days_daily)
        start_intra = now_utc - timedelta(days=days_intraday)

        candles_saved = 0
        quarantined_count = 0
        quotes_updated = 0

        for inst in all_insts:
            raw_daily = await self.provider.get_historical(inst.symbol, start_daily, now_utc, "1d", inst.exchange)
            rep_d = self.quality_gate.validate_candles(raw_daily, now=now_utc)
            for q_c, reasons in rep_d.quarantined_candles:
                self.storage.quarantine("candle", inst.symbol, reasons, q_c.model_dump())
                quarantined_count += 1
            candles_saved += self.storage.save_candles(rep_d.valid_candles, also_write_parquet=True)

            if not inst.is_index:
                raw_5m = await self.provider.get_historical(inst.symbol, start_intra, now_utc, "5m", inst.exchange)
                rep_5m = self.quality_gate.validate_candles(raw_5m, now=now_utc)
                candles_saved += self.storage.save_candles(rep_5m.valid_candles, also_write_parquet=False)

            quote = await self.provider.get_quote(inst.symbol, inst.exchange)
            validated_q = self.quality_gate.validate_quote(quote, now=now_utc, check_duplicate=False)
            self.storage.save_raw_quote(self.provider.name, inst.exchange, inst.symbol, quote.model_dump(), quote.provider_event_id)
            self.storage.upsert_normalized_quote(validated_q)
            quotes_updated += 1

        self.storage.log_system_event(
            "service",
            "INFO",
            "bootstrap_complete",
            f"Ingested {quotes_updated} quotes, {candles_saved} candles, {quarantined_count} quarantined.",
        )
        return {
            "instruments": len(all_insts),
            "quotes_updated": quotes_updated,
            "candles_saved": candles_saved,
            "quarantined": quarantined_count,
            "provider": self.provider.name,
            "feed_mode": self.provider.feed_mode.value,
        }

    SECTOR_INDEX_MAP = {
        "BANKING": "NIFTY BANK",
        "IT": "NIFTY IT",
        "PHARMA": "NIFTY PHARMA",
        "AUTO": "NIFTY AUTO",
        "FMCG": "NIFTY FMCG",
        "METAL": "NIFTY METAL",
        "ENERGY": "NIFTY ENERGY",
    }

    def get_feature_frame(self, symbol: str, interval: str = "1d", exchange: str = "NSE") -> pd.DataFrame:
        key = (exchange.upper(), symbol.upper(), interval)
        if key in self._feature_cache:
            return self._feature_cache[key]
        df = self.storage.load_candles_df(exchange, symbol.upper(), interval)
        if df.empty:
            return df
        df = compute_technical_features(df)
        df = compute_volume_features(df)
        if interval == "1d" and symbol.upper() != "NIFTY 50":
            nifty_df = self.storage.load_candles_df("NSE", "NIFTY 50", "1d")
            if not nifty_df.empty:
                df = compute_relative_strength(df, nifty_df, prefix="nifty")
            inst = self.symbol_master.get(symbol.upper(), exchange)
            sec_idx = self.SECTOR_INDEX_MAP.get(inst.sector if inst else "", "")
            if sec_idx:
                sec_df = self.storage.load_candles_df("NSE", sec_idx, "1d")
                if not sec_df.empty:
                    df = compute_relative_strength(df, sec_df, prefix="sector")
        self._feature_cache[key] = df
        return df

    def get_indices(self) -> list[dict[str, Any]]:
        quotes = {q.symbol: q for q in self.storage.list_latest_quotes()}
        out = []
        for idx in self.symbol_master.list_indices():
            q = quotes.get(idx.symbol)
            if q:
                out.append({
                    "symbol": idx.symbol,
                    "sector": idx.sector,
                    "ltp": q.ltp,
                    "previous_close": q.previous_close,
                    "change_pct": q.change_pct,
                    "as_of": Clock.format_ist(q.exchange_timestamp),
                    "source": q.provider,
                    "feed_mode": q.feed_mode.value,
                    "freshness": q.freshness.value,
                    "quality_status": q.quality_status.value,
                })
        return out

    def get_market_overview(self) -> dict[str, Any]:
        equities = self.symbol_master.list_equities()
        frames: dict[str, pd.DataFrame] = {}
        sector_returns: dict[str, list[float]] = {}
        quotes = {q.symbol: q for q in self.storage.list_latest_quotes()}

        for inst in equities:
            df = self.get_feature_frame(inst.symbol, "1d", inst.exchange)
            if not df.empty:
                frames[inst.symbol] = df
            q = quotes.get(inst.symbol)
            if q:
                sector_returns.setdefault(inst.sector, []).append(q.change_pct)

        breadth = compute_market_breadth(frames)
        sectors = [
            {
                "sector": sec,
                "avg_change_pct": round(sum(vals) / len(vals), 2),
                "constituents": len(vals),
            }
            for sec, vals in sorted(sector_returns.items())
        ]
        now_utc = self.clock.now_utc()
        session = self.calendar.get_session_info(now_utc)
        return {
            "as_of_ist": Clock.format_ist(now_utc),
            "session": {
                "exchange": session.exchange,
                "state": session.state.value,
                "session_name": session.session_name,
                "is_trading_day": session.is_trading_day,
            },
            "indices": self.get_indices(),
            "breadth": breadth,
            "sectors": sectors,
            "provider": self.provider.health().model_dump(),
        }

    def run_screener(
        self,
        strategy_filter: str | None = None,
        sector: str | None = None,
        min_rel_vol: float = 0.0,
    ) -> list[dict[str, Any]]:
        quotes = {q.symbol: q for q in self.storage.list_latest_quotes()}
        rows: list[dict[str, Any]] = []
        for inst in self.symbol_master.list_equities(sector=sector):
            df = self.get_feature_frame(inst.symbol, "1d", inst.exchange)
            if df.empty or len(df) < 20:
                continue
            last = df.iloc[-1]
            rel_vol = float(last.get("rel_volume") or 0.0)
            if rel_vol < min_rel_vol:
                continue
            q = quotes.get(inst.symbol)
            rs20 = float(last.get("rs_nifty_20d") or 0.0) if pd.notna(last.get("rs_nifty_20d")) else 0.0
            rsi = float(last.get("rsi_14") or 50.0) if pd.notna(last.get("rsi_14")) else 50.0
            atr_pct = float(last.get("atr_pct") or 0.0) if pd.notna(last.get("atr_pct")) else 0.0
            above_50 = bool(pd.notna(last.get("ema_50")) and last["close"] > last["ema_50"])
            above_200 = bool(pd.notna(last.get("sma_200")) and last["close"] > last["sma_200"])

            rows.append({
                "exchange": inst.exchange,
                "symbol": inst.symbol,
                "name": inst.name,
                "sector": inst.sector,
                "ltp": q.ltp if q else float(last["close"]),
                "change_pct": q.change_pct if q else 0.0,
                "rel_volume": round(rel_vol, 2),
                "rsi_14": round(rsi, 1),
                "rs_nifty_20d": round(rs20, 2),
                "atr_pct": round(atr_pct, 2),
                "vol_regime": str(last.get("vol_regime", "UNKNOWN")),
                "above_ema50": above_50,
                "above_sma200": above_200,
                "as_of": Clock.format_ist(q.exchange_timestamp) if q else str(last["timestamp"]),
                "source": q.provider if q else str(last.get("provider", self.provider.name)),
                "feed_mode": q.feed_mode.value if q else self.provider.feed_mode.value,
                "freshness": q.freshness.value if q else FreshnessState.HISTORICAL.value,
                "quality_status": q.quality_status.value if q else QualityStatus.VALID.value,
            })

        if strategy_filter == "momentum":
            rows.sort(key=lambda r: (r["rs_nifty_20d"], r["rel_volume"]), reverse=True)
        else:
            rows.sort(key=lambda r: r["rel_volume"], reverse=True)
        return rows

    def scan_signals(
        self,
        symbols: list[str] | None = None,
        allow_research_historical: bool = True,
    ) -> list[SignalCandidate]:
        """Evaluate all enabled strategies across universe, apply RiskGate + ML calibration, and persist signals."""
        overview = self.get_market_overview()
        nifty_regime = str(overview["breadth"].get("breadth_regime", "NEUTRAL"))
        quotes = {q.symbol: q for q in self.storage.list_latest_quotes()}
        portfolio = self.paper_broker.get_portfolio_snapshot(quotes)
        all_news = self.storage.list_news(limit=200)
        now_utc = self.clock.now_utc()

        insts = self.symbol_master.list_equities()
        if symbols:
            sym_set = {s.upper() for s in symbols}
            insts = [i for i in insts if i.symbol in sym_set]

        generated: list[SignalCandidate] = []
        for inst in insts:
            q = quotes.get(inst.symbol)
            source = q.provider if q else self.provider.name
            feed_mode = q.feed_mode if q else self.provider.feed_mode
            freshness = q.freshness if q else FreshnessState.HISTORICAL
            q_status = q.quality_status if q else QualityStatus.VALID
            high_event, _ = has_active_high_impact_event(all_news, inst.symbol, now_utc)

            daily_df = self.get_feature_frame(inst.symbol, "1d", inst.exchange)
            intra_df = self.get_feature_frame(inst.symbol, "5m", inst.exchange)
            adv = float(daily_df["volume"].tail(20).mean()) if not daily_df.empty else None

            for strat_id, strat in self.strategies.items():
                df = intra_df if strat.is_intraday else daily_df
                if df.empty:
                    continue
                sec_rs = float(df.iloc[-1].get("rs_sector_20d", 0.0) or 0.0) if not strat.is_intraday and pd.notna(df.iloc[-1].get("rs_sector_20d")) else 0.0
                ctx = StrategyContext(
                    exchange=inst.exchange,
                    symbol=inst.symbol,
                    timeframe=strat.timeframe,
                    source=source,
                    feed_mode=feed_mode,
                    freshness=freshness,
                    quality_status=q_status,
                    tick_size=inst.tick_size,
                    nifty_regime=nifty_regime,
                    sector_rs_20d=sec_rs,
                    high_impact_event=high_event,
                )
                sig = strat.evaluate(df, ctx)
                if sig is None:
                    continue

                # Apply ML probability ONLY if calibrated & validated
                if not strat.is_intraday and self.predictor is not None:
                    pred = self.predictor.predict_row(df.iloc[-1])
                    sig = sig.model_copy(
                        update={
                            "ml_probability": pred.probability,
                            "ml_calibration_status": pred.calibration_status,
                            "ml_horizon": pred.horizon,
                        }
                    )

                # Pass through fail-closed RiskGate
                decision = self.risk_gate.evaluate(
                    sig,
                    portfolio=portfolio,
                    instrument=inst,
                    is_intraday_strategy=strat.is_intraday,
                    high_impact_event=high_event,
                    avg_daily_volume=adv,
                    allow_research_historical=allow_research_historical,
                )
                self.storage.log_risk_event(inst.symbol, strat_id, decision.decision, decision.reasons)

                if not decision.approved:
                    if sig.status == SignalState.BUY_SETUP:
                        sig = sig.model_copy(
                            update={
                                "status": SignalState.NO_TRADE,
                                "block_reasons": list(dict.fromkeys(sig.block_reasons + decision.reasons)),
                            }
                        )
                else:
                    sig = sig.model_copy(
                        update={
                            "suggested_qty": decision.adjusted_qty,
                            "max_planned_loss_inr": decision.max_planned_loss_inr,
                            "estimated_charges_inr": decision.estimated_charges_inr,
                        }
                    )

                self.storage.save_signal(sig)
                generated.append(sig)
                if sig.status == SignalState.BUY_SETUP:
                    alert_bus.emit(
                        AlertEvent(
                            alert_type="SIGNAL",
                            severity="INFO",
                            symbol=sig.symbol,
                            message=f"{sig.strategy_id} BUY_SETUP @ ₹{sig.current_price:.2f} | Qty {sig.suggested_qty} | Risk ₹{sig.max_planned_loss_inr:.2f}",
                        )
                    )

        generated.sort(key=lambda s: (s.status != SignalState.BUY_SETUP, -s.scorecard.total_score))
        return generated

    def run_strategy_backtest(
        self,
        symbol: str,
        strategy_id: str = "trend_pullback_v1",
        initial_capital_inr: float = 500000.0,
        slippage_bps: float = 5.0,
        run_wf: bool = True,
    ) -> dict[str, Any]:
        strat = self.strategies.get(strategy_id)
        if strat is None:
            raise ValueError(f"Unknown strategy_id: {strategy_id}")
        interval = strat.timeframe
        df = self.get_feature_frame(symbol.upper(), interval, "NSE")
        if df.empty:
            raise ValueError(f"No {interval} candle history available for {symbol}")
        inst = self.symbol_master.get(symbol.upper(), "NSE")
        tick = inst.tick_size if inst else 0.05

        def _ctx(bar: pd.Series) -> StrategyContext:
            return StrategyContext(
                exchange="NSE",
                symbol=symbol.upper(),
                timeframe=interval,
                source=str(bar.get("provider", self.provider.name)),
                feed_mode=FeedMode.HISTORICAL,
                freshness=FreshnessState.HISTORICAL,
                quality_status=QualityStatus.VALID,
                tick_size=tick,
            )

        res = run_backtest(
            df,
            strategy=strat,
            ctx_factory=_ctx,
            initial_capital_inr=initial_capital_inr,
            product="MIS" if strat.is_intraday else "CNC",
            slippage_bps=slippage_bps,
            warmup_bars=60 if not strat.is_intraday else 10,
        )
        payload = backtest_to_dict(res)
        payload["markdown_report"] = backtest_to_markdown(res)

        if run_wf and not strat.is_intraday and len(df) >= 160:
            folds = run_walk_forward(df, strat, _ctx, n_folds=3, warmup_bars=60, initial_capital_inr=initial_capital_inr)
            payload["walk_forward"] = [
                {
                    "fold": f.fold_index,
                    "test_start": f.test_start,
                    "test_end": f.test_end,
                    "total_return_pct": f.metrics.total_return_pct,
                    "win_rate_pct": f.metrics.win_rate_pct,
                    "max_drawdown_pct": f.metrics.max_drawdown_pct,
                    "trade_count": f.metrics.trade_count,
                }
                for f in folds
            ]
            payload["sensitivity"] = run_parameter_sensitivity(
                df, strat, _ctx, slippage_grid_bps=(2.0, 5.0, 15.0), holding_grid_bars=(10, 20), warmup_bars=60
            )
        else:
            payload["walk_forward"] = []
            payload["sensitivity"] = []

        run_id = f"bt_{uuid.uuid4().hex[:8]}"
        payload["run_id"] = run_id
        self._backtest_cache[run_id] = payload
        return payload

    def train_ml_models(self) -> dict[str, Any]:
        """Train chronological ML baselines across universe daily history and record model_runs."""
        from app.ml.dataset import build_chronological_dataset
        from app.ml.train import train_and_evaluate

        frames = []
        for inst in self.symbol_master.list_equities()[:20]:
            df = self.get_feature_frame(inst.symbol, "1d", inst.exchange)
            if not df.empty:
                frames.append(df)
        dataset = build_chronological_dataset(frames)
        results = []
        for model_name in ("logistic_regression", "random_forest", "hist_gb"):
            meta = train_and_evaluate(dataset, model_name=model_name)
            self.storage.save_model_run(meta)
            results.append(meta)
        if self.predictor is not None:
            self.predictor.load()
        return {"runs": results}

    def get_ml_drift_report(self) -> dict[str, Any]:
        try:
            import joblib
            from app.ml.drift import evaluate_feature_drift
        except ImportError:
            return {"status": "ML_OPTIONAL_UNAVAILABLE_IN_SLIM_RUNTIME", "features": {}}
        art_path = self.settings.models_path / "logistic_regression_latest.joblib"
        if not art_path.exists():
            return {"status": "NO_MODEL_TRAINED", "features": {}}
        art = joblib.load(art_path)
        frames = [self.get_feature_frame(i.symbol, "1d", i.exchange).tail(30) for i in self.symbol_master.list_equities()[:15]]
        recent = pd.concat([f for f in frames if not f.empty], ignore_index=True) if frames else pd.DataFrame()
        drift = evaluate_feature_drift(art.get("reference_quantiles", {}), recent)
        return {
            "model_version": art.get("model_version"),
            "calibration_status": art.get("calibration_status"),
            "features": drift,
        }

    def get_symbol_research_note(self, symbol: str) -> dict[str, Any]:
        """Evidence-grounded company overview (never invents missing facts)."""
        sym = symbol.upper()
        inst = self.symbol_master.get(sym, "NSE")
        if inst is None:
            return {"error": f"Unknown symbol: {sym}"}
        q = self.storage.get_latest_quote("NSE", sym)
        news = self.storage.list_news(symbol=sym, limit=10)
        funds = self.storage.list_fundamentals(symbol=sym)
        latest_fund = get_point_in_time_fundamental(funds, sym, self.clock.now_utc())
        signals = [s.model_dump() for s in self.storage.list_signals(limit=50) if s.symbol == sym][:5]

        # Sector peer comparison using stored quotes & point-in-time fundamentals
        peers = []
        for p in self.symbol_master.list_equities(sector=inst.sector):
            if p.symbol == sym:
                continue
            pq = self.storage.get_latest_quote(p.exchange, p.symbol)
            pf = get_point_in_time_fundamental(self.storage.list_fundamentals(symbol=p.symbol), p.symbol, self.clock.now_utc())
            peers.append({
                "symbol": p.symbol,
                "ltp": pq.ltp if pq else None,
                "change_pct": pq.change_pct if pq else None,
                "pe": pf.pe if pf else None,
                "roe_pct": pf.roe_pct if pf else None,
            })

        return {
            "instrument": inst.model_dump(),
            "quote": q.model_dump() if q else None,
            "fundamental_point_in_time": latest_fund.model_dump() if latest_fund else "data unavailable",
            "sector_peers": peers,
            "news": [n.model_dump() for n in news],
            "recent_signals": signals,
            "disclaimer": "Evidence summary sourced exclusively from local stored records; not investment advice.",
        }

    def answer_research_query(self, symbol: str, question: str) -> dict[str, Any]:
        """
        Evidence-grounded research assistant (Section 9.5):
        Summarises only retrieved, timestamped records; never invents quotes, filings, or stops.
        """
        note = self.get_symbol_research_note(symbol)
        if "error" in note:
            return {"symbol": symbol.upper(), "answer": "data unavailable: unknown instrument", "citations": []}

        q = note["quote"]
        fund = note["fundamental_point_in_time"]
        news = note["news"]
        sigs = note["recent_signals"]
        peers = note["sector_peers"]
        ql = question.lower()

        citations: list[str] = []
        lines: list[str] = []

        if q:
            lines.append(
                f"Latest Quote ({q['provider']}, {q['feed_mode']}, freshness={q['freshness']}): "
                f"{q['symbol']} LTP ₹{q['ltp']} at {q['exchange_timestamp']}."
            )
            citations.append(f"quote:{q['provider']}:{q['exchange_timestamp']}")
        else:
            lines.append("Quote: data unavailable.")

        if any(w in ql for w in ("signal", "why", "buy", "sell", "block", "reject", "stop", "target")):
            if sigs:
                s0 = sigs[0]
                lines.append(
                    f"Latest Signal [{s0['strategy_id']}]: status={s0['status']}, entry_zone={s0['entry_zone']}, "
                    f"stop_loss=₹{s0['stop_loss']} ({s0['stop_reason']}), evidence={s0['evidence']}, "
                    f"block_reasons={s0['block_reasons']}."
                )
                citations.append(f"signal:{s0['signal_id']}")
            else:
                lines.append("Signals: data unavailable (no recorded signal for this symbol).")

        if any(w in ql for w in ("news", "filing", "event", "announcement")):
            if news:
                for n in news[:3]:
                    tag = "OFFICIAL" if n["is_official_filing"] else ("RUMOR" if n["is_rumor"] else "NEWS")
                    lines.append(f"Filing/News [{tag}] ({n['published_at']}): {n['headline']} — {n['publisher']}.")
                    citations.append(f"news:{n['news_id']}")
            else:
                lines.append("Filings/News: data unavailable.")

        if any(w in ql for w in ("fundamental", "valuation", "pe", "roe", "peer", "compare", "profit")):
            if isinstance(fund, dict):
                lines.append(
                    f"Fundamentals ({fund['period']}, published {fund['published_at']}): "
                    f"Revenue ₹{fund.get('revenue_cr')} Cr, Net Profit ₹{fund.get('net_profit_cr')} Cr, "
                    f"PE={fund.get('pe')}, ROE={fund.get('roe_pct')}%."
                )
                citations.append(f"fundamental:{fund['period']}:{fund['published_at']}")
            else:
                lines.append("Fundamentals: data unavailable.")
            if peers:
                peer_txt = ", ".join(
                    f"{p['symbol']}(LTP={p['ltp']}, PE={p['pe']})" for p in peers[:4]
                )
                lines.append(f"Sector Peers: {peer_txt}.")

        if any(w in ql for w in ("paper", "portfolio", "trade", "position", "pnl", "order")):
            summary = self.paper_broker.get_portfolio_summary()
            pos = [p for p in summary["positions"] if p["symbol"] == symbol.upper()]
            lines.append(
                f"Paper Portfolio: Cash ₹{summary['available_cash_inr']}, Open Positions={len(summary['positions'])}, "
                f"Symbol Position={pos if pos else 'none'}."
            )
            citations.append("paper_ledger:sqlite")

        if len(lines) == 1:
            lines.append(
                f"Stored records: {len(sigs)} signal(s), {len(news)} news/filing item(s), "
                f"fundamentals={'available' if isinstance(fund, dict) else 'data unavailable'}."
            )

        return {
            "symbol": symbol.upper(),
            "question": question,
            "answer": " ".join(lines),
            "citations": citations,
            "grounded_only": True,
        }

    def get_watchlists(self) -> dict[str, list[str]]:
        return self._watchlists

    def upsert_watchlist(self, name: str, symbols: list[str]) -> dict[str, list[str]]:
        clean = [s.upper().strip() for s in symbols if self.symbol_master.get(s.upper().strip(), "NSE") is not None]
        self._watchlists[name] = clean
        return {name: clean}

    def get_smc_analysis(self, symbol: str, interval: str = "1d", exchange: str = "NSE") -> dict[str, Any]:
        df = self.get_feature_frame(symbol.upper(), interval=interval, exchange=exchange.upper())
        if df.empty:
            return {"error": f"No {interval} candles for {exchange}:{symbol}"}
        smc = compute_smc_analysis(df)
        return {
            "exchange": exchange.upper(),
            "symbol": symbol.upper(),
            "interval": interval,
            "as_of": str(df["timestamp"].iloc[-1]),
            "smc": smc.to_dict(),
        }

    def get_actionable_recommendations(self) -> list[dict[str, Any]]:
        """
        Unified universe recommendation matrix showing explicit BUY / SELL / HOLD / WATCH / EXIT / NO_TRADE
        guidance, entry zones, stops, targets, Supertrend, and SMC Order-Block bias.
        """
        quotes = {q.symbol: q for q in self.storage.list_latest_quotes()}
        sigs = self.storage.list_signals(limit=400)
        if not sigs:
            sigs = self.scan_signals(allow_research_historical=True)

        best_by_sym: dict[str, SignalCandidate] = {}
        priority = {
            SignalState.EXIT: 0,
            SignalState.BUY_SETUP: 1,
            SignalState.SELL_SETUP: 2,
            SignalState.HOLD: 3,
            SignalState.WATCH: 4,
            SignalState.NO_TRADE: 5,
        }
        for s in sigs:
            cur = best_by_sym.get(s.symbol)
            if cur is None or (priority.get(s.status, 9), -s.scorecard.total_score) < (priority.get(cur.status, 9), -cur.scorecard.total_score):
                best_by_sym[s.symbol] = s

        positions = {p["symbol"]: p for p in self.paper_broker.get_positions()}
        rows: list[dict[str, Any]] = []
        for inst in self.symbol_master.list_equities():
            sym = inst.symbol
            q = quotes.get(sym)
            df = self.get_feature_frame(sym, "1d", inst.exchange)
            if df.empty:
                continue
            last = df.iloc[-1]
            smc = compute_smc_analysis(df, swing_n=3, lookback=160)
            sig = best_by_sym.get(sym)
            pos = positions.get(sym)

            ltp = q.ltp if q else float(last["close"])
            st_bull = int(last.get("supertrend_dir", 1)) > 0

            if pos:
                sl = pos.get("stop_loss")
                tgt = pos.get("target_price")
                if sl is not None and ltp <= float(sl):
                    action = "EXIT"
                    trigger = f"Stop-loss hit (₹{ltp:.2f} <= ₹{float(sl):.2f})"
                elif tgt is not None and ltp >= float(tgt):
                    action = "EXIT"
                    trigger = f"Target hit (₹{ltp:.2f} >= ₹{float(tgt):.2f})"
                elif sig and sig.status == SignalState.SELL_SETUP:
                    action = "SELL_SETUP"
                    trigger = f"Bearish rejection near ₹{sig.entry_zone[0]:.2f} while holding"
                else:
                    action = "HOLD"
                    trigger = f"Holding {pos['quantity']} sh @ ₹{pos['avg_price']:.2f}; trail stop ₹{sl or 'N/A'}"
                entry_str = f"Avg ₹{pos['avg_price']:.2f}"
                stop_val = sl
                tgt_val = tgt
                rr_val = sig.reward_risk if sig else None
                qty_val = int(pos["quantity"])
            elif sig:
                action = sig.status.value
                if sig.status == SignalState.BUY_SETUP:
                    trigger = f"BUY on confirmation in ₹{sig.entry_zone[0]:.2f}–₹{sig.entry_zone[1]:.2f} ({sig.strategy_id})"
                elif sig.status == SignalState.SELL_SETUP:
                    trigger = f"SELL/AVOID near Bearish OB ₹{sig.entry_zone[0]:.2f}–₹{sig.entry_zone[1]:.2f}"
                elif sig.status == SignalState.WATCH:
                    trigger = f"WAIT for breakout/pullback trigger near ₹{sig.entry_zone[0]:.2f} ({sig.strategy_id})"
                else:
                    trigger = f"BLOCKED: {', '.join(sig.block_reasons[:2])}"
                entry_str = f"₹{sig.entry_zone[0]:.2f}–₹{sig.entry_zone[1]:.2f}"
                stop_val = sig.stop_loss
                tgt_val = sig.targets[0] if sig.targets else None
                rr_val = sig.reward_risk
                qty_val = sig.suggested_qty
            else:
                action = "WATCH"
                trigger = (
                    f"Wait for pullback to Bullish OB ₹{smc.active_order_blocks[0].lo:.2f}–₹{smc.active_order_blocks[0].hi:.2f}"
                    if smc.active_order_blocks and smc.active_order_blocks[0].direction == 1
                    else "No clean setup; wait for BOS/pullback"
                )
                entry_str = "-"
                stop_val = None
                tgt_val = None
                rr_val = None
                qty_val = 0

            rows.append({
                "symbol": sym,
                "name": inst.name,
                "sector": inst.sector,
                "ltp": round(ltp, 2),
                "change_pct": q.change_pct if q else 0.0,
                "action": action,
                "when_to_act": trigger,
                "entry_zone": entry_str,
                "stop_loss": stop_val,
                "target_1": tgt_val,
                "reward_risk": rr_val,
                "suggested_qty": qty_val,
                "smc_bias": smc.bias,
                "smc_zone": smc.premium_discount_zone,
                "supertrend": "BULL" if st_bull else "BEAR",
                "rsi_14": round(float(last["rsi_14"]), 1) if pd.notna(last.get("rsi_14")) else None,
                "rel_volume": round(float(last["rel_volume"]), 2) if pd.notna(last.get("rel_volume")) else None,
                "score": sig.scorecard.total_score if sig else 0.0,
                "source": q.provider if q else self.provider.name,
                "freshness": q.freshness.value if q else FreshnessState.HISTORICAL.value,
            })

        rows.sort(key=lambda r: (priority.get(SignalState(r["action"]), 9), -float(r["score"])))
        return rows

    async def refresh_live_yahoo(self, symbols: list[str] | None = None, max_symbols: int = 12) -> dict[str, Any]:
        """
        Fetch live/delayed quotes & daily history from Yahoo Finance (strictly tagged UNOFFICIAL).
        Never switches silently or labels Yahoo data as exchange-grade LIVE.
        """
        from app.data.providers.yahoo_research import YahooResearchProvider

        yahoo = YahooResearchProvider(self.symbol_master, self.calendar, clock=self.clock)
        await yahoo.connect()
        targets = self.symbol_master.list_indices()[:2] + self.symbol_master.list_equities()[:max_symbols]
        if symbols:
            sset = {s.upper().strip() for s in symbols}
            targets = [i for i in self.symbol_master.list_indices() + self.symbol_master.list_equities() if i.symbol in sset]

        updated = 0
        errors: list[str] = []
        now_utc = self.clock.now_utc()
        try:
            for inst in targets:
                try:
                    q = await yahoo.get_quote(inst.symbol, inst.exchange)
                    vq = self.quality_gate.validate_quote(q, now=now_utc, check_duplicate=False)
                    self.storage.save_raw_quote(yahoo.name, inst.exchange, inst.symbol, q.model_dump(), q.provider_event_id)
                    self.storage.upsert_normalized_quote(vq)

                    hist = await yahoo.get_historical(inst.symbol, now_utc - timedelta(days=360), now_utc, "1d", inst.exchange)
                    rep = self.quality_gate.validate_candles(hist, now=now_utc)
                    self.storage.save_candles(rep.valid_candles, also_write_parquet=True)
                    updated += 1
                except Exception as exc:
                    errors.append(f"{inst.symbol}: {exc}")
        finally:
            await yahoo.close()
        self._feature_cache.clear()

        self.storage.log_system_event(
            "yahoo_research",
            "INFO" if updated > 0 else "WARNING",
            "live_yahoo_refresh",
            f"Updated {updated} symbols (UNOFFICIAL feed); errors={len(errors)}",
            {"errors": errors[:5]},
        )
        return {
            "provider": "yahoo_research",
            "feed_mode": "unofficial",
            "updated": updated,
            "errors": errors,
        }

    def run_agents(self, symbol: str, exchange: str = "NSE") -> dict[str, Any]:
        from app.agents.coordinator import TradingAgentsCoordinator
        return TradingAgentsCoordinator(self).run_for_symbol(symbol, exchange)

    def run_automation_cycle(self) -> dict[str, Any]:
        """
        Execute one full automated monitoring cycle:
        1. Ensure universe quotes & features are loaded.
        2. Scan all 6 strategies + RiskGate.
        3. Monitor open paper positions for Stop-Loss / Target / 15:15 IST MIS square-off.
        4. Record system event and return summary.
        """
        if not self.storage.list_latest_quotes():
            self.bootstrap_sync()
        quotes = {q.symbol: q for q in self.storage.list_latest_quotes()}
        signals = self.scan_signals(allow_research_historical=True)

        now_ist = self.clock.now_ist()
        session = self.calendar.get_session_info(self.clock.now_utc())
        force_mis = bool(
            session.intraday_square_off_ist is not None
            and session.is_trading_day
            and now_ist >= session.intraday_square_off_ist
        )
        exits = self.paper_broker.check_exits_and_square_off(quotes, force_mis_square_off=force_mis)
        summary = {
            "as_of_ist": Clock.format_ist(self.clock.now_utc()),
            "signals_evaluated": len(signals),
            "buy_setups": sum(1 for s in signals if s.status == SignalState.BUY_SETUP),
            "sell_setups": sum(1 for s in signals if s.status == SignalState.SELL_SETUP),
            "blocked_signals": sum(1 for s in signals if s.status == SignalState.NO_TRADE),
            "exits_triggered": len(exits),
            "force_mis_square_off": force_mis,
        }
        self.storage.log_system_event(
            "automation",
            "INFO",
            "automation_cycle_complete",
            f"Cycle complete: {summary['buy_setups']} BUY, {summary['exits_triggered']} exits",
            summary,
        )
        return summary

    def get_data_health(self) -> dict[str, Any]:
        quotes = self.storage.list_latest_quotes()
        stale = [q.symbol for q in quotes if q.is_stale]
        invalid = [q.symbol for q in quotes if q.quality_status == QualityStatus.INVALID]
        return {
            "as_of_ist": Clock.format_ist(self.clock.now_utc()),
            "provider": self.provider.health().model_dump(),
            "total_quotes": len(quotes),
            "stale_symbols": stale,
            "invalid_symbols": invalid,
            "live_trading_enabled": False,
            "system_events": self.storage.get_system_events(limit=30),
            "risk_events": self.storage.list_risk_events(limit=30),
        }
