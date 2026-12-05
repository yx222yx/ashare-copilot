import json
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import fmean
from typing import Annotated, TypeVar

from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.service import list_analyses
from app.catalysts.models import CatalystBrief, ManualCatalystEvent
from app.catalysts.schemas import BriefRead, EventRead
from app.catalysts.service import NEWS_LIMIT, market_fact
from app.config import settings
from app.guardrails.models import (
    LIVE_STATUSES, MARKET_TIMEZONE, AlertEvent, PortfolioSettings, Track, TradePlan, WatchlistItem, utc_now,
)
from app.guardrails.schemas import PlanRead, WatchlistRead, as_utc
from app.guardrails.sentinel import BAR_COUNT, SignalSentinel, trading_date
from app.guardrails.service import GuardrailService
from app.ledger.schemas import ExecutionRead
from app.ledger.service import LedgerService
from app.providers.base import DailyBar, StockQuote
from app.providers.cache_service import CacheResult, MarketCache

NewsHours = Annotated[int, Field(ge=1, le=8760)]
ReviewDays = Annotated[int, Field(ge=1, le=36500)]
TECHNICAL_WINDOW = 60
RECENT_LIMIT = 20
ALERT_WINDOW = timedelta(hours=24)
STOCK_NEWS_WINDOW = timedelta(days=7)
T = TypeVar("T")


def _fresh_fact(fetch: Callable[[], CacheResult[T]], fallback: T) -> CacheResult[T]:
    result = market_fact(fetch, fallback)
    if result.status == "STALE":
        return CacheResult(fallback, "UNAVAILABLE")
    return result


def _bundle(title: str, facts: dict, summary: Sequence[str] = ()) -> dict:
    sections = [f"# {title}", *summary]
    for key, value in facts.items():
        label = key.replace("_", " ").capitalize()
        if value is None or isinstance(value, (str, int, float)):
            sections.append(f"**{label}** — {value if value is not None else '—'}")
        else:
            data = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
            sections.append(f"## {label}\n\n```json\n{data}\n```")
    return {**facts, "markdown": "\n\n".join(sections) + "\n"}


def _technicals(bars: Sequence[DailyBar], quote: StockQuote | None) -> dict:
    recent = bars[-TECHNICAL_WINDOW:]
    result = {
        "bar_count": len(recent),
        "last_bar_date": recent[-1].trade_date.isoformat() if recent else None,
    }
    for days in (5, 10, 20):
        result[f"ma{days}"] = fmean(bar.close for bar in recent[-days:]) if len(recent) >= days else None

    for days in (20, TECHNICAL_WINDOW):
        window = recent[-days:]
        for field, aggregate in (("high", max), ("low", min)):
            level = aggregate(getattr(bar, field) for bar in window) if len(window) == days else None
            result[f"{field}_{days}d"] = level
            result[f"distance_from_{days}d_{field}_pct"] = (
                (quote.price / level - 1) * 100 if quote is not None and level and level > 0 else None
            )

    baseline = fmean(bar.volume for bar in recent[-5:]) if len(recent) >= 5 else None
    result["vol_ratio_5"] = (
        quote.volume / baseline
        if quote is not None and quote.volume is not None and baseline and baseline > 0
        else None
    )
    return result


class ContextBuilder:
    def __init__(self, db: Session, market_cache: MarketCache):
        self.db = db
        self.cache = market_cache
        self.guardrails = GuardrailService(db)
        self.ledger = LedgerService(db)

    @staticmethod
    def _guidance(
        plan: TradePlan | PlanRead, quote: CacheResult[StockQuote | None], bars: CacheResult[list[DailyBar]],
    ) -> dict:
        if quote.data is None:
            return {"plan_id": plan.id, "status": "UNAVAILABLE", "data": None}
        return {
            "plan_id": plan.id,
            "status": "AVAILABLE",
            "bars_status": bars.status,
            "data": SignalSentinel.evaluate(quote.data, bars.data, plan).model_dump(mode="json"),
        }

    def portfolio_status(self, *, include_guidance: bool = True) -> dict:
        portfolio = self.ledger.get_summary().model_dump(mode="json")
        saved = self.db.get(PortfolioSettings, 1)
        caps = {
            "A": saved.track_a_max_ratio if saved else settings.track_a_max_ratio,
            "B": saved.track_b_max_ratio if saved else settings.track_b_max_ratio,
        }
        if include_guidance and saved is not None:
            self.cache.quote_ttl = saved.poll_interval_seconds
        live = self.db.scalars(select(TradePlan).where(TradePlan.status.in_(LIVE_STATUSES)))
        # Copy plan fields before MarketCache closes its read transactions.
        plans = {plan.id: PlanRead.model_validate(plan) for plan in live}
        for track, summary in portfolio["tracks"].items():
            cap = Decimal(str(caps[track]))
            allocated = sum(
                (Decimal(str(plan.planned_position_ratio)) for plan in plans.values() if plan.track == track),
                Decimal(0),
            )
            summary["quota"] = {
                "max_ratio": float(cap),
                "allocated_ratio": float(allocated),
                "remaining_ratio": float(cap - allocated),
            }
            if include_guidance:
                for holding in summary["holdings"]:
                    plan = plans.get(holding["plan_id"])
                    holding["guidance"] = self._holding_guidance(plan) if plan else None
        return portfolio

    def _holding_guidance(self, plan: PlanRead) -> dict:
        quote = _fresh_fact(lambda: self.cache.quote(plan.symbol, refresh=False), None)
        bars = (
            _fresh_fact(lambda: self.cache.bars(plan.symbol, days=BAR_COUNT, refresh=False), [])
            if quote.data is not None else CacheResult([], "UNAVAILABLE")
        )
        return self._guidance(plan, quote, bars)

    def build_market_context(self, refresh: bool = False) -> dict:
        overview = _fresh_fact(lambda: self.cache.overview(refresh), None)
        global_market = _fresh_fact(lambda: self.cache.global_market(refresh), None)
        now = utc_now()
        recent_alert_count = self.db.scalar(select(func.count(AlertEvent.id)).where(
            AlertEvent.created_at.between(now - ALERT_WINDOW, now),
        ))
        return _bundle("Market context", {
            "market_overview": overview.data.model_dump(mode="json", exclude={"sector_flows"}) if overview.data else None,
            "market_overview_status": overview.status,
            "sector_flows": [flow.model_dump(mode="json") for flow in overview.data.sector_flows] if overview.data else [],
            "sector_flows_status": overview.status,
            "global_market": global_market.data.model_dump(mode="json") if global_market.data else None,
            "global_market_status": global_market.status,
            "portfolio": self.portfolio_status(include_guidance=False),
            "recent_alert_count": recent_alert_count,
            "alert_window_hours": 24,
        })

    def _news(self, symbol: str | None, cutoff: datetime, now: datetime, refresh: bool) -> CacheResult[list[dict]]:
        news = _fresh_fact(lambda: self.cache.news(symbol, limit=NEWS_LIMIT, refresh=refresh), [])
        items = [
            item.model_dump(mode="json") for item in news.data
            if cutoff <= as_utc(item.published_at) <= now
        ]
        return CacheResult(items, news.status)

    def _briefs(self, symbol: str | None, cutoff: datetime, now: datetime) -> list[dict]:
        query = select(CatalystBrief).where(CatalystBrief.created_at.between(cutoff, now)).order_by(
            CatalystBrief.created_at.desc(), CatalystBrief.id.desc(),
        )
        if symbol is None:
            query = query.limit(RECENT_LIMIT)
        briefs = []
        with self.db.scalars(query.execution_options(yield_per=100)) as rows:
            for brief in rows:
                if symbol is None or symbol in brief.affected_symbols_json:
                    briefs.append(BriefRead.model_validate(brief).model_dump(mode="json"))
                    if len(briefs) == RECENT_LIMIT:
                        break
        return briefs

    def build_stock_context(self, symbol: str, refresh: bool = False) -> dict:
        quote = _fresh_fact(lambda: self.cache.quote(symbol, refresh), None)
        bars = _fresh_fact(lambda: self.cache.bars(symbol, TECHNICAL_WINDOW + 1, refresh), [])
        financials = _fresh_fact(lambda: self.cache.financials(symbol, refresh), [])
        now = utc_now()
        cutoff = now - STOCK_NEWS_WINDOW
        news = self._news(symbol, cutoff, now, refresh)

        reference_date = trading_date(quote.data) if quote.data else now.astimezone(MARKET_TIMEZONE).date()
        completed = sorted(
            (bar for bar in bars.data if bar.symbol == symbol and bar.trade_date < reference_date),
            key=lambda bar: bar.trade_date,
        )
        technicals = _technicals(completed, quote.data)
        technicals_status = bars.status
        if not completed:
            technicals_status = "UNAVAILABLE"
        elif len(completed) < TECHNICAL_WINDOW or quote.data is None:
            technicals_status = "PARTIAL"

        watch = self.db.scalar(select(WatchlistItem).where(WatchlistItem.symbol == symbol))
        plans = self.guardrails.list_plans(symbol=symbol)
        live_plans = [plan for plan in plans if plan.status in LIVE_STATUSES]
        reports = sorted(financials.data, key=lambda row: row.report_date, reverse=True)[:4]
        return _bundle(f"Stock context — {symbol}", {
            "symbol": symbol,
            "quote": quote.data.model_dump(mode="json") if quote.data else None,
            "quote_status": quote.status,
            "technicals": technicals,
            "technicals_status": technicals_status,
            "bars_status": bars.status,
            "financials": [report.model_dump(mode="json") for report in reports],
            "financials_status": financials.status,
            "watchlist_item": WatchlistRead.model_validate(watch).model_dump(mode="json") if watch else None,
            "live_plans": [PlanRead.model_validate(plan).model_dump(mode="json") for plan in live_plans],
            "historical_plans": [
                PlanRead.model_validate(plan).model_dump(mode="json")
                for plan in plans if plan.status not in LIVE_STATUSES
            ],
            "guidance": [self._guidance(plan, quote, bars) for plan in live_plans],
            "recent_analyses": [
                row.model_dump(mode="json") for row in list_analyses(self.db, symbol, RECENT_LIMIT)
            ],
            "recent_briefs": self._briefs(symbol, cutoff, now),
            "provider_news": news.data,
            "provider_news_status": news.status,
            "recent_executions": [
                ExecutionRead.model_validate(row).model_dump(mode="json")
                for row in self.ledger.list_executions(symbol=symbol, limit=RECENT_LIMIT)
            ],
        })

    def build_global_and_news_context(
        self, hours: int = 48, symbol: str | None = None, refresh: bool = False,
    ) -> dict:
        global_market = _fresh_fact(lambda: self.cache.global_market(refresh), None)
        now = utc_now()
        cutoff = now - timedelta(hours=hours)
        news = self._news(symbol, cutoff, now, refresh)
        events = self.db.scalars(select(ManualCatalystEvent).where(
            ManualCatalystEvent.published_at.between(cutoff, now),
        ).order_by(ManualCatalystEvent.published_at.desc(), ManualCatalystEvent.id.desc()))
        manual_events = [
            EventRead.model_validate(event).model_dump(mode="json")
            for event in events if symbol is None or not event.symbols_json or symbol in event.symbols_json
        ]
        watchlist = self.guardrails.list_watchlist()
        tracks = self.ledger.get_summary().tracks
        return _bundle("Global markets and news", {
            "hours": hours,
            "symbol": symbol,
            "global_market": global_market.data.model_dump(mode="json") if global_market.data else None,
            "global_market_status": global_market.status,
            "provider_news": news.data,
            "provider_news_status": news.status,
            "manual_events": manual_events,
            "recent_briefs": self._briefs(symbol, cutoff, now),
            "tracks": {
                track: {
                    "holding_symbols": [holding.symbol for holding in summary.holdings],
                    "watchlist_symbols": [item.symbol for item in watchlist if item.track == track],
                }
                for track, summary in tracks.items()
            },
        })

    def build_review_context(
        self, days: int = 30, track: Track | None = None, symbol: str | None = None, *, end: datetime | None = None,
    ) -> dict:
        review = self.ledger.get_review_context(days, track, symbol, end=end)
        summary = [
            f"- **Track {name}** — {len(row.executions)} executions, {len(row.deviations)} Plan Deviations, "
            f"{len(row.holdings)} open holdings, realized PnL {row.realized_pnl:,.2f} CNY."
            for name, row in review.tracks.items()
        ]
        return _bundle("Trade Ledger review", {**review.model_dump(mode="json"), "symbol": symbol}, summary)
