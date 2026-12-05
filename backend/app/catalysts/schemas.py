from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.catalysts.models import CatalystEventType
from app.guardrails.models import PlanSource
from app.guardrails.schemas import InputModel, NonBlank, Symbol, UtcDatetime
from app.providers.base import GlobalMarket, NewsItem

PageLimit = Annotated[int, Field(ge=1, le=100)]


class EventCreate(InputModel):
    title: NonBlank
    summary: str
    event_type: CatalystEventType
    source: NonBlank = "manual"
    url: HttpUrl | None = None
    sectors_json: list[NonBlank] = Field(default_factory=list)
    symbols_json: list[Symbol] = Field(default_factory=list)
    published_at: UtcDatetime


class EventRead(EventCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: UtcDatetime


class BriefCreate(InputModel):
    source: PlanSource = "manual"
    title: NonBlank
    global_drivers: str
    affected_sectors_json: list[NonBlank] = Field(default_factory=list)
    affected_symbols_json: list[Symbol] = Field(default_factory=list)
    summary: NonBlank
    risks: str


class BriefRead(BriefCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: UtcDatetime


class CatalystOverview(BaseModel):
    global_market: GlobalMarket | None
    global_market_status: str
    provider_news: list[NewsItem]
    provider_news_status: str
    manual_events: list[EventRead]
    recent_briefs: list[BriefRead]


class CatalystHighlight(BaseModel):
    kind: Literal["event", "brief"]
    id: int
    title: str
    source: str
    occurred_at: UtcDatetime
