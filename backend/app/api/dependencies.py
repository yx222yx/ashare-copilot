from typing import Annotated

from fastapi import Depends, Path, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.db.base import get_db
from app.providers.cache_service import MarketCache

SYMBOL_PATTERN = r"(?:[03468][0-9]{5}|92[0-9]{4})"
StockSymbol = Annotated[str, Path(pattern=rf"^{SYMBOL_PATTERN}$")]


def get_market_cache(request: Request, db: Annotated[Session, Depends(get_db)]) -> MarketCache:
    return MarketCache(db, request.app.state.market_provider, settings.intraday_poll_interval_seconds)


Cache = Annotated[MarketCache, Depends(get_market_cache)]
