from datetime import UTC, date, datetime

from sqlalchemy import JSON, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(index=True)
    plan_id: Mapped[int | None] = mapped_column(index=True)
    strategy_name: Mapped[str]
    start_date: Mapped[date]
    end_date: Mapped[date]
    initial_capital: Mapped[float]
    rule_spec_json: Mapped[dict] = mapped_column(JSON)
    metrics_json: Mapped[dict] = mapped_column(JSON)
    equity_curve_json: Mapped[list[dict]] = mapped_column(JSON)
    trades_json: Mapped[list[dict]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    is_pinned: Mapped[bool] = mapped_column(default=False)
    note: Mapped[str] = mapped_column(default="")
