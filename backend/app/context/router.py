from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.api.dependencies import SYMBOL_PATTERN, Cache, StockSymbol
from app.context.builder import ContextBuilder, NewsHours, ReviewDays
from app.db.base import get_db
from app.guardrails.models import Track

router = APIRouter(prefix="/api/context", tags=["context"])
Format = Literal["json", "markdown"]
OptionalSymbol = Annotated[str, Query(pattern=rf"^(?:{SYMBOL_PATTERN})?$")]


def get_builder(db: Annotated[Session, Depends(get_db)], cache: Cache) -> ContextBuilder:
    return ContextBuilder(db, cache)


Builder = Annotated[ContextBuilder, Depends(get_builder)]


def respond(bundle: dict, format: Format):
    if format == "markdown":
        return PlainTextResponse(bundle["markdown"], media_type="text/markdown")
    return bundle


@router.get("/market")
def market(builder: Builder, refresh: bool = False, format: Format = "json"):
    return respond(builder.build_market_context(refresh), format)


@router.get("/stock/{symbol}")
def stock(symbol: StockSymbol, builder: Builder, refresh: bool = False, format: Format = "json"):
    return respond(builder.build_stock_context(symbol, refresh), format)


@router.get("/global-news")
def global_news(
    builder: Builder, hours: NewsHours = 48, symbol: OptionalSymbol = "",
    refresh: bool = False, format: Format = "json",
):
    return respond(builder.build_global_and_news_context(hours, symbol or None, refresh), format)


@router.get("/review")
def review(
    builder: Builder, days: ReviewDays = 30, track: Track | Literal[""] = "",
    symbol: OptionalSymbol = "", format: Format = "json",
):
    return respond(builder.build_review_context(days, track or None, symbol or None), format)
