from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.api.deps import get_service
from app.core.clock import Clock
from app.data.schemas import sanitize_for_json
from app.service import MarketLabService


router = APIRouter(prefix="/api/v1", tags=["market"])


class WatchlistPayload(BaseModel):
    name: str
    symbols: list[str]


@router.get("/market/indices")
def list_indices(svc: MarketLabService = Depends(get_service)):
    return {
        "as_of": Clock.format_ist(svc.clock.now_utc()),
        "indices": svc.get_indices(),
    }


@router.get("/market/instruments")
def list_instruments(q: str = Query(default=""), svc: MarketLabService = Depends(get_service)):
    items = svc.symbol_master.search(q) if q.strip() else svc.symbol_master.list_equities()
    equities = [i.model_dump() for i in items if not i.is_index]
    return {"count": len(equities), "instruments": equities}


@router.get("/market/overview")
def market_overview(svc: MarketLabService = Depends(get_service)):
    return svc.get_market_overview()


@router.get("/market/quote/{exchange}/{symbol}")
def get_quote(exchange: str, symbol: str, svc: MarketLabService = Depends(get_service)):
    q = svc.storage.get_latest_quote(exchange.upper(), symbol.upper())
    if q is None:
        raise HTTPException(status_code=404, detail=f"Quote not found for {exchange}:{symbol}")
    return {
        "as_of": Clock.format_ist(q.exchange_timestamp),
        "source": q.provider,
        "feed_mode": q.feed_mode.value,
        "quality_status": q.quality_status.value,
        "quote": q.model_dump(),
    }


@router.get("/market/candles/{exchange}/{symbol}")
def get_candles(
    exchange: str,
    symbol: str,
    interval: str = Query(default="5m", pattern="^(1m|5m|15m|1h|1d)$"),
    limit: int = Query(default=200, ge=1, le=2000),
    svc: MarketLabService = Depends(get_service),
):
    df = svc.get_feature_frame(symbol.upper(), interval=interval, exchange=exchange.upper())
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No candles found for {exchange}:{symbol} ({interval})")
    sub = df.tail(limit).copy()
    sub["timestamp"] = sub["timestamp"].astype(str)
    records = sanitize_for_json(sub.to_dict(orient="records"))
    last = records[-1]
    return {
        "as_of": last["timestamp"],
        "source": last.get("provider", svc.provider.name),
        "feed_mode": last.get("feed_mode", svc.provider.feed_mode.value),
        "quality_status": last.get("quality_status", "valid"),
        "interval": interval,
        "count": len(records),
        "candles": records,
    }


@router.get("/screener")
def screener(
    strategy: str | None = Query(default=None),
    sector: str | None = Query(default=None),
    min_rel_vol: float = Query(default=0.0, ge=0.0),
    limit: int = Query(default=50, ge=1, le=200),
    svc: MarketLabService = Depends(get_service),
):
    items = svc.run_screener(strategy_filter=strategy, sector=sector, min_rel_vol=min_rel_vol)[:limit]
    return {
        "as_of": Clock.format_ist(svc.clock.now_utc()),
        "source": svc.provider.name,
        "feed_mode": svc.provider.feed_mode.value,
        "count": len(items),
        "results": items,
    }


@router.get("/watchlists")
def get_watchlists(svc: MarketLabService = Depends(get_service)):
    return {"watchlists": svc.get_watchlists()}


@router.post("/watchlists")
def save_watchlist(payload: WatchlistPayload, svc: MarketLabService = Depends(get_service)):
    updated = svc.upsert_watchlist(payload.name, payload.symbols)
    return {"watchlist": updated}


@router.get("/market/smc/{exchange}/{symbol}")
def get_smc(
    exchange: str,
    symbol: str,
    interval: str = Query(default="1d", pattern="^(5m|15m|1h|1d)$"),
    svc: MarketLabService = Depends(get_service),
):
    res = svc.get_smc_analysis(symbol=symbol, interval=interval, exchange=exchange)
    if "error" in res:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@router.post("/market/refresh-live")
async def refresh_live_yahoo(
    symbols: list[str] | None = None,
    svc: MarketLabService = Depends(get_service),
):
    return await svc.refresh_live_yahoo(symbols=symbols)
