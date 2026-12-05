from contextlib import asynccontextmanager

import httpx
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.ai.router import router as ai_router
from app.api.market import router
from app.backtest.router import router as backtest_router
from app.catalysts.router import router as catalysts_router
from app.db.base import SessionLocal, engine
from app.db.init_db import init_db
from app.guardrails.router import router as guardrails_router
from app.guardrails.sentinel import configure_sentinel_scheduler
from app.ledger.router import router as ledger_router
from app.providers.base import MarketDataProvider, UpstreamError
from app.providers.market_provider import build_market_provider
from app.reviews.router import router as reviews_router
from app.strategies.router import router as strategies_router


def create_app(
    provider: MarketDataProvider | None = None,
    bind: Engine = engine,
    *,
    enable_scheduler: bool = False,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        init_db(bind)
        session_factory = (
            SessionLocal if bind is engine else sessionmaker(bind=bind, expire_on_commit=False)
        )
        application.state.session_factory = session_factory
        with httpx.Client(timeout=5, follow_redirects=True) as client:
            market_provider = provider or build_market_provider(client)
            application.state.market_provider = market_provider
            scheduler = None
            if enable_scheduler:
                scheduler = BackgroundScheduler()
                configure_sentinel_scheduler(scheduler, session_factory, market_provider)
                scheduler.start()
            try:
                yield
            finally:
                if scheduler is not None:
                    scheduler.shutdown(wait=False)

    application = FastAPI(title="AShare Copilot", lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Market-Cache"],
    )

    @application.exception_handler(UpstreamError)
    async def upstream_unavailable(request: Request, error: UpstreamError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Market data upstream unavailable"})

    application.include_router(router)
    application.include_router(backtest_router)
    application.include_router(guardrails_router)
    application.include_router(catalysts_router)
    application.include_router(ai_router)
    application.include_router(ledger_router)
    application.include_router(reviews_router)
    application.include_router(strategies_router)
    return application


app = create_app(enable_scheduler=True)
