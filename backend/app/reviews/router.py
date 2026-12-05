from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends

from app.ai.deepseek_client import DeepSeekClient
from app.ai.router import get_deepseek_client
from app.api.dependencies import Cache
from app.catalysts.schemas import PageLimit
from app.guardrails.models import PlanSource
from app.guardrails.router import Db
from app.reviews import service
from app.reviews.models import ReviewPeriod
from app.reviews.schemas import ReviewCreate, ReviewGenerateRequest, ReviewGenerateResponse, ReviewRead, ReviewUpdate

router = APIRouter(prefix="/api/reviews", tags=["reviews"])


@router.get("")
def list_reviews(
    db: Db, start_date: date | None = None, end_date: date | None = None, source: PlanSource | None = None,
    period_type: ReviewPeriod | None = None, limit: PageLimit = 50,
) -> list[ReviewRead]:
    return service.list_reviews(db, start_date, end_date, source, period_type, limit)


@router.post("", status_code=201)
def create_review(data: ReviewCreate, db: Db) -> ReviewRead:
    return service.create_review(db, data)


@router.post("/generate")
def generate_review(
    data: ReviewGenerateRequest, db: Db, cache: Cache, client: Annotated[DeepSeekClient, Depends(get_deepseek_client)],
) -> ReviewGenerateResponse:
    return service.generate_review(db, cache, client, data)


@router.get("/{review_id}")
def get_review(review_id: int, db: Db) -> ReviewRead:
    return service.get_review(db, review_id)


@router.patch("/{review_id}")
def update_review(review_id: int, data: ReviewUpdate, db: Db) -> ReviewRead:
    return service.update_review(db, review_id, data)


@router.delete("/{review_id}", status_code=204)
def delete_review(review_id: int, db: Db) -> None:
    service.delete_review(db, review_id)
