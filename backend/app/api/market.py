from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy.orm import Session

from app.config import settings
from app.db.base import get_db
from app.providers.base import DailyBar, FinancialSummary, GlobalMarket, MarketOverview, NewsItem, StockQuote
from app.providers.cache_service import CacheResult, MarketCache

router = APIRouter(prefix="/api")
SYMBOL_PATTERN = r"(?:[03468][0-9]{5}|92[0-9]{4})"
StockSymbol = Annotated[str, Path(pattern=rf"^{SYMBOL_PATTERN}$")]
T = TypeVar("T")


def get_market_cache(request: Request, db: Annotated[Session, Depends(get_db)]) -> MarketCache:
    return MarketCache(db, request.app.state.market_provider, settings.intraday_poll_interval_seconds)


Cache = Annotated[MarketCache, Depends(get_market_cache)]


def respond(result: CacheResult[T], response: Response) -> T:
    response.headers["X-Market-Cache"] = result.status
    return result.data


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/market/overview")
def overview(cache: Cache, response: Response, refresh: bool = False) -> MarketOverview:
    return respond(cache.overview(refresh), response)


@router.get("/market/global")
def global_market(cache: Cache, response: Response, refresh: bool = False) -> GlobalMarket:
    return respond(cache.global_market(refresh), response)


@router.get("/market/news")
def news(
    cache: Cache, response: Response,
    symbol: Annotated[str, Query(pattern=rf"^(?:{SYMBOL_PATTERN})?$")] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    refresh: bool = False,
) -> list[NewsItem]:
    return respond(cache.news(symbol or None, limit, refresh), response)


@router.get("/stocks/{symbol}/bars")
def bars(
    symbol: StockSymbol, cache: Cache, response: Response,
    days: Annotated[int, Query(ge=1, le=1000)] = 120, refresh: bool = False,
) -> list[DailyBar]:
    return respond(cache.bars(symbol, days, refresh), response)


@router.get("/stocks/{symbol}/quote")
def quote(symbol: StockSymbol, cache: Cache, response: Response, refresh: bool = False) -> StockQuote:
    return respond(cache.quote(symbol, refresh), response)


@router.get("/stocks/{symbol}/financials")
def financials(symbol: StockSymbol, cache: Cache, response: Response, refresh: bool = False) -> list[FinancialSummary]:
    return respond(cache.financials(symbol, refresh), response)
