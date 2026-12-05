from typing import Annotated, TypeVar

from fastapi import APIRouter, Query, Response

from app.api.dependencies import SYMBOL_PATTERN, Cache, StockSymbol
from app.api.dependencies import get_market_cache as get_market_cache
from app.context.router import router as context_router
from app.providers.base import DailyBar, FinancialSummary, GlobalMarket, MarketOverview, NewsItem, StockQuote
from app.providers.cache_service import CacheResult

market_router = APIRouter(prefix="/api")
T = TypeVar("T")


def respond(result: CacheResult[T], response: Response) -> T:
    response.headers["X-Market-Cache"] = result.status
    return result.data


@market_router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@market_router.get("/market/overview")
def overview(cache: Cache, response: Response, refresh: bool = False) -> MarketOverview:
    return respond(cache.overview(refresh), response)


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
    days: Annotated[int, Query(ge=1, le=1000)] = 120, refresh: bool = False,
) -> list[DailyBar]:
    return respond(cache.bars(symbol, days, refresh), response)


@market_router.get("/stocks/{symbol}/quote")
def quote(symbol: StockSymbol, cache: Cache, response: Response, refresh: bool = False) -> StockQuote:
    return respond(cache.quote(symbol, refresh), response)


@market_router.get("/stocks/{symbol}/financials")
def financials(symbol: StockSymbol, cache: Cache, response: Response, refresh: bool = False) -> list[FinancialSummary]:
    return respond(cache.financials(symbol, refresh), response)


router = APIRouter()
router.include_router(market_router)
router.include_router(context_router)
