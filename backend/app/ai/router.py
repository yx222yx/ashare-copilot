from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.ai.deepseek_client import DeepSeekClient
from app.ai.schemas import (
    AnalysisCreate, AnalysisRead, AssistRequest, DraftTweakRequest, HoldingCheckRequest,
    QuickAssistResponse, StockCheckRequest,
)
from app.ai.service import QuickAssistService, create_analysis, list_analyses
from app.api.market import SYMBOL_PATTERN, Cache
from app.catalysts.schemas import PageLimit
from app.guardrails.router import Db

router = APIRouter(prefix="/api/ai", tags=["ai"])


def get_deepseek_client() -> DeepSeekClient:
    return DeepSeekClient()


def get_service(db: Db, cache: Cache, client: Annotated[DeepSeekClient, Depends(get_deepseek_client)]) -> QuickAssistService:
    return QuickAssistService(db, cache, client)


Service = Annotated[QuickAssistService, Depends(get_service)]
AnalysisSymbol = Annotated[str, Query(pattern=rf"^(?:{SYMBOL_PATTERN})?$")]


@router.post("/stock-check")
def stock_check(data: StockCheckRequest, service: Service) -> QuickAssistResponse:
    return service.stock_check(data)


@router.post("/holding-check")
def holding_check(data: HoldingCheckRequest, service: Service) -> QuickAssistResponse:
    return service.holding_check(data)


@router.post("/catalyst-brief")
def catalyst_brief(service: Service, data: AssistRequest | None = None) -> QuickAssistResponse:
    return service.catalyst_brief(data or AssistRequest())


@router.post("/draft-tweak")
def draft_tweak(data: DraftTweakRequest, service: Service) -> QuickAssistResponse:
    return service.draft_tweak(data)


@router.get("/analyses")
def analyses(db: Db, symbol: AnalysisSymbol = "", limit: PageLimit = 20) -> list[AnalysisRead]:
    return list_analyses(db, symbol or None, limit)


@router.post("/analyses", status_code=201)
def archive(data: AnalysisCreate, db: Db) -> AnalysisRead:
    return create_analysis(db, data)
