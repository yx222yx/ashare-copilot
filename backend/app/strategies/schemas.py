from typing import Annotated

from pydantic import AliasChoices, ConfigDict, Field, model_validator

from app.backtest.schemas import StrategyRuleSpec
from app.guardrails.models import PlanSource, Track
from app.guardrails.schemas import InputModel, NonBlank, PatchModel, Ratio, UtcDatetime
from app.strategies.models import DEFAULT_CORE_EXIT_RULE_TEXT

PlannedRatio = Annotated[float, Field(gt=0, le=1)]


def validate_left_trial(is_left_trial: bool, planned: float, first: float) -> None:
    if is_left_trial and first > planned / 3 + 1e-6:
        raise ValueError("For a Left-Side Trial, the first tranche cannot exceed one third of the planned position")


class StrategyTemplateCreate(InputModel):
    name: NonBlank
    track: Track = "A"
    description: str = ""
    rule_spec: StrategyRuleSpec
    default_planned_position_ratio: PlannedRatio = 0.2
    default_first_tranche_ratio: Ratio = 0.1
    is_left_trial: bool = False
    default_core_exit_rule_text: NonBlank = DEFAULT_CORE_EXIT_RULE_TEXT
    source: PlanSource = "manual"
    changelog: str = ""

    @model_validator(mode="after")
    def check_left_trial(self):
        validate_left_trial(self.is_left_trial, self.default_planned_position_ratio, self.default_first_tranche_ratio)
        return self


class StrategyTemplateUpdate(PatchModel):
    name: NonBlank | None = None
    track: Track | None = None
    description: str | None = None
    rule_spec: StrategyRuleSpec | None = None
    default_planned_position_ratio: PlannedRatio | None = None
    default_first_tranche_ratio: Ratio | None = None
    is_left_trial: bool | None = None
    default_core_exit_rule_text: NonBlank | None = None
    source: PlanSource | None = None
    changelog: str | None = None
    is_archived: bool | None = None

    @model_validator(mode="after")
    def check_left_trial(self):
        if self.default_planned_position_ratio is not None and self.default_first_tranche_ratio is not None:
            validate_left_trial(
                self.is_left_trial is True, self.default_planned_position_ratio, self.default_first_tranche_ratio,
            )
        return self


class StrategyTemplateRead(StrategyTemplateCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_spec: StrategyRuleSpec = Field(validation_alias=AliasChoices("rule_spec", "rule_spec_json"))
    version: int
    is_archived: bool
    created_at: UtcDatetime
    updated_at: UtcDatetime


class CloneRequest(InputModel):
    name: NonBlank | None = None
