from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.db.base import get_db
from app.guardrails.models import Track
from app.guardrails.router import Db, GuardrailRoute
from app.guardrails.schemas import Symbol
from app.guardrails.service import GuardrailValidationError
from app.ledger.parser import parse_statement
from app.ledger.schemas import (
    ExecutionInput, ExecutionRead, ExecutionUpdate, ImportBatch, ImportResult, LedgerSummary, RemedyPlanInput,
    ReviewContext,
)
from app.ledger.service import DEFAULT_DELETE_REASON, LedgerService

router = APIRouter(prefix="/api/ledger", tags=["ledger"], route_class=GuardrailRoute)
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def get_service(db: Db) -> LedgerService:
    return LedgerService(db)


Service = Annotated[LedgerService, Depends(get_service)]


@router.get("/executions", response_model=list[ExecutionRead])
def list_executions(
    service: Service, symbol: Symbol | None = None, track: Track | None = None,
    limit: Annotated[int, Query(ge=1)] = 100,
):
    return service.list_executions(symbol, track, limit)


@router.post("/executions")
def record_execution(data: ExecutionInput, service: Service):
    return service.record_execution(data)


@router.patch("/executions/{execution_id}")
def update_execution(execution_id: int, data: ExecutionUpdate, service: Service):
    return service.update_execution(execution_id, data)


@router.delete("/executions/{execution_id}", status_code=204)
def delete_execution(execution_id: int, service: Service, reason: str = DEFAULT_DELETE_REASON) -> Response:
    service.delete_execution(execution_id, reason)
    return Response(status_code=204)


def _parse_upload(file: UploadFile) -> ImportBatch:
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Broker statement upload exceeds 5 MB")
    try:
        return parse_statement(file.filename or "", content)
    except ValueError as error:
        raise GuardrailValidationError(str(error)) from error


@router.post("/import/preview")
def preview_import(file: UploadFile, service: Service) -> ImportBatch:
    return service.preview_import(_parse_upload(file))


@router.post("/import/commit")
async def commit_import(
    request: Request, service: Service, file: Annotated[UploadFile | None, File()] = None,
) -> ImportResult:
    if file is not None:
        batch = await run_in_threadpool(_parse_upload, file)
    elif request.headers.get("content-type", "").split(";", 1)[0].lower() == "application/json":
        try:
            batch = ImportBatch.model_validate_json(await request.body())
        except ValidationError as error:
            raise RequestValidationError(error.errors(include_context=False)) from error
    else:
        raise GuardrailValidationError("Upload a broker statement or submit parsed rows as JSON")
    return await run_in_threadpool(service.commit_import, batch)


@router.post("/remedy-plan")
def create_remedy_plan(data: RemedyPlanInput, service: Service):
    return service.create_remedy_plan(data)


@router.get("/summary")
def get_summary(service: Service) -> LedgerSummary:
    return service.get_summary()


@router.get("/review-context")
def get_review_context(
    service: Service, days: Annotated[int, Query(ge=1, le=36500)] = 30,
    track: Track | None = None, symbol: Symbol | None = None,
) -> ReviewContext:
    return service.get_review_context(days, track, symbol)
