from typing import Annotated, TypeVar

from fastapi import APIRouter, Path, Query, Response

from app.api.dependencies import SYMBOL_PATTERN, Cache, StockSymbol
from app.api.dependencies import get_market_cache as get_market_cache
from app.context.router import router as context_router
from app.providers.base import (
    DailyBar, FinancialSummary, GlobalMarket, MarketOverview, NewsItem, PriceAdjustment, SectorDetail, SectorFlow,
    SectorKind, SectorOrder, StockQuote,
)
from app.providers.cache_service import CacheResult

market_router = APIRouter(prefix="/api")
T = TypeVar("T")
IndexCode = Annotated[str, Path(pattern=r"^(?:sh|sz)[0-9]{6}$")]
SectorCode = Annotated[str, Path(pattern=r"^[A-Za-z0-9_]+$")]


def respond(result: CacheResult[T], response: Response) -> T:
    response.headers["X-Market-Cache"] = result.status
    return result.data


@market_router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@market_router.get("/market/overview")
def overview(cache: Cache, response: Response, refresh: bool = False) -> MarketOverview:
    return respond(cache.overview(refresh), response)


@market_router.get("/market/indices/{index_code}/bars")
def index_bars(
    index_code: IndexCode, cache: Cache, response: Response,
    days: Annotated[int, Query(ge=1, le=1000)] = 120, refresh: bool = False,
) -> list[DailyBar]:
    return respond(cache.index_bars(index_code, days, refresh), response)


@market_router.get("/market/sectors")
def sectors(
    cache: Cache, response: Response, kind: SectorKind = "industry",
    limit: Annotated[int, Query(ge=1, le=100)] = 30, refresh: bool = False,
) -> list[SectorFlow]:
    return respond(cache.sectors(kind, limit, refresh), response)


@market_router.get("/market/sectors/{code}/constituents")
def sector_detail(
    code: SectorCode, cache: Cache, response: Response, kind: SectorKind = "industry", name: str = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 30, refresh: bool = False, order: SectorOrder = "desc",
) -> SectorDetail:
    return respond(cache.sector_detail(code, kind, name, limit, refresh, order=order), response)


@market_router.get("/market/global")
def global_market(cache: Cache, response: Response, refresh: bool = False) -> GlobalMarket:
    return respond(cache.global_market(refresh), response)


@market_router.get("/market/news")
def news(
    cache: Cache, response: Response,
    symbol: Annotated[str, Query(pattern=rf"^(?:{SYMBOL_PATTERN})?$")] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    refresh: bool = False,
) -> list[NewsItem]:
    return respond(cache.news(symbol or None, limit, refresh), response)


@market_router.get("/stocks/{symbol}/bars")
def bars(
    symbol: StockSymbol, cache: Cache, response: Response,
    days: Annotated[int, Query(ge=1, le=1000)] = 120, refresh: bool = False, adj: PriceAdjustment = "raw",
) -> list[DailyBar]:
    return respond(cache.bars(symbol, days, refresh, adj=adj), response)


@market_router.get("/stocks/{symbol}/quote")
def quote(symbol: StockSymbol, cache: Cache, response: Response, refresh: bool = False) -> StockQuote:
    return respond(cache.quote(symbol, refresh), response)


@market_router.get("/stocks/{symbol}/financials")
def financials(symbol: StockSymbol, cache: Cache, response: Response, refresh: bool = False) -> list[FinancialSummary]:
    return respond(cache.financials(symbol, refresh), response)


router = APIRouter()
router.include_router(market_router)
router.include_router(context_router)
