from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.providers.base import MarketDataProvider
from app.providers.cache_service import MarketCache

from .engine import run_single_stock_backtest
from .models import BacktestRun
from .schemas import BacktestRequest, BacktestResultResponse


class NoBarsInWindow(ValueError):
    pass


def run_backtest(
    db: Session, provider: MarketDataProvider, request: BacktestRequest, is_st: bool = False,
) -> BacktestResultResponse:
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
    query = select(BacktestRun).order_by(BacktestRun.created_at.desc(), BacktestRun.id.desc()).limit(limit)
    if symbol is not None:
        query = query.where(BacktestRun.symbol == symbol)
    if plan_id is not None:
        query = query.where(BacktestRun.plan_id == plan_id)
    return [BacktestResultResponse.model_validate(run) for run in db.scalars(query)]


def get_backtest(db: Session, run_id: int) -> BacktestResultResponse | None:
    run = db.get(BacktestRun, run_id)
    return BacktestResultResponse.model_validate(run) if run is not None else None
