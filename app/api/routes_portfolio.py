from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_service
from app.data.schemas import FeedMode, FreshnessState, QualityStatus, ScorecardBreakdown, SignalCandidate, SignalState
from app.execution.broker_live_disabled import LiveBrokerDisabledStub, LiveTradingDisabledError
from app.execution.paper_broker import PaperOrderRequest
from app.service import MarketLabService


router = APIRouter(prefix="/api/v1", tags=["portfolio"])


class PaperOrderPayload(BaseModel):
    exchange: str = "NSE"
    symbol: str
    side: str = Field(pattern="^(BUY|SELL)$")
    quantity: int = Field(gt=0)
    order_type: str = Field(default="MARKET", pattern="^(MARKET|LIMIT)$")
    product: str = Field(default="CNC", pattern="^(CNC|MIS)$")
    limit_price: float | None = None
    stop_loss: float | None = None
    target_price: float | None = None
    strategy_id: str | None = "manual_paper"
    signal_id: str | None = None
    idempotency_key: str | None = None


class KillSwitchPayload(BaseModel):
    active: bool


@router.get("/portfolio/paper")
def get_paper_portfolio(svc: MarketLabService = Depends(get_service)):
    quotes = {q.symbol: q for q in svc.storage.list_latest_quotes()}
    return svc.paper_broker.get_portfolio_summary(quotes)


@router.post("/paper/orders")
def place_paper_order(payload: PaperOrderPayload, svc: MarketLabService = Depends(get_service)):
    sym = payload.symbol.upper()
    ex = payload.exchange.upper()
    inst = svc.symbol_master.get(sym, ex)
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Unknown instrument: {ex}:{sym}")

    q = svc.storage.get_latest_quote(ex, sym)
    if q is None:
        raise HTTPException(status_code=400, detail=f"No market quote available for {ex}:{sym}")

    quotes = {item.symbol: item for item in svc.storage.list_latest_quotes()}
    portfolio_snap = svc.paper_broker.get_portfolio_snapshot(quotes)

    decision = None
    if payload.side == "BUY":
        sl = payload.stop_loss if payload.stop_loss is not None else round(q.ltp * 0.97, 2)
        risk_ps = max(0.0, q.ltp - sl)
        sig = SignalCandidate(
            signal_id=payload.signal_id or "manual_order",
            strategy_id=payload.strategy_id or "manual_paper",
            exchange=ex,
            symbol=sym,
            side="BUY",
            status=SignalState.BUY_SETUP,
            timeframe="1d",
            current_price=q.ltp,
            entry_zone=(q.ltp, q.ltp),
            stop_loss=sl,
            stop_reason="Order stop-loss",
            targets=[payload.target_price or round(q.ltp * 1.05, 2)],
            risk_per_share=risk_ps,
            reward_risk=1.5,
            scorecard=ScorecardBreakdown(),
            data_timestamp=q.exchange_timestamp,
            source=q.provider,
            feed_mode=q.feed_mode,
            freshness=q.freshness,
            quality_status=q.quality_status,
            created_at=svc.clock.now_utc(),
        )
        decision = svc.risk_gate.evaluate(
            sig,
            portfolio=portfolio_snap,
            instrument=inst,
            is_intraday_strategy=(payload.product == "MIS"),
            allow_research_historical=True,
        )

    order = svc.paper_broker.place_order(
        PaperOrderRequest(
            exchange=ex,
            symbol=sym,
            side=payload.side,
            quantity=payload.quantity,
            order_type=payload.order_type,
            product=payload.product,
            limit_price=payload.limit_price,
            stop_loss=payload.stop_loss,
            target_price=payload.target_price,
            strategy_id=payload.strategy_id,
            signal_id=payload.signal_id,
            idempotency_key=payload.idempotency_key,
        ),
        market_price=q.ltp,
        risk_decision=decision,
    )
    return {"order": order, "risk_decision": decision.model_dump() if decision else None}


@router.post("/paper/orders/{order_id}/cancel")
def cancel_paper_order(order_id: str, svc: MarketLabService = Depends(get_service)):
    try:
        return {"order": svc.paper_broker.cancel_order(order_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/paper/kill-switch")
def toggle_kill_switch(payload: KillSwitchPayload, svc: MarketLabService = Depends(get_service)):
    return {"account": svc.paper_broker.set_kill_switch(payload.active)}


@router.post("/live/orders")
def live_order_blocked():
    stub = LiveBrokerDisabledStub()
    try:
        stub.submit_live_order()
    except LiveTradingDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
