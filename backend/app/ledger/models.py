from datetime import datetime
from typing import Literal

from sqlalchemy import DateTime, ForeignKey, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.guardrails.models import Track, enum_column, utc_now

Side = Literal["BUY", "SELL"]
ExecutionSource = Literal["MANUAL", "BROKER_IMPORT"]
ExitReason = Literal["RELIEF", "STOP_LOSS", "CORE_EXIT", "OVERRIDE"]


class TradeExecution(Base):
    __tablename__ = "trade_executions"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(index=True)
    name: Mapped[str]
    track: Mapped[Track | None] = mapped_column(enum_column(Track))
    side: Mapped[Side] = mapped_column(enum_column(Side))
    price: Mapped[float]
    quantity: Mapped[int]
    fee: Mapped[float] = mapped_column(default=0.0)
    tax: Mapped[float] = mapped_column(default=0.0)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("trade_plans.id"))
    source: Mapped[ExecutionSource] = mapped_column(enum_column(ExecutionSource))
    import_hash: Mapped[str | None] = mapped_column(unique=True)
    exit_reason: Mapped[ExitReason | None] = mapped_column(String(9))
    right_side_unlocked: Mapped[bool] = mapped_column(default=False, server_default=false())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
