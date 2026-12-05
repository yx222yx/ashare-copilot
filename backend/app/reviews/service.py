import json
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.deepseek_client import DeepSeekClient
from app.ai.service import SYSTEM_PROMPT
from app.context import ContextBuilder
from app.guardrails.models import MARKET_TIMEZONE, PlanSource
from app.providers.cache_service import MarketCache
from app.reviews.models import ReviewPeriod, TradeReview
from app.reviews.schemas import ReviewContent, ReviewCreate, ReviewGenerateRequest, ReviewGenerateResponse, ReviewRead, ReviewUpdate

REVIEW_FORMAT = (
    'Use this JSON shape: {"title":"...", "summary":"...", "key_findings_json":["..."], '
    '"deviation_notes_json":["..."], "action_items_json":["..."], "symbols_json":["000001"], '
    '"raw_markdown":"..."}. Cite only recorded Trade Ledger executions and Plan Deviations as facts. '
    'Use symbol codes from the supplied facts and include the full review in raw_markdown.'
)


def list_reviews(
    db: Session, start_date: date | None = None, end_date: date | None = None,
    source: PlanSource | None = None, period_type: ReviewPeriod | None = None, limit: int = 50,
) -> list[ReviewRead]:
    query = select(TradeReview).order_by(TradeReview.review_date.desc(), TradeReview.id.desc()).limit(limit)
    if start_date is not None:
        query = query.where(TradeReview.review_date >= start_date)
    if end_date is not None:
        query = query.where(TradeReview.review_date <= end_date)
    if source is not None:
        query = query.where(TradeReview.source == source)
    if period_type is not None:
        query = query.where(TradeReview.period_type == period_type)
    return [ReviewRead.model_validate(row) for row in db.scalars(query)]


def _get_review(db: Session, review_id: int) -> TradeReview:
    review = db.get(TradeReview, review_id)
    if review is None:
        raise HTTPException(404, "Trade Review not found")
    return review


def get_review(db: Session, review_id: int) -> ReviewRead:
    return ReviewRead.model_validate(_get_review(db, review_id))


def create_review(db: Session, data: ReviewCreate) -> ReviewRead:
    review = TradeReview(**data.model_dump())
    db.add(review)
    db.flush()
    result = ReviewRead.model_validate(review)
    db.commit()
    return result


def update_review(db: Session, review_id: int, data: ReviewUpdate) -> ReviewRead:
    review = _get_review(db, review_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(review, field, value)
    db.flush()
    result = ReviewRead.model_validate(review)
    db.commit()
    return result


def delete_review(db: Session, review_id: int) -> None:
    db.delete(_get_review(db, review_id))
    db.commit()


def generate_review(
    db: Session, market_cache: MarketCache, client: DeepSeekClient, data: ReviewGenerateRequest,
) -> ReviewGenerateResponse:
    today = datetime.now(MARKET_TIMEZONE).date()
    review_date = data.review_date or today
    if review_date > today:
        raise HTTPException(422, "Review date cannot be after Shanghai today")
    if not client.configured:
        completion = client.complete([])
        return ReviewGenerateResponse(
            configured=completion.configured, status=completion.status, message=completion.message or "",
        )

    end = datetime.combine(review_date + timedelta(days=1), time.min, MARKET_TIMEZONE)
    facts = ContextBuilder(db, market_cache).build_review_context(days=data.days, track=data.track, end=end)
    if review_date < today:
        # The ledger can replay historical positions, but Trade Plan snapshots are mutable.
        for track_facts in facts["tracks"].values():
            track_facts["plans"] = [
                plan for plan in track_facts["plans"] if datetime.fromisoformat(plan["updated_at"]) < end
            ]
            for holding in track_facts["holdings"]:
                del holding["plan_id"], holding["needs_remedy_plan"]
    messages = [
        {"role": "system", "content": f"{SYSTEM_PROMPT} {REVIEW_FORMAT}"},
        {"role": "user", "content": json.dumps({
            "task": "Review Trade Ledger executions and Plan Deviations over the supplied window.",
            "period_type": data.period_type,
            "review_date": review_date.isoformat(),
            "question": data.question,
            "facts": facts,
        }, ensure_ascii=False)},
    ]
    db.rollback()
    completion = client.complete(messages, reasoner=data.reasoner, json_output=True)
    response = ReviewGenerateResponse(
        configured=completion.configured, status=completion.status,
        message=completion.message or "", model=completion.model,
    )
    if completion.status != "ok":
        return response
    try:
        review = ReviewContent.model_validate_json(completion.content or "")
    except ValidationError:
        response.status = "error"
        response.message = "DeepSeek returned an invalid Trade Review result."
        return response

    response.message = "Trade Review generated."
    response.raw_markdown = review.raw_markdown
    if data.save:
        response.review = create_review(db, ReviewCreate(
            **review.model_dump(), review_date=review_date, period_type=data.period_type,
            window_days=data.days, track=data.track, source="deepseek",
        ))
    return response
