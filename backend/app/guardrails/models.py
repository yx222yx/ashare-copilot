from datetime import UTC, date, datetime
from typing import Literal, get_args
from zoneinfo import ZoneInfo

from sqlalchemy import DDL, JSON, CheckConstraint, DateTime, Enum, ForeignKey, Index, event
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

Track = Literal["A", "B"]
Stage = Literal["OBSERVATION", "READY", "HOLDING"]
PlanStatus = Literal["DRAFT", "LOCKED", "ACTIVE", "CLOSED", "EXPIRED"]
PlanSource = Literal["manual", "deepseek", "antigravity", "codex"]
DeviationType = Literal[
    "TRACK_SWITCH", "UNPLANNED_BUY", "OVERSIZED_LEFT_TRIAL",
    "EARLY_BREAKEVEN_EXIT", "IGNORED_STOP_LOSS", "OVER_ALLOCATED",
]
Severity = Literal["INFO", "WARN", "CRITICAL"]
GuidanceState = Literal[
    "WAIT_ENTRY", "IN_ENTRY_ZONE", "HOLD_PLAN_INTACT",
    "TRIGGER_RELIEF_REDUCE", "TRIGGER_TRAILING_STOP", "TRIGGER_STOP_LOSS",
]

LIVE_STATUSES = ("LOCKED", "ACTIVE")
MARKET_TIMEZONE = ZoneInfo("Asia/Shanghai")


def utc_now() -> datetime:
    return datetime.now(UTC)


def enum_column(choices) -> Enum:
    return Enum(*get_args(choices), native_enum=False, create_constraint=True, validate_strings=True)


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
    )


class PortfolioSettings(Base):
    __tablename__ = "portfolio_settings"
    __table_args__ = (CheckConstraint("id = 1", name="portfolio_settings_singleton"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    total_capital: Mapped[float] = mapped_column(default=500000.0)
    track_a_max_ratio: Mapped[float] = mapped_column(default=0.75)
    track_b_max_ratio: Mapped[float] = mapped_column(default=0.25)
    poll_interval_seconds: Mapped[int] = mapped_column(default=120)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now,
    )


class WatchlistItem(Timestamped, Base):
    __tablename__ = "watchlist_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    track: Mapped[Track] = mapped_column(enum_column(Track))
    stage: Mapped[Stage] = mapped_column(enum_column(Stage), default="OBSERVATION")
    reason: Mapped[str] = mapped_column(default="")
    tags_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_left_trial: Mapped[bool] = mapped_column(default=False)


class TradePlan(Timestamped, Base):
    __tablename__ = "trade_plans"
    __table_args__ = (
        Index("ix_trade_plans_track_status", "track", "status"),
        CheckConstraint("planned_position_ratio BETWEEN 0 AND 1", name="planned_position_ratio_range"),
        CheckConstraint("first_tranche_ratio BETWEEN 0 AND 1", name="first_tranche_ratio_range"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(index=True)
    name: Mapped[str]
    track: Mapped[Track] = mapped_column(enum_column(Track))
    status: Mapped[PlanStatus] = mapped_column(enum_column(PlanStatus), default="DRAFT")
    is_left_trial: Mapped[bool] = mapped_column(default=False)
    is_remedy: Mapped[bool] = mapped_column(default=False)
    planned_position_ratio: Mapped[float]
    first_tranche_ratio: Mapped[float]
    entry_low: Mapped[float | None]
    entry_high: Mapped[float | None]
    stop_loss_price: Mapped[float | None]
    logic_stop_text: Mapped[str] = mapped_column(default="")
    relief_exit_price: Mapped[float | None]
    relief_exit_ratio: Mapped[float | None]
    core_exit_rule_text: Mapped[str] = mapped_column(default="")
    trailing_drawdown_pct: Mapped[float | None]
    peak_price_seen: Mapped[float | None]
    rule_spec_json: Mapped[object | None] = mapped_column(JSON(none_as_null=True))
    thesis: Mapped[str] = mapped_column(default="")
    source: Mapped[PlanSource] = mapped_column(enum_column(PlanSource), default="manual")
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlanRevision(Base):
    __tablename__ = "plan_revisions"

    replaced_plan_id: Mapped[int] = mapped_column(ForeignKey("trade_plans.id"), primary_key=True)
    replacement_plan_id: Mapped[int] = mapped_column(ForeignKey("trade_plans.id"), unique=True)
    reason: Mapped[str]


class PlanDeviation(Base):
    __tablename__ = "plan_deviations"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(index=True)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("trade_plans.id"))
    deviation_type: Mapped[DeviationType] = mapped_column(enum_column(DeviationType))
    from_track: Mapped[Track | None] = mapped_column(enum_column(Track))
    to_track: Mapped[Track | None] = mapped_column(enum_column(Track))
    reason: Mapped[str]
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class PlanDeviationCorrection(Base):
    __tablename__ = "plan_deviation_corrections"

    id: Mapped[int] = mapped_column(primary_key=True)
    deviation_id: Mapped[int] = mapped_column(ForeignKey("plan_deviations.id"), unique=True, index=True)
    reason: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


# SQLite enforces the audit log even for bulk SQL outside the ORM.
for operation in ("UPDATE", "DELETE"):
    event.listen(
        PlanDeviation.__table__, "after_create",
        DDL(f"""
            CREATE TRIGGER plan_deviations_no_{operation.lower()}
            BEFORE {operation} ON plan_deviations
            BEGIN
                SELECT RAISE(ABORT, 'Plan Deviation records are immutable');
            END
        """).execute_if(dialect="sqlite"),
    )
event.listen(
    PlanDeviation.__table__, "after_create",
    DDL("""
        CREATE TRIGGER plan_deviations_no_replace
        BEFORE INSERT ON plan_deviations
        WHEN EXISTS (SELECT 1 FROM plan_deviations WHERE id = NEW.id)
        BEGIN
            SELECT RAISE(ABORT, 'Plan Deviation records are immutable');
        END
    """).execute_if(dialect="sqlite"),
)


class AlertEvent(Base):
    __tablename__ = "alert_events"
    __table_args__ = (Index("ix_alert_events_cooldown", "symbol", "signal_type", "signal_date", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str]
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("trade_plans.id"))
    signal_type: Mapped[str]
    severity: Mapped[Severity] = mapped_column(enum_column(Severity))
    message: Mapped[str]
    trigger_price: Mapped[float | None]
    guidance_state: Mapped[GuidanceState] = mapped_column(enum_column(GuidanceState))
    is_read: Mapped[bool] = mapped_column(default=False)
    # Trading date in Shanghai, independent of when the scan writes the event.
    signal_date: Mapped[date] = mapped_column(default=lambda: datetime.now(MARKET_TIMEZONE).date())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
