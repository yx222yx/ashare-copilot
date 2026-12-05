from datetime import datetime
from typing import Literal

from sqlalchemy import JSON, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.guardrails.models import PlanSource, Timestamped, enum_column, utc_now

ConversationMode = Literal["stock_check", "holding_check", "catalyst", "draft_tweak"]


class AIAnalysis(Base):
    __tablename__ = "ai_analyses"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str | None] = mapped_column(index=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("trade_plans.id", ondelete="SET NULL"))
    source: Mapped[PlanSource] = mapped_column(enum_column(PlanSource))
    topic: Mapped[str]
    summary: Mapped[str]
    key_points_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    risks_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    raw_markdown: Mapped[str]
    fact_hash: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AIConversation(Timestamped, Base):
    __tablename__ = "ai_conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str | None]
    mode: Mapped[ConversationMode] = mapped_column(enum_column(ConversationMode))
    messages_json: Mapped[list[dict]] = mapped_column(JSON, default=list)
