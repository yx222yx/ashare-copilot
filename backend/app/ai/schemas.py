from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from app.ai.deepseek_client import CompletionStatus
from app.backtest.schemas import StrategyRuleSpec
from app.catalysts.schemas import BriefCreate, BriefRead
from app.guardrails.models import PlanSource
from app.guardrails.schemas import InputModel, NonBlank, Symbol, UtcDatetime

RecordId = Annotated[int, Field(gt=0)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class AssistRequest(InputModel):
    question: Question | None = None
    save: bool = True
    reasoner: bool = False


class StockCheckRequest(AssistRequest):
    symbol: Symbol


class HoldingCheckRequest(StockCheckRequest):
    plan_id: RecordId | None = None


class DraftTweakRequest(StockCheckRequest):
    draft_id: RecordId | None = None
    conversation_id: RecordId | None = None


class AnalysisContent(InputModel):
    summary: NonBlank
    key_points_json: list[str] = Field(default_factory=list)
    risks_json: list[str] = Field(default_factory=list)
    raw_markdown: str = ""


class DraftSuggestion(AnalysisContent):
    rule_spec: StrategyRuleSpec | None = None


class AnalysisCreate(AnalysisContent):
    symbol: Symbol | None = None
    plan_id: RecordId | None = None
    source: PlanSource = "manual"
    topic: NonBlank
    fact_hash: str = ""


class AnalysisRead(AnalysisCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: UtcDatetime


class QuickAssistResponse(BaseModel):
    configured: bool
    status: CompletionStatus
    message: str | None = None
    model: str | None = None
    facts: dict[str, JsonValue] | None = None
    fact_hash: str | None = None
    result: AnalysisContent | DraftSuggestion | BriefCreate | None = None
    analysis: AnalysisRead | None = None
    brief: BriefRead | None = None
    conversation_id: int | None = None
