from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.deps import get_service
from app.api.routes_market import router as market_router
from app.api.routes_portfolio import router as portfolio_router
from app.api.routes_research import router as research_router
from app.api.routes_signals import router as signals_router
from app.api.routes_system import router as system_router
from app.api.websocket import router as ws_router
from app.core.config import get_settings
from app.core.logging import configure_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    override_fn = app.dependency_overrides.get(get_service)
    svc = override_fn() if override_fn is not None else get_service()
    # Bootstrap local dataset if empty so the dashboard & API work immediately
    if not svc.storage.list_latest_quotes():
        svc.bootstrap_sync()
    yield
    await svc.provider.close()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Market Lab AI",
        description="Local-first Indian equity market intelligence, research, backtesting & paper-trading platform",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(system_router)
    app.include_router(market_router)
    app.include_router(signals_router)
    app.include_router(portfolio_router)
    app.include_router(research_router)
    app.include_router(ws_router)

    public_dir = Path(__file__).resolve().parent.parent / "public"
    if public_dir.exists():
        app.mount("/", StaticFiles(directory=str(public_dir), html=True), name="frontend")

    return app


app = create_app()
