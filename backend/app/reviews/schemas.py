from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.guardrails.models import PlanSource, Track
from app.guardrails.schemas import InputModel, NonBlank, PatchModel, Symbol, UtcDatetime
from app.reviews.models import ReviewPeriod

ReviewWindow = Annotated[int, Field(ge=1, le=365)]


class ReviewContent(InputModel):
    title: NonBlank
    summary: NonBlank
    key_findings_json: list[str] = Field(default_factory=list)
    deviation_notes_json: list[str] = Field(default_factory=list)
    action_items_json: list[str] = Field(default_factory=list)
    symbols_json: list[Symbol] = Field(default_factory=list)
    raw_markdown: str = ""


class ReviewCreate(ReviewContent):
    review_date: date
    period_type: ReviewPeriod = "DAILY"
    window_days: ReviewWindow = 1
    track: Track | None = None
    source: PlanSource = "manual"


class ReviewUpdate(PatchModel):
    review_date: date | None = None
    period_type: ReviewPeriod | None = None
    window_days: ReviewWindow | None = None
    track: Track | None = None
    title: NonBlank | None = None
    summary: NonBlank | None = None
    key_findings_json: list[str] | None = None
    deviation_notes_json: list[str] | None = None
    action_items_json: list[str] | None = None
    symbols_json: list[Symbol] | None = None
    raw_markdown: str | None = None
    source: PlanSource | None = None

    @model_validator(mode="after")
    def reject_explicit_nulls(self):
        for field in self.model_fields_set - {"track"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ReviewRead(ReviewCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: UtcDatetime
    updated_at: UtcDatetime


class ReviewGenerateRequest(InputModel):
    days: ReviewWindow = 7
    period_type: ReviewPeriod = "DAILY"
    review_date: date | None = None
    track: Track | None = None
    question: str | None = None
    save: bool = True
    reasoner: bool = False


class ReviewGenerateResponse(BaseModel):
    configured: bool
    status: Literal["ok", "unconfigured", "error"]
    message: str
    model: str | None = None
    review: ReviewRead | None = None
    raw_markdown: str = ""
