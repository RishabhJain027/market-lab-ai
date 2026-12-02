from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_service
from app.core.clock import Clock
from app.notifications.alerts import alert_bus
from app.service import MarketLabService


router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/health")
def health(svc: MarketLabService = Depends(get_service)):
    return {
        "status": "ok",
        "app": "Market Lab AI",
        "mode": "PAPER_ONLY",
        "live_trading_enabled": False,
        "as_of": Clock.format_ist(svc.clock.now_utc()),
        "provider": svc.provider.name,
        "feed_mode": svc.provider.feed_mode.value,
    }


@router.get("/system/data-health")
def data_health(svc: MarketLabService = Depends(get_service)):
    return svc.get_data_health()


@router.post("/system/bootstrap")
async def bootstrap_data(svc: MarketLabService = Depends(get_service)):
    return await svc.bootstrap()


@router.get("/system/alerts")
def get_alerts(limit: int = 50):
    return {"alerts": alert_bus.list_recent(limit=limit)}


@router.post("/system/run-automation")
def run_automation(svc: MarketLabService = Depends(get_service)):
    return svc.run_automation_cycle()
