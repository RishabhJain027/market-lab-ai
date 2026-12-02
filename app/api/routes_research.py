from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_service
from app.service import MarketLabService


router = APIRouter(prefix="/api/v1", tags=["research"])


class BacktestRequest(BaseModel):
    symbol: str = "RELIANCE"
    strategy_id: str = "trend_pullback_v1"
    initial_capital_inr: float = Field(default=500000.0, gt=0)
    slippage_bps: float = Field(default=5.0, ge=0.0)
    run_walk_forward: bool = True


@router.post("/research/backtests")
def create_backtest(payload: BacktestRequest, svc: MarketLabService = Depends(get_service)):
    try:
        return svc.run_strategy_backtest(
            symbol=payload.symbol,
            strategy_id=payload.strategy_id,
            initial_capital_inr=payload.initial_capital_inr,
            slippage_bps=payload.slippage_bps,
            run_wf=payload.run_walk_forward,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/research/backtests/{run_id}")
def get_backtest(run_id: str, svc: MarketLabService = Depends(get_service)):
    res = svc._backtest_cache.get(run_id)
    if res is None:
        raise HTTPException(status_code=404, detail=f"Backtest run not found: {run_id}")
    return res


@router.post("/research/ml/train")
def train_ml(svc: MarketLabService = Depends(get_service)):
    try:
        return svc.train_ml_models()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/research/ml/status")
def ml_status(svc: MarketLabService = Depends(get_service)):
    return {
        "model_runs": svc.storage.list_model_runs(limit=10),
        "drift": svc.get_ml_drift_report(),
    }


@router.get("/research/symbol/{symbol}")
def symbol_research(symbol: str, svc: MarketLabService = Depends(get_service)):
    note = svc.get_symbol_research_note(symbol)
    if "error" in note:
        raise HTTPException(status_code=404, detail=note["error"])
    return note


@router.get("/research/assistant")
def research_assistant(symbol: str, question: str, svc: MarketLabService = Depends(get_service)):
    return svc.answer_research_query(symbol=symbol, question=question)


@router.get("/news")
def list_news(symbol: str | None = None, limit: int = 30, svc: MarketLabService = Depends(get_service)):
    items = svc.storage.list_news(symbol=symbol, limit=limit)
    return {"count": len(items), "items": [n.model_dump() for n in items]}
