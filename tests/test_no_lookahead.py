from __future__ import annotations

from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd

from app.core.calendar import ExchangeCalendar
from app.data.schemas import FeedMode, FreshnessState, FundamentalMetric, QualityStatus
from app.data.symbol_master import SymbolMaster
from app.data.providers.sample_feed import SampleReplayProvider
from app.features.fundamentals import get_point_in_time_fundamental
from app.features.news import parse_rss_items
from app.features.technical import compute_technical_features
from app.features.volume import compute_volume_features
from app.ml.dataset import build_chronological_dataset
from app.research.backtest import run_backtest
from app.research.walk_forward import run_parameter_sensitivity
from app.strategies.base import StrategyContext
from app.strategies.trend_pullback import TrendPullbackStrategy


def test_no_lookahead_perturbation_and_incomplete_bar():
    sm = SymbolMaster()
    cal = ExchangeCalendar()
    prov = SampleReplayProvider(sm, cal)
    end = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    start = end - timedelta(days=250)
    candles = prov.get_historical_sync("RELIANCE", start, end, "1d", "NSE")

    df_orig = pd.DataFrame([c.model_dump() for c in candles])
    split_idx = len(df_orig) - 20

    # Perturb all future candles strictly after split_idx
    df_perturbed = df_orig.copy()
    df_perturbed.loc[split_idx + 1 :, ["open", "high", "low", "close"]] *= 3.5
    df_perturbed.loc[split_idx + 1 :, "volume"] *= 10

    f_orig = compute_volume_features(compute_technical_features(df_orig))
    f_pert = compute_volume_features(compute_technical_features(df_perturbed))

    # Features up to split_idx MUST be bit-for-bit identical
    cols = ["ema_20", "ema_50", "sma_200", "rsi_14", "atr_14", "adx_14", "vwap", "prior_20_high"]
    pd.testing.assert_frame_equal(
        f_orig.loc[:split_idx, cols].reset_index(drop=True),
        f_pert.loc[:split_idx, cols].reset_index(drop=True),
    )

    # Strategy output at split_idx must be identical regardless of future perturbation
    strat = TrendPullbackStrategy()
    ctx = StrategyContext(
        exchange="NSE",
        symbol="RELIANCE",
        timeframe="1d",
        source="sample_replay",
        feed_mode=FeedMode.HISTORICAL,
        freshness=FreshnessState.HISTORICAL,
        quality_status=QualityStatus.VALID,
    )
    sig_orig = strat.evaluate(f_orig.iloc[: split_idx + 1], ctx)
    sig_pert = strat.evaluate(f_pert.iloc[: split_idx + 1], ctx)
    assert (sig_orig is None) == (sig_pert is None)
    if sig_orig and sig_pert:
        assert sig_orig.status == sig_pert.status
        assert sig_orig.stop_loss == sig_pert.stop_loss

    # Incomplete bar must be excluded by default
    df_with_incomplete = df_orig.copy()
    df_with_incomplete.loc[df_with_incomplete.index[-1], "is_complete"] = False
    f_inc = compute_technical_features(df_with_incomplete)
    assert len(f_inc) == len(df_orig) - 1


def test_point_in_time_fundamentals_no_leakage():
    metrics = [
        FundamentalMetric(
            symbol="TCS",
            period="Q1FY27",
            published_at=datetime(2026, 7, 15, 16, 0, tzinfo=timezone.utc),
            eps=32.0,
        ),
        FundamentalMetric(
            symbol="TCS",
            period="Q2FY27",
            published_at=datetime(2026, 10, 15, 16, 0, tzinfo=timezone.utc),
            eps=35.0,
        ),
    ]
    # Querying on 2026-09-01 must NOT see Q2FY27
    pit = get_point_in_time_fundamental(metrics, "TCS", datetime(2026, 9, 1, 10, 0, tzinfo=timezone.utc))
    assert pit is not None
    assert pit.period == "Q1FY27"


def test_backtest_gap_through_stop_and_same_bar_ambiguity():
    class DummyOnceStrategy:
        strategy_id = "dummy_v1"
        strategy_version = "1.0.0"
        timeframe = "1d"
        is_intraday = False

        def __init__(self):
            self.fired = False

        def evaluate(self, df: pd.DataFrame, ctx: StrategyContext):
            if self.fired:
                return None
            self.fired = True
            from app.strategies.base import build_signal_candidate, compute_scorecard
            from app.data.schemas import SignalState
            bar = df.iloc[-1]
            c = float(bar["close"])
            return build_signal_candidate(
                "dummy_v1", "1.0.0", ctx, SignalState.BUY_SETUP, "BUY",
                c, (c, c), c - 5.0, "test", [c + 5.0], "1d", "none",
                compute_scorecard(80, 80, 80, 80, 80, 80, 80),
                ["test"], ["test"], pd.to_datetime(bar["timestamp"], utc=True).to_pydatetime(),
            )

    dates = pd.date_range("2026-01-01", periods=5, freq="B", tz="UTC")
    # Bar 1 signals at close=100, stop=95, target=105
    # Bar 2 opens at 101 (entry fills on Bar 2 open, NOT Bar 1 close) and stays within [98, 103]
    # Bar 3 hits BOTH stop (low=94 <= 95) and target (high=108 >= 105) -> conservative MUST pick STOP_LOSS
    df = pd.DataFrame({
        "timestamp": dates,
        "symbol": ["TEST"] * 5,
        "open":  [100.0, 100.0, 101.0, 100.0, 100.0],
        "high":  [101.0, 101.0, 103.0, 108.0, 101.0],
        "low":   [99.0,  99.0,  98.0,  94.0,  99.0],
        "close": [100.0, 100.0, 101.0, 102.0, 100.0],
        "volume": [100000] * 5,
    })

    def _ctx(b):
        return StrategyContext("NSE", "TEST", "1d", "test", FeedMode.HISTORICAL, FreshnessState.HISTORICAL, QualityStatus.VALID)

    res = run_backtest(df, DummyOnceStrategy(), _ctx, warmup_bars=1, slippage_bps=0.0)
    assert len(res.trades) == 1
    tr = res.trades[0]
    assert tr.entry_price == 101.0  # Bar 2 open
    assert tr.exit_reason == "STOP_LOSS"
    assert tr.exit_price == 95.0

    # Now test gap-through-stop: Bar 3 opens at 90 (below stop=95) -> fills at 90, NOT 95!
    df_gap = df.copy()
    df_gap.loc[3, "open"] = 90.0
    df_gap.loc[3, "low"] = 89.0
    df_gap.loc[3, "high"] = 93.0
    res_gap = run_backtest(df_gap, DummyOnceStrategy(), _ctx, warmup_bars=1, slippage_bps=0.0)
    assert res_gap.trades[0].exit_reason == "GAP_THROUGH_STOP"
    assert res_gap.trades[0].exit_price == 90.0


def test_ml_chronological_split_embargo():
    sm = SymbolMaster()
    cal = ExchangeCalendar()
    prov = SampleReplayProvider(sm, cal)
    end = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    start = end - timedelta(days=480)
    candles = prov.get_historical_sync("INFY", start, end, "1d", "NSE")
    df = compute_technical_features(pd.DataFrame([c.model_dump() for c in candles]))
    df = compute_volume_features(df)

    ds = build_chronological_dataset([df], horizon_bars=10, embargo_bars=10)
    assert pd.to_datetime(ds.train_end) < pd.to_datetime(ds.val_end) < pd.to_datetime(ds.test_end)
    assert len(ds.X_train) > 0 and len(ds.X_val) > 0 and len(ds.X_test) > 0


def test_rss_parser_and_sensitivity():
    rss = """<rss><channel>
    <item><title>TCS wins major banking deal</title><link>https://example.com/1</link><pubDate>Tue, 01 Dec 2026 10:00:00 +0000</pubDate><source>NSE Exchange</source></item>
    <item><title>TCS wins major banking deal</title><link>https://example.com/2</link><pubDate>Tue, 01 Dec 2026 10:05:00 +0000</pubDate><source>Press</source></item>
    </channel></rss>"""
    items = parse_rss_items(rss, "TCS")
    assert len(items) == 1
    assert items[0].event_type == "order_win"
    assert items[0].is_official_filing is True

    sm = SymbolMaster()
    cal = ExchangeCalendar()
    prov = SampleReplayProvider(sm, cal)
    end = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    candles = prov.get_historical_sync("RELIANCE", end - timedelta(days=220), end, "1d", "NSE")
    df = compute_volume_features(compute_technical_features(pd.DataFrame([c.model_dump() for c in candles])))

    def _ctx(b):
        return StrategyContext("NSE", "RELIANCE", "1d", "sample_replay", FeedMode.HISTORICAL, FreshnessState.HISTORICAL, QualityStatus.VALID)

    grid = run_parameter_sensitivity(df, TrendPullbackStrategy(), _ctx, slippage_grid_bps=(2.0, 10.0), holding_grid_bars=(10, 20))
    assert len(grid) == 4
