from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.api.market import Cache, StockSymbol
from app.db.base import get_db
from app.guardrails.models import PlanStatus, Stage, Track
from app.guardrails.schemas import (
    AlertRead, DeviationRead, DraftInput, Guidance, PlanRead, PlanReviseInput, SettingsRead, SettingsUpdate,
    Symbol, TrackSwitch, WatchlistInput, WatchlistRead, WatchlistUpdate,
)
from app.guardrails.sentinel import SignalSentinel, market_snapshot
from app.guardrails.service import (
    GuardrailConflict, GuardrailNotFound, GuardrailService, GuardrailValidationError,
)
from app.providers.base import UpstreamError


class GuardrailRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except GuardrailNotFound as error:
                raise HTTPException(404, str(error)) from error
            except GuardrailConflict as error:
                raise HTTPException(409, str(error)) from error
            except GuardrailValidationError as error:
                raise HTTPException(422, str(error)) from error
            except UpstreamError as error:
                raise HTTPException(503, "Market data upstream unavailable") from error

        return handle


router = APIRouter(prefix="/api", tags=["guardrails"], route_class=GuardrailRoute)
Db = Annotated[Session, Depends(get_db)]


def get_service(db: Db) -> GuardrailService:
    return GuardrailService(db)


Service = Annotated[GuardrailService, Depends(get_service)]


@router.get("/settings", response_model=SettingsRead)
def get_settings(service: Service):
    return service.get_settings()


@router.put("/settings", response_model=SettingsRead)
def update_settings(data: SettingsUpdate, service: Service):
    return service.update_settings(data)


@router.get("/watchlist", response_model=list[WatchlistRead])
def list_watchlist(service: Service, track: Track | None = None, stage: Stage | None = None):
    return service.list_watchlist(track=track, stage=stage)


@router.post("/watchlist", response_model=WatchlistRead)
def upsert_watchlist(data: WatchlistInput, service: Service):
    return service.upsert_watchlist(data)


@router.patch("/watchlist/{symbol}", response_model=WatchlistRead)
def patch_watchlist(symbol: StockSymbol, data: WatchlistUpdate, service: Service):
    return service.patch_watchlist(symbol, data)


@router.delete("/watchlist/{symbol}", status_code=204)
def delete_watchlist(symbol: StockSymbol, service: Service) -> Response:
    service.delete_watchlist(symbol)
    return Response(status_code=204)


@router.get("/plans", response_model=list[PlanRead])
def list_plans(
    service: Service, symbol: Symbol | None = None, status: PlanStatus | None = None, track: Track | None = None,
):
    return service.list_plans(symbol=symbol, status=status, track=track)


@router.post("/plans/draft", response_model=PlanRead)
def create_or_update_draft(data: DraftInput, service: Service):
    return service.create_or_update_draft(data)


@router.post("/plans/{plan_id}/lock", response_model=PlanRead)
def lock_plan(plan_id: int, service: Service):
    return service.lock_plan(plan_id)


@router.post("/plans/{plan_id}/revise", response_model=PlanRead)
def revise_plan(plan_id: int, data: PlanReviseInput, service: Service):
    return service.revise_plan(plan_id, data.draft_id, data.reason)


@router.delete("/plans/{plan_id}", status_code=204)
def delete_draft(plan_id: int, service: Service) -> Response:
    service.delete_draft(plan_id)
    return Response(status_code=204)


@router.post("/plans/{plan_id}/close", response_model=PlanRead)
def close_plan(plan_id: int, service: Service, force: bool = False):
    return service.close_plan(plan_id, force)


@router.post("/plans/{symbol}/switch-track", response_model=DeviationRead)
def switch_track(symbol: StockSymbol, data: TrackSwitch, service: Service):
    return service.switch_track(symbol, data.to_track, data.reason)


@router.get("/deviations", response_model=list[DeviationRead])
def list_deviations(service: Service, symbol: Symbol | None = None, include_corrected: bool = False):
    return service.list_deviations(symbol=symbol, include_corrected=include_corrected)


@router.get("/alerts", response_model=list[AlertRead])
def list_alerts(service: Service, symbol: Symbol | None = None, is_read: bool | None = None):
    return service.list_alerts(symbol=symbol, is_read=is_read)


@router.post("/alerts/scan", response_model=list[AlertRead])
def scan_alerts(db: Db, service: Service, cache: Cache):
    cache.quote_ttl = service.get_settings().poll_interval_seconds
    return SignalSentinel().scan_all(db, cache)


@router.post("/alerts/{alert_id}/read", response_model=AlertRead)
def read_alert(alert_id: int, service: Service):
    return service.read_alert(alert_id)


@router.get("/guardrails/guidance/{symbol}")
def get_guidance(symbol: StockSymbol, service: Service, cache: Cache) -> Guidance:
    if not service.live_plans(symbol):
        raise GuardrailNotFound("No live Trade Plan for this symbol")
    cache.quote_ttl = service.get_settings().poll_interval_seconds
    quote, bars = market_snapshot(cache, symbol)
    plans = service.live_plans(symbol)
    if not plans:
        raise GuardrailNotFound("No live Trade Plan for this symbol")
    return SignalSentinel.evaluate(quote, bars, plans[0])
