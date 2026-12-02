from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import get_service
from app.core.clock import Clock
from app.service import MarketLabService


router = APIRouter(prefix="/api/v1", tags=["signals"])


@router.get("/signals")
def list_signals(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    svc: MarketLabService = Depends(get_service),
):
    signals = svc.storage.list_signals(status=status, limit=limit)
    return {
        "as_of": Clock.format_ist(svc.clock.now_utc()),
        "count": len(signals),
        "signals": [s.model_dump() for s in signals],
    }


@router.post("/signals/scan")
def trigger_signal_scan(svc: MarketLabService = Depends(get_service)):
    signals = svc.scan_signals(allow_research_historical=True)
    return {
        "as_of": Clock.format_ist(svc.clock.now_utc()),
        "count": len(signals),
        "signals": [s.model_dump() for s in signals],
    }


@router.get("/signals/{signal_id}")
def get_signal(signal_id: str, svc: MarketLabService = Depends(get_service)):
    signals = svc.storage.list_signals(limit=500)
    for s in signals:
        if s.signal_id == signal_id:
            return s.model_dump()
    raise HTTPException(status_code=404, detail=f"Signal not found: {signal_id}")


@router.get("/recommendations")
def get_recommendations(svc: MarketLabService = Depends(get_service)):
    rows = svc.get_actionable_recommendations()
    return {
        "as_of": Clock.format_ist(svc.clock.now_utc()),
        "count": len(rows),
        "recommendations": rows,
    }


@router.post("/agents/analyze/{symbol}")
def run_agents(symbol: str, exchange: str = "NSE", svc: MarketLabService = Depends(get_service)):
    res = svc.run_agents(symbol=symbol, exchange=exchange)
    if "error" in res:
        raise HTTPException(status_code=404, detail=res["error"])
    return res
