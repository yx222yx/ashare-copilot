from fastapi import APIRouter

from app.api.market import Cache
from app.catalysts import service
from app.catalysts.schemas import (
    BriefCreate, BriefRead, CatalystHighlight, CatalystOverview, EventCreate, EventRead, PageLimit,
)
from app.guardrails.router import Db
from app.guardrails.schemas import NonBlank, Symbol

router = APIRouter(prefix="/api/catalysts", tags=["catalysts"])


@router.get("/overview")
def overview(db: Db, cache: Cache, refresh: bool = False) -> CatalystOverview:
    return service.get_overview(db, cache, refresh)


@router.post("/events", status_code=201)
def create_event(data: EventCreate, db: Db) -> EventRead:
    return service.create_event(db, data)


@router.get("/events")
def list_events(db: Db, limit: PageLimit = 20) -> list[EventRead]:
    return service.list_events(db, limit)


@router.post("/briefs", status_code=201)
def create_brief(data: BriefCreate, db: Db) -> BriefRead:
    return service.create_brief(db, data)


@router.get("/briefs")
def list_briefs(
    db: Db, symbol: Symbol | None = None, sector: NonBlank | None = None, limit: PageLimit = 20,
) -> list[BriefRead]:
    return service.list_briefs(db, symbol, sector, limit)


@router.get("/highlights")
def highlights(db: Db) -> dict[str, list[CatalystHighlight]]:
    return service.get_highlights(db)
