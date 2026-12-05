from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from app.db.base import get_db

from .schemas import (
    BacktestBatchDeleteRequest, BacktestBatchDeleteResponse, BacktestPruneRequest, BacktestPruneResponse,
    BacktestRequest, BacktestResultResponse, BacktestUpdateRequest, StockSymbol,
)
from .service import (
    BacktestRunNotFound, BacktestSymbolMismatch, InvalidBacktestPlan, NoBarsInWindow,
    batch_delete_backtests, delete_backtest, get_backtest, list_backtests, prune_backtests, run_backtest, update_backtest,
)


router = APIRouter(prefix="/api/backtests", tags=["backtests"])
Database = Annotated[Session, Depends(get_db)]


@router.post("/run")
def run(payload: BacktestRequest, request: Request, db: Database) -> BacktestResultResponse:
    try:
        return run_backtest(db, request.app.state.market_provider, payload)
    except (InvalidBacktestPlan, NoBarsInWindow) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/")
def list_runs(
    db: Database, symbol: StockSymbol | None = None, plan_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[BacktestResultResponse]:
    return list_backtests(db, symbol=symbol, plan_id=plan_id, limit=limit)


@router.get("/{run_id}")
def get_run(run_id: int, db: Database) -> BacktestResultResponse:
    result = get_backtest(db, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Backtest run not found")
    return result


@router.patch("/{run_id}")
def update_run(run_id: int, payload: BacktestUpdateRequest, db: Database) -> BacktestResultResponse:
    try:
        return update_backtest(db, run_id, payload)
    except BacktestRunNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post("/prune")
def prune_runs(payload: BacktestPruneRequest, db: Database) -> BacktestPruneResponse:
    return prune_backtests(db, payload)


@router.delete("/{run_id}", status_code=204)
def delete_run(run_id: int, db: Database) -> Response:
    try:
        delete_backtest(db, run_id)
    except BacktestRunNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return Response(status_code=204)


@router.post("/batch-delete")
def batch_delete(payload: BacktestBatchDeleteRequest, db: Database) -> BacktestBatchDeleteResponse:
    try:
        deleted_count = batch_delete_backtests(db, payload)
    except BacktestRunNotFound as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except BacktestSymbolMismatch as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return BacktestBatchDeleteResponse(deleted_count=deleted_count)
