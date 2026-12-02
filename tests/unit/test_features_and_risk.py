from __future__ import annotations

from datetime import datetime, timezone
import numpy as np
import pandas as pd
import pytest

from app.data.schemas import (
    FeedMode,
    FreshnessState,
    InstrumentStatus,
    QualityStatus,
    ScorecardBreakdown,
    SignalCandidate,
    SignalState,
)
from app.data.symbol_master import SymbolMaster
from app.execution.broker_live_disabled import LiveBrokerDisabledStub, LiveTradingDisabledError
from app.features.order_blocks import compute_smc_analysis
from app.features.technical import compute_technical_features
from app.features.volume import compute_volume_features
from app.research.costs import compute_indian_equity_leg_cost, compute_round_trip_cost
from app.risk.gate import RiskGate
from app.risk.limits import PortfolioSnapshot, RiskLimits
from app.risk.sizing import calculate_position_size
from app.risk.stops import compute_atr_stop, compute_risk_per_share, compute_trailing_stop


def _make_sample_signal(**overrides) -> SignalCandidate:
    now = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    defaults = dict(
        signal_id="sig_test_1",
        strategy_id="trend_pullback_v1",
        exchange="NSE",
        symbol="RELIANCE",
        side="BUY",
        status=SignalState.BUY_SETUP,
        timeframe="1d",
        current_price=1000.0,
        entry_zone=(998.0, 1002.0),
        stop_loss=980.0,
        stop_reason="ATR stop",
        targets=[1040.0],
        risk_per_share=20.0,
        reward_risk=2.0,
        scorecard=ScorecardBreakdown(total_score=75.0),
        data_timestamp=now,
        source="dhan",
        feed_mode=FeedMode.REALTIME,
        freshness=FreshnessState.LIVE,
        quality_status=QualityStatus.VALID,
        created_at=now,
    )
    defaults.update(overrides)
    return SignalCandidate(**defaults)


def test_technical_indicators_and_vwap():
    dates = pd.date_range("2026-01-01 09:15:00+05:30", periods=60, freq="B")
    closes = np.linspace(100.0, 160.0, 60)
    df = pd.DataFrame({
        "timestamp": dates.tz_convert("UTC"),
        "open": closes - 0.5,
        "high": closes + 1.0,
        "low": closes - 1.0,
        "close": closes,
        "volume": np.full(60, 10000),
        "is_complete": [True] * 60,
    })
    feat = compute_technical_features(df)
    feat = compute_volume_features(feat)
    last = feat.iloc[-1]
    assert last["sma_20"] == pytest.approx(np.mean(closes[-20:]), rel=1e-4)
    assert last["rsi_14"] > 90.0  # monotonic uptrend
    assert last["atr_14"] > 0.0
    assert pd.notna(last["vwap"])


def test_indian_costs_and_position_sizing():
    # Delivery leg
    cnc_buy = compute_indian_equity_leg_cost(1000.0, 100, "BUY", product="CNC")
    assert cnc_buy.stt_inr == pytest.approx(100.0)       # 0.1% of 100,000
    assert cnc_buy.stamp_duty_inr == pytest.approx(15.0) # 0.015% of 100,000

    # Intraday leg
    mis_sell = compute_indian_equity_leg_cost(1000.0, 100, "SELL", product="MIS")
    assert mis_sell.stt_inr == pytest.approx(25.0)       # 0.025% of 100,000
    assert mis_sell.stamp_duty_inr == 0.0
    assert mis_sell.brokerage_inr == 20.0

    charges, slip = compute_round_trip_cost(1000.0, 1020.0, 100, product="CNC", slippage_bps=5.0)
    assert charges > 200.0
    assert slip > 0.0

    # Sizing capped by risk budget: ₹500,000 * 0.5% = ₹2,500 / ₹50 risk = 50 shares
    sz = calculate_position_size(500000.0, 500000.0, 500.0, 450.0, risk_fraction=0.005)
    assert sz.quantity == 50
    assert sz.planned_loss_inr == 2500.0

    # Capped by liquidity participation (1% of 2000 = 20 shares)
    sz_liq = calculate_position_size(500000.0, 500000.0, 500.0, 450.0, avg_daily_volume=2000)
    assert sz_liq.quantity == 20
    assert sz_liq.limiting_factor == "liquidity_participation"


def test_stops_and_risk_gate_blocks():
    assert compute_risk_per_share(500.0, 495.0, "BUY") == 5.0
    assert compute_atr_stop(500.0, 10.0, 1.5, "BUY") == 485.0
    assert compute_trailing_stop(485.0, 520.0, 10.0, 2.0, "BUY") == 500.0
    assert compute_trailing_stop(500.0, 505.0, 10.0, 2.0, "BUY") == 500.0  # never widens

    sm = SymbolMaster()
    inst = sm.get("RELIANCE", "NSE")
    gate = RiskGate()
    portfolio = PortfolioSnapshot(equity_inr=500000.0, available_cash_inr=500000.0)

    # Normal valid pass
    ok = gate.evaluate(_make_sample_signal(), portfolio, instrument=inst)
    assert ok.approved is True
    assert ok.decision == "PASS"
    assert ok.adjusted_qty > 0

    # Stale feed -> BLOCK
    stale_sig = _make_sample_signal(freshness=FreshnessState.STALE)
    blk_stale = gate.evaluate(stale_sig, portfolio, instrument=inst)
    assert blk_stale.approved is False
    assert "stale_data_feed" in blk_stale.reasons

    # Kill switch -> BLOCK
    blk_ks = gate.evaluate(
        _make_sample_signal(),
        PortfolioSnapshot(equity_inr=500000.0, available_cash_inr=500000.0, kill_switch_active=True),
        instrument=inst,
    )
    assert blk_ks.approved is False
    assert "kill_switch_active" in blk_ks.reasons

    # Averaging down -> BLOCK
    blk_avg = gate.evaluate(
        _make_sample_signal(),
        PortfolioSnapshot(equity_inr=500000.0, available_cash_inr=500000.0, open_symbols={"RELIANCE"}),
        instrument=inst,
    )
    assert blk_avg.approved is False
    assert "averaging_down_blocked_existing_position" in blk_avg.reasons

    # Risk engine exception -> MUST fail closed (BLOCK)
    broken_gate = RiskGate(limits=RiskLimits())
    blk_exc = broken_gate.evaluate(None, portfolio, instrument=inst)  # type: ignore[arg-type]
    assert blk_exc.approved is False
    assert blk_exc.decision == "BLOCK"
    assert any(r.startswith("risk_engine_exception:") for r in blk_exc.reasons)


def test_live_broker_disabled():
    stub = LiveBrokerDisabledStub()
    with pytest.raises(LiveTradingDisabledError):
        stub.submit_live_order(symbol="RELIANCE", quantity=1)


def test_smc_order_blocks_and_supertrend():
    dates = pd.date_range("2026-01-01 09:15:00+05:30", periods=90, freq="B")
    # Create swing-down then strong impulsive break up to form Bullish OB + FVG + BOS
    base = np.concatenate([
        np.linspace(100, 110, 20),
        np.linspace(110, 95, 15),
        np.linspace(95, 130, 35),
        np.linspace(130, 122, 20),
    ])
    df = pd.DataFrame({
        "timestamp": dates.tz_convert("UTC"),
        "open": base - 0.6,
        "high": base + 1.4,
        "low": base - 1.4,
        "close": base + 0.5,
        "volume": np.full(90, 50000),
        "is_complete": [True] * 90,
    })
    feat = compute_technical_features(df)
    assert "supertrend_dir" in feat.columns
    assert "pivot_p" in feat.columns

    smc = compute_smc_analysis(feat, swing_n=3)
    assert smc.bias in {"BULLISH", "BEARISH", "NEUTRAL"}
    assert len(smc.structure_events) > 0
    assert smc.swing_high is not None and smc.swing_low is not None
    assert smc.premium_discount_zone in {"DISCOUNT", "EQUILIBRIUM", "PREMIUM"}
