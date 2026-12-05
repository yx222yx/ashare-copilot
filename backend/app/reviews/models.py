from datetime import date
from typing import Literal

from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.guardrails.models import PlanSource, Timestamped, Track, enum_column

ReviewPeriod = Literal["DAILY", "WEEKLY", "STAGE"]


class TradeReview(Timestamped, Base):
    __tablename__ = "trade_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    review_date: Mapped[date] = mapped_column(index=True)
    period_type: Mapped[ReviewPeriod] = mapped_column(enum_column(ReviewPeriod), default="DAILY")
    window_days: Mapped[int] = mapped_column(default=1)
    track: Mapped[Track | None] = mapped_column(enum_column(Track))
    title: Mapped[str]
    summary: Mapped[str]
    key_findings_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    deviation_notes_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    action_items_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    symbols_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    raw_markdown: Mapped[str] = mapped_column(default="")
    source: Mapped[PlanSource] = mapped_column(enum_column(PlanSource), default="manual")
