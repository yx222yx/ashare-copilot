from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.guardrails.models import TradePlan
from app.providers.base import MarketDataProvider
from app.providers.cache_service import MarketCache

from .engine import run_single_stock_backtest
from .models import BacktestRun
from .schemas import (
    BacktestBatchDeleteRequest, BacktestPruneRequest, BacktestPruneResponse, BacktestRequest,
    BacktestResultResponse, BacktestUpdateRequest,
)


MAX_SQLITE_ID = (1 << 63) - 1


class NoBarsInWindow(ValueError):
    pass


class InvalidBacktestPlan(ValueError):
    pass


class BacktestRunNotFound(LookupError):
    pass


class BacktestSymbolMismatch(ValueError):
    pass


def run_backtest(
    db: Session, provider: MarketDataProvider, request: BacktestRequest, is_st: bool = False,
) -> BacktestResultResponse:
    if request.plan_id is not None:
        plan = db.get(TradePlan, request.plan_id) if 0 < request.plan_id <= MAX_SQLITE_ID else None
        if plan is None:
            raise InvalidBacktestPlan("Trade plan not found")
        if plan.symbol != request.symbol:
            raise InvalidBacktestPlan("Trade plan symbol does not match the backtest symbol")

    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    # The cache returns the latest N bars. Calendar days bound the number of
    # trading sessions between the requested start and today, even for old windows.
    days = max(1, (today - request.start_date).days + 1)
    cached = MarketCache(db, provider).bars(request.symbol, days=days, refresh=False)
    bars = [bar for bar in cached.data if request.start_date <= bar.trade_date <= request.end_date]
    if not bars:
        raise NoBarsInWindow("No daily bars in the requested date range")

    metrics, equity_curve, trades = run_single_stock_backtest(bars, request, is_st=is_st)
    run = BacktestRun(
        symbol=request.symbol,
        plan_id=request.plan_id,
        strategy_name=request.strategy_name,
        start_date=request.start_date,
        end_date=request.end_date,
        initial_capital=request.initial_capital,
        rule_spec_json=request.rule_spec.model_dump(mode="json", exclude_none=True),
        metrics_json=metrics.model_dump(mode="json"),
        equity_curve_json=[point.model_dump(mode="json") for point in equity_curve],
        trades_json=[trade.model_dump(mode="json") for trade in trades],
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return BacktestResultResponse.model_validate(run)


def list_backtests(
    db: Session, symbol: str | None = None, plan_id: int | None = None, limit: int = 20,
) -> list[BacktestResultResponse]:
    query = select(BacktestRun).order_by(
        BacktestRun.is_pinned.desc(), BacktestRun.created_at.desc(), BacktestRun.id.desc(),
    ).limit(limit)
    if symbol is not None:
        query = query.where(BacktestRun.symbol == symbol)
    if plan_id is not None:
        query = query.where(BacktestRun.plan_id == plan_id)
    return [BacktestResultResponse.model_validate(run) for run in db.scalars(query)]


def get_backtest(db: Session, run_id: int) -> BacktestResultResponse | None:
    run = db.get(BacktestRun, run_id)
    return BacktestResultResponse.model_validate(run) if run is not None else None


def update_backtest(db: Session, run_id: int, request: BacktestUpdateRequest) -> BacktestResultResponse:
    if not 0 < run_id <= MAX_SQLITE_ID:
        raise BacktestRunNotFound("Backtest run not found")

    changes = request.model_dump(exclude_none=True)
    with db.begin():
        if changes:
            statement = update(BacktestRun).where(BacktestRun.id == run_id).values(**changes).returning(BacktestRun)
            run = db.scalar(statement)
        else:
            run = db.get(BacktestRun, run_id)
        if run is None:
            raise BacktestRunNotFound("Backtest run not found")
        return BacktestResultResponse.model_validate(run)


def prune_backtests(db: Session, request: BacktestPruneRequest) -> BacktestPruneResponse:
    same_symbol = BacktestRun.symbol == request.symbol
    candidates = (
        select(BacktestRun.id)
        .where(same_symbol, BacktestRun.is_pinned.is_(False))
        .order_by(BacktestRun.created_at.desc(), BacktestRun.id.desc())
        .offset(request.keep_latest)
    )
    with db.begin():
        # Use one snapshot for the counts and reserve the write lock before choosing runs to delete.
        db.connection().exec_driver_sql("BEGIN" if request.dry_run else "BEGIN IMMEDIATE")
        candidate_ids = list(db.scalars(candidates))
        skipped_pinned_count = db.scalar(
            select(func.count()).select_from(BacktestRun).where(same_symbol, BacktestRun.is_pinned.is_(True)),
        )
        if not request.dry_run and candidate_ids:
            db.execute(delete(BacktestRun).where(BacktestRun.id.in_(candidates)))
    return BacktestPruneResponse(
        candidate_count=len(candidate_ids),
        deleted_count=0 if request.dry_run else len(candidate_ids),
        skipped_pinned_count=skipped_pinned_count,
        candidate_ids=candidate_ids,
    )


def delete_backtest(db: Session, run_id: int) -> None:
    if not 0 < run_id <= MAX_SQLITE_ID:
        raise BacktestRunNotFound("Backtest run not found")
    with db.begin():
        statement = delete(BacktestRun).where(BacktestRun.id == run_id).returning(BacktestRun.id)
        if db.scalar(statement) is None:
            raise BacktestRunNotFound("Backtest run not found")


def batch_delete_backtests(db: Session, request: BacktestBatchDeleteRequest) -> int:
    if max(request.ids) > MAX_SQLITE_ID:
        raise BacktestRunNotFound("One or more backtest runs were not found")

    with db.begin():
        requested = BacktestRun.id.in_(request.ids)
        matching = requested & (BacktestRun.symbol == request.symbol)
        row_count = select(func.count()).select_from(BacktestRun)
        matching_count = row_count.where(matching).scalar_subquery()
        # Check the full set in the DELETE statement so another request cannot change it between validation and deletion.
        statement = (
            delete(BacktestRun).where(matching, matching_count == len(request.ids)).returning(BacktestRun.id)
        )
        deleted_count = len(db.scalars(statement).all())
        if deleted_count == len(request.ids):
            return deleted_count
        if deleted_count or db.scalar(row_count.where(requested)) != len(request.ids):
            raise BacktestRunNotFound("One or more backtest runs were not found")
        raise BacktestSymbolMismatch("One or more backtest runs belong to a different symbol")
