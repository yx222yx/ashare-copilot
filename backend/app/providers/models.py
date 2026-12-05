from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CachedDataset:
    # Keep a complete provider response together so empty lists and coverage
    # survive a refresh and readers never see a partially written dataset.
    scope: Mapped[str] = mapped_column(primary_key=True)
    fetched_at: Mapped[float] = mapped_column()
    coverage: Mapped[int] = mapped_column(default=0)
    payload: Mapped[dict | list] = mapped_column(JSON)


class StockDailyBar(CachedDataset, Base):
    __tablename__ = "stock_daily_bars"


class StockFinancial(CachedDataset, Base):
    __tablename__ = "stock_financials"


class MarketSnapshot(CachedDataset, Base):
    __tablename__ = "market_snapshots"


class SectorRankSnapshot(CachedDataset, Base):
    __tablename__ = "sector_rank_snapshots"


class SectorDetailSnapshot(CachedDataset, Base):
    __tablename__ = "sector_detail_snapshots"


class GlobalMarketSnapshot(CachedDataset, Base):
    __tablename__ = "global_market_snapshots"


class NewsEvent(CachedDataset, Base):
    __tablename__ = "news_events"


class CachedStockQuote(CachedDataset, Base):
    __tablename__ = "stock_quotes"
