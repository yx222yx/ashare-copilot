from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.api.market import router
from app.db.base import SessionLocal, engine
from app.db.init_db import init_db
from app.providers.base import MarketDataProvider, UpstreamError
from app.providers.market_provider import build_market_provider


def create_app(provider: MarketDataProvider | None = None, bind: Engine = engine) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        init_db(bind)
        application.state.session_factory = (
            SessionLocal if bind is engine else sessionmaker(bind=bind, expire_on_commit=False)
        )
        with httpx.Client(timeout=5, follow_redirects=True) as client:
            application.state.market_provider = provider or build_market_provider(client)
            yield

    application = FastAPI(title="AShare Copilot", lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["GET"],
        expose_headers=["X-Market-Cache"],
    )

    @application.exception_handler(UpstreamError)
    async def upstream_unavailable(request: Request, error: UpstreamError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Market data upstream unavailable"})

    application.include_router(router)
    return application


app = create_app()
