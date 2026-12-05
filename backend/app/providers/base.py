from abc import ABC, abstractmethod
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

SectorKind = Literal["industry", "concept"]
SectorOrder = Literal["desc", "asc"]
PriceAdjustment = Literal["raw", "qfq"]


class MarketData(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)


class DailyBar(MarketData):
    symbol: str
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: int  # Shares for stocks, provider-reported units for indices.
    amount: float | None = None  # CNY.
    source: str


class StockQuote(MarketData):
    symbol: str
    name: str
    price: float
    previous_close: float | None = None
    change_pct: float | None = None
    volume: int | None = None  # Shares.
    open: float | None = None
    high: float | None = None
    low: float | None = None
    amount: float | None = None  # CNY.
    turnover_rate: float | None = None  # Percent.
    volume_ratio: float | None = None
    amplitude: float | None = None  # Percent.
    pe: float | None = None
    pb: float | None = None
    float_market_cap: float | None = None  # CNY.
    total_market_cap: float | None = None  # CNY.
    limit_up: float | None = None
    limit_down: float | None = None
    as_of: datetime
    source: str


class FinancialSummary(MarketData):
    symbol: str
    report_date: date
    revenue: float | None = None  # CNY.
    net_profit: float | None = None  # CNY, attributable to the parent.
    eps: float | None = None
    roe_pct: float | None = None
    source: str


class MarketInstrument(MarketData):
    symbol: str
    name: str
    category: Literal["index", "fx", "commodity"]
    price: float
    change_pct: float | None = None
    turnover: float | None = None  # CNY.
    as_of: datetime | None = None
    source: str


class MarketBreadth(MarketData):
    advancing: int
    declining: int
    unchanged: int
    turnover: float | None = None  # Shanghai and Shenzhen A-share turnover in CNY.
    limit_up: int | None = None
    limit_down: int | None = None


class SectorFlow(MarketData):
    name: str
    kind: SectorKind
    net_inflow: float  # CNY.
    measure: Literal["main_fund", "total"] = "main_fund"
    change_pct: float | None = None
    code: str | None = None
    leader_symbol: str | None = None
    leader_name: str | None = None
    leader_change_pct: float | None = None
    turnover: float | None = None  # CNY.


class SectorConstituent(MarketData):
    symbol: str
    name: str
    price: float
    change_pct: float | None = None
    volume: int | None = None
    amount: float | None = None
    turnover_rate: float | None = None
    source: str


class SectorDetail(MarketData):
    code: str
    name: str
    kind: SectorKind
    as_of: datetime
    constituents: list[SectorConstituent]
    source: str


class MarketOverview(MarketData):
    as_of: datetime
    indices: list[MarketInstrument]
    breadth: MarketBreadth
    sector_flows: list[SectorFlow]
    source: str


class GlobalMarket(MarketData):
    as_of: datetime
    instruments: list[MarketInstrument]


class NewsItem(MarketData):
    title: str
    summary: str = ""
    published_at: datetime
    url: str | None = None
    symbol: str | None = None
    source: str
    publisher: str | None = None


class UpstreamError(RuntimeError):
    """Market data could not be fetched or normalized."""


class MarketDataProvider(ABC):
    @abstractmethod
    def get_bars(self, symbol: str, days: int, adj: PriceAdjustment = "raw") -> list[DailyBar]:
        """Return up to days daily bars in chronological order using the requested price basis."""

    def get_index_bars(self, index_code: str, days: int) -> list[DailyBar]:
        raise UpstreamError("Not implemented")

    def get_sectors(self, kind: SectorKind, limit: int = 30) -> list[SectorFlow]:
        raise UpstreamError("Not implemented")

    def get_sector_detail(
        self, code: str, kind: SectorKind, name: str = "", limit: int = 30, order: SectorOrder = "desc",
    ) -> SectorDetail:
        raise UpstreamError("Not implemented")

    @abstractmethod
    def get_quote(self, symbol: str) -> StockQuote:
        pass

    @abstractmethod
    def get_financials(self, symbol: str) -> list[FinancialSummary]:
        pass

    @abstractmethod
    def get_overview(self) -> MarketOverview:
        pass

    @abstractmethod
    def get_global(self) -> GlobalMarket:
        pass

    @abstractmethod
    def get_news(self, symbol: str | None, limit: int) -> list[NewsItem]:
        pass
