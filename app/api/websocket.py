from __future__ import annotations

import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.api.deps import get_service
from app.core.clock import Clock
from app.notifications.alerts import alert_bus


router = APIRouter(tags=["websocket"])


@router.websocket("/ws/market")
async def ws_market(websocket: WebSocket):
    await websocket.accept()
    svc = get_service()
    try:
        while True:
            quotes = svc.storage.list_latest_quotes()
            payload = {
                "as_of": Clock.format_ist(svc.clock.now_utc()),
                "provider": svc.provider.name,
                "feed_mode": svc.provider.feed_mode.value,
                "quotes": [
                    {
                        "symbol": q.symbol,
                        "exchange": q.exchange,
                        "ltp": q.ltp,
                        "change_pct": q.change_pct,
                        "freshness": q.freshness.value,
                        "quality_status": q.quality_status.value,
                    }
                    for q in quotes[:20]
                ],
            }
            await websocket.send_json(payload)
            await asyncio.sleep(5.0)
    except WebSocketDisconnect:
        return


@router.websocket("/ws/alerts")
async def ws_alerts(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            await websocket.send_json({"alerts": alert_bus.list_recent(limit=20)})
            await asyncio.sleep(3.0)
    except WebSocketDisconnect:
        return
