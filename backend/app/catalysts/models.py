from datetime import datetime
from typing import Literal

from sqlalchemy import JSON, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.guardrails.models import PlanSource, enum_column, utc_now

CatalystEventType = Literal["MACRO", "POLICY", "SECTOR", "STOCK"]


class ManualCatalystEvent(Base):
    __tablename__ = "manual_catalyst_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str]
    summary: Mapped[str]
    event_type: Mapped[CatalystEventType] = mapped_column(enum_column(CatalystEventType))
    source: Mapped[str] = mapped_column(default="manual")
    url: Mapped[str | None]
    sectors_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    symbols_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CatalystBrief(Base):
    __tablename__ = "catalyst_briefs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[PlanSource] = mapped_column(enum_column(PlanSource), default="manual")
    title: Mapped[str]
    global_drivers: Mapped[str]
    affected_sectors_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    affected_symbols_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    summary: Mapped[str]
    risks: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
