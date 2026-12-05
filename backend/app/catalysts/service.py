from collections import defaultdict
from collections.abc import Callable
from datetime import timedelta
from typing import TypeVar

from sqlalchemy import select, union
from sqlalchemy.orm import Session

from app.catalysts.models import CatalystBrief, ManualCatalystEvent
from app.catalysts.schemas import (
    BriefCreate, BriefRead, CatalystHighlight, CatalystOverview, EventCreate, EventRead,
)
from app.guardrails.models import LIVE_STATUSES, TradePlan, WatchlistItem, utc_now
from app.providers.base import UpstreamError
from app.providers.cache_service import CacheResult, MarketCache

HIGHLIGHT_WINDOW = timedelta(days=7)
NEWS_LIMIT = 30
T = TypeVar("T")


def market_fact(fetch: Callable[[], CacheResult[T]], fallback: T) -> CacheResult[T]:
    try:
        return fetch()
    except UpstreamError:
        return CacheResult(fallback, "UNAVAILABLE")


def create_event(db: Session, data: EventCreate) -> EventRead:
    event = ManualCatalystEvent(**data.model_dump(mode="python", exclude={"url"}),
                                url=str(data.url) if data.url else None)
    db.add(event)
    db.flush()
    result = EventRead.model_validate(event)
    db.commit()
    return result


def list_events(db: Session, limit: int = 20) -> list[EventRead]:
    events = db.scalars(select(ManualCatalystEvent).order_by(
        ManualCatalystEvent.published_at.desc(), ManualCatalystEvent.id.desc(),
    ).limit(limit))
    return [EventRead.model_validate(event) for event in events]


def create_brief(db: Session, data: BriefCreate) -> BriefRead:
    brief = CatalystBrief(**data.model_dump())
    db.add(brief)
    db.flush()
    result = BriefRead.model_validate(brief)
    db.commit()
    return result


def list_briefs(
    db: Session, symbol: str | None = None, sector: str | None = None, limit: int = 20,
) -> list[BriefRead]:
    query = select(CatalystBrief).order_by(CatalystBrief.created_at.desc(), CatalystBrief.id.desc())
    if symbol is None and sector is None:
        return [BriefRead.model_validate(brief) for brief in db.scalars(query.limit(limit))]

    matches = []
    with db.scalars(query.execution_options(yield_per=100)) as briefs:
        for brief in briefs:
            if symbol is not None and symbol not in brief.affected_symbols_json:
                continue
            if sector is not None and sector not in brief.affected_sectors_json:
                continue
            matches.append(BriefRead.model_validate(brief))
            if len(matches) >= limit:
                break
    return matches


def get_overview(db: Session, market_cache: MarketCache, refresh: bool = False) -> CatalystOverview:
    global_market = market_fact(lambda: market_cache.global_market(refresh=refresh), None)
    news = market_fact(lambda: market_cache.news(symbol=None, limit=NEWS_LIMIT, refresh=refresh), [])
    return CatalystOverview(
        global_market=global_market.data, global_market_status=global_market.status,
        provider_news=news.data, provider_news_status=news.status,
        manual_events=list_events(db), recent_briefs=list_briefs(db),
    )


def get_highlights(db: Session) -> dict[str, list[CatalystHighlight]]:
    tracked = set(db.scalars(union(
        select(WatchlistItem.symbol),
        select(TradePlan.symbol).where(TradePlan.status.in_(LIVE_STATUSES)),
    )))
    if not tracked:
        return {}

    now = utc_now()
    cutoff = now - HIGHLIGHT_WINDOW
    highlights: dict[str, list[CatalystHighlight]] = defaultdict(list)
    events = db.scalars(select(ManualCatalystEvent).where(
        ManualCatalystEvent.published_at.between(cutoff, now),
    ))
    for event in events:
        badge = CatalystHighlight(
            kind="event", id=event.id, title=event.title, source=event.source, occurred_at=event.published_at,
        )
        for symbol in tracked.intersection(event.symbols_json):
            highlights[symbol].append(badge)

    briefs = db.scalars(select(CatalystBrief).where(CatalystBrief.created_at.between(cutoff, now)))
    for brief in briefs:
        badge = CatalystHighlight(
            kind="brief", id=brief.id, title=brief.title, source=brief.source, occurred_at=brief.created_at,
        )
        for symbol in tracked.intersection(brief.affected_symbols_json):
            highlights[symbol].append(badge)

    for badges in highlights.values():
        badges.sort(key=lambda badge: (badge.occurred_at, badge.kind, badge.id), reverse=True)
    return dict(sorted(highlights.items()))
