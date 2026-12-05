from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.guardrails.models import MARKET_TIMEZONE, DeviationType, Track, utc_now
from app.guardrails.schemas import DeviationRead, InputModel, NonBlank, PlanRead, PositivePrice, Symbol, UtcDatetime
from app.ledger.models import ExecutionSource, ExitReason, Side


def execution_time(value: datetime) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=MARKET_TIMEZONE)
    return value.astimezone(UTC)


class ExecutionFields(InputModel):
    symbol: Symbol
    name: str = ""
    track: Track | None = None
    side: Side
    price: PositivePrice
    quantity: int = Field(gt=0)
    fee: float = Field(default=0, ge=0)
    tax: float = Field(default=0, ge=0)
    executed_at: Annotated[datetime, AfterValidator(execution_time)] = Field(default_factory=utc_now)
    plan_id: int | None = Field(default=None, gt=0)
    notes: str = ""


class ExecutionInput(ExecutionFields):
    right_side_unlocked: bool = False
    early_breakeven_exit: bool = False
    exit_reason: ExitReason | None = None
    legacy_holding: bool = False
    init_stop_loss_price: PositivePrice | None = None
    init_logic_stop_text: str = ""
    init_core_exit_rule_text: str = ""
    init_thesis: str = ""


class ExecutionUpdate(InputModel):
    name: NonBlank | None = None
    track: Track | None = None
    price: PositivePrice | None = None
    quantity: int | None = Field(default=None, gt=0)
    fee: float | None = Field(default=None, ge=0)
    tax: float | None = Field(default=None, ge=0)
    notes: str | None = None
    plan_id: int | None = Field(default=None, gt=0)
    convert_to_planned: bool = False
    init_stop_loss_price: PositivePrice | None = None
    init_logic_stop_text: str = ""
    correction_reason: str = ""


class ExecutionRead(ExecutionFields):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: ExecutionSource
    import_hash: str | None
    executed_at: UtcDatetime
    created_at: UtcDatetime


class Holding(BaseModel):
    symbol: str
    name: str
    track: Track
    shares: int
    avg_cost: float
    cost_value: float
    exposure_ratio: float
    plan_id: int | None
    needs_remedy_plan: bool


class TrackSummary(BaseModel):
    holdings: list[Holding]
    cost_value: float
    exposure_ratio: float
    realized_pnl: float
    unmatched_sell_shares: int
    deviation_counts: dict[DeviationType, int]


class LedgerSummary(BaseModel):
    total_capital: float
    tracks: dict[Track, TrackSummary]


class BrokerRow(ExecutionInput):
    executed_at: Annotated[datetime, AfterValidator(execution_time)]
    row_number: int | None = Field(default=None, ge=1)
    sheet: str | None = None
    occurrence: int | None = Field(default=None, ge=1)
    import_hash: str | None = None
    duplicate: bool = False


class SkippedRow(InputModel):
    row_number: int = Field(ge=1)
    sheet: str | None = None
    reason: str


class ImportBatch(InputModel):
    rows: list[BrokerRow]
    skipped_rows: list[SkippedRow] = Field(default_factory=list)
    skipped_count: int = Field(default=0, ge=0)


class ImportResult(BaseModel):
    imported_count: int
    duplicate_count: int
    skipped_count: int
    skipped_rows: list[SkippedRow]
    summary: LedgerSummary
    needs_remedy_plan: list[Symbol]


class TrackReview(TrackSummary):
    executions: list[ExecutionRead]
    plans: list[PlanRead]
    deviations: list[DeviationRead]


class ReviewContext(BaseModel):
    days: int
    total_capital: float
    tracks: dict[Track, TrackReview]


class RemedyPlanInput(InputModel):
    symbol: Symbol
    track: Track | None = None
    stop_loss_price: PositivePrice | None = None
    logic_stop_text: str = ""
    core_exit_rule_text: NonBlank

    @model_validator(mode="after")
    def require_stop(self):
        if self.stop_loss_price is None and not self.logic_stop_text.strip():
            raise ValueError("A stop-loss price or logic stop text is required")
        return self
