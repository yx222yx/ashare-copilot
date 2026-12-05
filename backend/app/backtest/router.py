from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.db.base import get_db

from .schemas import BacktestRequest, BacktestResultResponse, StockSymbol
from .service import NoBarsInWindow, get_backtest, list_backtests, run_backtest


router = APIRouter(prefix="/api/backtests", tags=["backtests"])
Database = Annotated[Session, Depends(get_db)]


@router.post("/run")
def run(payload: BacktestRequest, request: Request, db: Database) -> BacktestResultResponse:
    try:
        return run_backtest(db, request.app.state.market_provider, payload)
    except NoBarsInWindow as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/")
def list_runs(
    db: Database, symbol: StockSymbol | None = None, plan_id: int | None = None,
    limit: Annotated[int, Query(ge=1)] = 20,
) -> list[BacktestResultResponse]:
    return list_backtests(db, symbol=symbol, plan_id=plan_id, limit=limit)


@router.get("/{run_id}")
def get_run(run_id: int, db: Database) -> BacktestResultResponse:
    result = get_backtest(db, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Backtest run not found")
    return result
