from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import time
from typing import Generic, TypeVar
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.providers import models
from app.providers.base import (
    DailyBar, FinancialSummary, GlobalMarket, MarketDataProvider,
    MarketOverview, NewsItem, PriceAdjustment, SectorDetail, SectorFlow, SectorKind, SectorOrder, StockQuote,
    UpstreamError,
)


T = TypeVar("T")


@dataclass(frozen=True)
class CacheResult(Generic[T]):
    data: T
    status: str


class MarketCache:
    def __init__(self, session: Session, provider: MarketDataProvider, quote_ttl: int = 120):
        self.session = session
        self.provider = provider
        self.quote_ttl = quote_ttl

    def _get(
        self, model: type[models.CachedDataset], scope: str, schema: type[T],
        fetch: Callable[[int], T], ttl: timedelta, refresh: bool,
        coverage: int = 0, keep_daily_snapshots: bool = False,
    ) -> CacheResult[T]:
        adapter = TypeAdapter(schema)
        if keep_daily_snapshots:
            cached = self.session.scalar(select(model).order_by(model.fetched_at.desc()).limit(1))
        else:
            cached = self.session.get(model, scope)
        saved = (cached.fetched_at, cached.coverage, cached.payload) if cached else None
        # End the read transaction before making a network request.
        self.session.rollback()
        if saved and not refresh and saved[1] >= coverage and time() - saved[0] < ttl.total_seconds():
            return CacheResult(adapter.validate_python(saved[2]), "HIT")

        requested = max(coverage, saved[1]) if saved else coverage
        started_at = time()
        try:
            data = fetch(requested)
        except UpstreamError:
            if saved:
                return CacheResult(adapter.validate_python(saved[2]), "STALE")
            raise
        if keep_daily_snapshots:
            scope = datetime.fromtimestamp(started_at, ZoneInfo("Asia/Shanghai")).date().isoformat()
        statement = insert(model).values(
            scope=scope, fetched_at=started_at, coverage=requested,
            payload=adapter.dump_python(data, mode="json"),
        )
        self.session.execute(statement.on_conflict_do_update(
            index_elements=[model.scope],
            set_={
                "fetched_at": statement.excluded.fetched_at,
                "coverage": statement.excluded.coverage,
                "payload": statement.excluded.payload,
            },
            where=(model.fetched_at <= statement.excluded.fetched_at)
            & (model.coverage <= statement.excluded.coverage),
        ))
        self.session.commit()
        return CacheResult(data, "MISS")

    def bars(
        self, symbol: str, days: int, refresh: bool = False, adj: PriceAdjustment = "raw",
    ) -> CacheResult[list[DailyBar]]:
        cache_symbol = f"{symbol}:qfq" if adj == "qfq" else symbol

        def fetch(count: int) -> list[DailyBar]:
            if adj == "qfq":
                return self.provider.get_bars(symbol, count, adj=adj)
            return self.provider.get_bars(symbol, count)

        result = self._get(
            models.StockDailyBar, cache_symbol, list[DailyBar], fetch,
            timedelta(hours=4), refresh, coverage=days,
        )
        return CacheResult(result.data[-days:], result.status)

    def index_bars(self, index_code: str, days: int, refresh: bool) -> CacheResult[list[DailyBar]]:
        result = self._get(
            models.StockDailyBar, f"idx:{index_code}", list[DailyBar],
            lambda count: self.provider.get_index_bars(index_code, count),
            timedelta(hours=4), refresh, coverage=days,
        )
        return CacheResult(result.data[-days:], result.status)

    def sectors(self, kind: SectorKind, limit: int, refresh: bool) -> CacheResult[list[SectorFlow]]:
        result = self._get(
            models.SectorRankSnapshot, kind, list[SectorFlow],
            lambda count: self.provider.get_sectors(kind, count),
            timedelta(minutes=2), refresh, coverage=limit,
        )
        return CacheResult(result.data[:limit], result.status)

    def sector_detail(
        self, code: str, kind: SectorKind, name: str, limit: int, refresh: bool, order: SectorOrder = "desc",
    ) -> CacheResult[SectorDetail]:
        result = self._get(
            models.SectorDetailSnapshot, f"{kind}:{code}:{order}", SectorDetail,
            lambda count: self.provider.get_sector_detail(code, kind, name, count, order=order),
            timedelta(minutes=2), refresh, coverage=limit,
        )
        detail = result.data.model_copy(update={
            "name": name.strip() or result.data.name, "constituents": result.data.constituents[:limit],
        })
        return CacheResult(detail, result.status)

    def quote(self, symbol: str, refresh: bool) -> CacheResult[StockQuote]:
        return self._get(
            models.CachedStockQuote, symbol, StockQuote,
            lambda _: self.provider.get_quote(symbol), timedelta(seconds=self.quote_ttl), refresh,
        )

    def financials(self, symbol: str, refresh: bool) -> CacheResult[list[FinancialSummary]]:
        return self._get(
            models.StockFinancial, symbol, list[FinancialSummary],
            lambda _: self.provider.get_financials(symbol), timedelta(days=1), refresh,
        )

    def overview(self, refresh: bool) -> CacheResult[MarketOverview]:
        return self._get(
            models.MarketSnapshot, "", MarketOverview, lambda _: self.provider.get_overview(),
            timedelta(minutes=2), refresh, keep_daily_snapshots=True,
        )

    def global_market(self, refresh: bool) -> CacheResult[GlobalMarket]:
        return self._get(
            models.GlobalMarketSnapshot, "", GlobalMarket, lambda _: self.provider.get_global(),
            timedelta(minutes=5), refresh, keep_daily_snapshots=True,
        )

    def news(self, symbol: str | None, limit: int, refresh: bool) -> CacheResult[list[NewsItem]]:
        result = self._get(
            models.NewsEvent, symbol or "", list[NewsItem],
            lambda count: self.provider.get_news(symbol, count),
            timedelta(minutes=5), refresh, coverage=limit,
        )
        return CacheResult(result.data[:limit], result.status)
