from __future__ import annotations

from datetime import datetime, timezone
from fastapi.testclient import TestClient

from app.api.deps import get_service
from app.core.clock import Clock
from app.data.storage import MarketStorage
from app.execution.paper_broker import PaperBroker, PaperOrderRequest
from app.main import create_app
from app.service import MarketLabService


def test_paper_broker_lifecycle_and_restart_recovery(tmp_path):
    db_file = tmp_path / "paper_test.db"
    pq_dir = tmp_path / "parquet"
    storage = MarketStorage(db_path=db_file, parquet_dir=pq_dir)
    clock = Clock(lambda: datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc))

    broker1 = PaperBroker(storage, clock=clock)
    init_acct = broker1.get_account()
    assert init_acct["cash_inr"] == 500000.0

    # Place BUY order with idempotency key
    req = PaperOrderRequest(
        exchange="NSE",
        symbol="RELIANCE",
        side="BUY",
        quantity=10,
        order_type="MARKET",
        product="CNC",
        stop_loss=1250.0,
        target_price=1400.0,
        idempotency_key="idem-buy-1",
    )
    o1 = broker1.place_order(req, market_price=1300.0)
    o1_dup = broker1.place_order(req, market_price=1300.0)
    assert o1["order_id"] == o1_dup["order_id"]
    assert o1["status"] == "FILLED"

    # Simulate app restart with fresh PaperBroker instance on same SQLite DB
    broker2 = PaperBroker(storage, clock=clock)
    positions = broker2.get_positions()
    assert len(positions) == 1
    assert positions[0]["symbol"] == "RELIANCE"
    assert positions[0]["quantity"] == 10

    # Kill switch blocks new orders
    broker2.set_kill_switch(True)
    blocked = broker2.place_order(
        PaperOrderRequest(exchange="NSE", symbol="TCS", side="BUY", quantity=5),
        market_price=4000.0,
    )
    assert blocked["status"] == "REJECTED"
    assert "kill_switch_active" in blocked["reject_reason"]

    # Clear kill switch and close RELIANCE position
    broker2.set_kill_switch(False)
    o_sell = broker2.place_order(
        PaperOrderRequest(exchange="NSE", symbol="RELIANCE", side="SELL", quantity=10),
        market_price=1350.0,
    )
    assert o_sell["status"] == "FILLED"
    assert len(broker2.get_positions()) == 0
    assert broker2.get_account()["realised_pnl_today_inr"] > 0


def test_fastapi_end_to_end(tmp_path):
    storage = MarketStorage(db_path=tmp_path / "api_test.db", parquet_dir=tmp_path / "pq")
    svc = MarketLabService(storage=storage)

    app = create_app()
    app.dependency_overrides[get_service] = lambda: svc

    with TestClient(app) as client:
        # 1. Health & Vercel Web Frontend
        h = client.get("/api/v1/health")
        assert h.status_code == 200
        assert h.json()["live_trading_enabled"] is False

        home = client.get("/")
        assert home.status_code == 200
        assert "Market Lab AI" in home.text

        inst_res = client.get("/api/v1/market/instruments?q=RELIANCE")
        assert inst_res.status_code == 200
        assert inst_res.json()["count"] >= 1

        # 2. Bootstrap sample data
        b = client.post("/api/v1/system/bootstrap")
        assert b.status_code == 200
        assert b.json()["quotes_updated"] > 10

        # 3. Indices & Quote & Candles
        idx = client.get("/api/v1/market/indices")
        assert idx.status_code == 200
        assert len(idx.json()["indices"]) >= 5

        q = client.get("/api/v1/market/quote/NSE/RELIANCE")
        assert q.status_code == 200
        assert q.json()["feed_mode"] == "historical"

        c = client.get("/api/v1/market/candles/NSE/RELIANCE?interval=1d&limit=100")
        assert c.status_code == 200
        assert c.json()["count"] == 100

        c_nifty = client.get("/api/v1/market/candles/NSE/NIFTY%2050?interval=1d&limit=140")
        assert c_nifty.status_code == 200
        assert c_nifty.json()["count"] > 0

        c_5m = client.get("/api/v1/market/candles/NSE/RELIANCE?interval=5m&limit=140")
        assert c_5m.status_code == 200
        assert c_5m.json()["count"] > 0

        # 4. Screener & Signals scan
        scr = client.get("/api/v1/screener?strategy=momentum")
        assert scr.status_code == 200
        assert scr.json()["count"] > 0

        sig = client.post("/api/v1/signals/scan")
        assert sig.status_code == 200
        assert "signals" in sig.json()

        # 5. Paper Order + Portfolio + Live Order Disabled
        po = client.post(
            "/api/v1/paper/orders",
            json={"exchange": "NSE", "symbol": "RELIANCE", "side": "BUY", "quantity": 5, "stop_loss": 1200.0},
        )
        assert po.status_code == 200
        assert po.json()["order"]["status"] == "FILLED"

        pf = client.get("/api/v1/portfolio/paper")
        assert pf.status_code == 200
        assert len(pf.json()["positions"]) == 1

        live = client.post("/api/v1/live/orders")
        assert live.status_code == 403

        # 6. Backtest & ML Train
        bt = client.post("/api/v1/research/backtests", json={"symbol": "RELIANCE", "strategy_id": "trend_pullback_v1"})
        assert bt.status_code == 200
        run_id = bt.json()["run_id"]
        bt_get = client.get(f"/api/v1/research/backtests/{run_id}")
        assert bt_get.status_code == 200

        ml = client.post("/api/v1/research/ml/train")
        assert ml.status_code == 200
        assert len(ml.json()["runs"]) == 3

        # 6b. Grounded Research Assistant
        ra = client.get("/api/v1/research/assistant?symbol=TCS&question=What do fundamentals and peers show?")
        assert ra.status_code == 200
        assert ra.json()["grounded_only"] is True
        assert "Q2FY27" in ra.json()["answer"]

        # 6c. Order-Block SMC, Actionable Recommendations & 7-Agent Coordinator
        smc = client.get("/api/v1/market/smc/NSE/RELIANCE?interval=1d")
        assert smc.status_code == 200
        assert "smc" in smc.json()

        recs = client.get("/api/v1/recommendations")
        assert recs.status_code == 200
        assert recs.json()["count"] > 0

        ag = client.post("/api/v1/agents/analyze/RELIANCE")
        assert ag.status_code == 200
        assert len(ag.json()["steps"]) == 7

        ag_mm = client.post("/api/v1/agents/analyze/M%26M")
        assert ag_mm.status_code == 200
        assert len(ag_mm.json()["steps"]) == 7

        auto_res = client.post("/api/v1/system/run-automation")
        assert auto_res.status_code == 200
        assert auto_res.json()["signals_evaluated"] > 0

        # 7. Data Health
        dh = client.get("/api/v1/system/data-health")
        assert dh.status_code == 200
        assert dh.json()["live_trading_enabled"] is False
