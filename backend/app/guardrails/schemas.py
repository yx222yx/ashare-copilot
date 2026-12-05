from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator

from app.api.dependencies import SYMBOL_PATTERN
from app.guardrails.models import DeviationType, GuidanceState, PlanSource, PlanStatus, Severity, Stage, Track

Symbol = Annotated[str, StringConstraints(pattern=rf"^{SYMBOL_PATTERN}$")]
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Ratio = Annotated[float, Field(ge=0, le=1)]
PositivePrice = Annotated[float, Field(gt=0)]


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(as_utc)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class PatchModel(InputModel):
    @model_validator(mode="after")
    def reject_explicit_nulls(self):
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class SettingsUpdate(PatchModel):
    total_capital: PositivePrice | None = None
    track_a_max_ratio: Ratio | None = None
    track_b_max_ratio: Ratio | None = None
    poll_interval_seconds: int | None = Field(default=None, gt=0)


class SettingsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    total_capital: float
    track_a_max_ratio: float
    track_b_max_ratio: float
    poll_interval_seconds: int
    updated_at: UtcDatetime


class WatchlistFields(InputModel):
    name: NonBlank
    track: Track
    stage: Stage = "OBSERVATION"
    reason: str = ""
    tags_json: list[str] = Field(default_factory=list)
    is_left_trial: bool = False


class WatchlistInput(WatchlistFields):
    symbol: Symbol


class WatchlistUpdate(PatchModel):
    name: NonBlank | None = None
    track: Track | None = None
    stage: Stage | None = None
    reason: str | None = None
    tags_json: list[str] | None = None
    is_left_trial: bool | None = None


class WatchlistRead(WatchlistInput):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class TrackSwitch(InputModel):
    to_track: Track
    reason: NonBlank


class PlanFields(InputModel):
    symbol: Symbol
    name: NonBlank
    track: Track
    is_left_trial: bool = False
    is_remedy: bool = False
    planned_position_ratio: Ratio
    first_tranche_ratio: Ratio = 0
    entry_low: PositivePrice | None = None
    entry_high: PositivePrice | None = None
    stop_loss_price: PositivePrice | None = None
    logic_stop_text: str = ""
    relief_exit_price: PositivePrice | None = None
    relief_exit_ratio: float | None = None
    core_exit_rule_text: str = ""
    trailing_drawdown_pct: float | None = Field(default=None, gt=0, le=100)
    rule_spec_json: JsonValue = None
    thesis: str = ""
    source: PlanSource = "manual"

    @model_validator(mode="after")
    def validate_entry_zone(self):
        if self.entry_low is not None and self.entry_high is not None and self.entry_low > self.entry_high:
            raise ValueError("entry_low must be at or below entry_high")
        return self


class DraftInput(PlanFields):
    id: int | None = Field(default=None, gt=0)


class PlanReviseInput(InputModel):
    draft_id: int = Field(gt=0)
    reason: str = ""


class PlanRead(PlanFields):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: PlanStatus
    peak_price_seen: float | None
    locked_at: UtcDatetime | None
    created_at: UtcDatetime
    updated_at: UtcDatetime


class DeviationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    plan_id: int | None
    deviation_type: DeviationType
    from_track: Track | None
    to_track: Track | None
    reason: str
    details_json: dict
    occurred_at: UtcDatetime


class AlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    plan_id: int | None
    signal_type: str
    severity: Severity
    message: str
    trigger_price: float | None
    guidance_state: GuidanceState
    is_read: bool
    created_at: UtcDatetime


class Guidance(BaseModel):
    symbol: str
    plan_id: int | None
    guidance_state: GuidanceState
    message: str
    price: float
    as_of: UtcDatetime
    ma5: float | None
    ma10: float | None
    ma20: float | None
    vol_ratio_5: float | None
    peak_price_seen: float | None
