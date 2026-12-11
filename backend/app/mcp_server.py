from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from typing import Annotated, Any

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from sqlalchemy.orm import Session

from app.ai.schemas import AnalysisCreate
from app.ai.service import create_analysis
from app.backtest.schemas import BacktestRequest
from app.backtest.service import run_backtest
from app.catalysts.schemas import BriefCreate, PageLimit
from app.catalysts.service import create_brief
from app.config import settings
from app.context.builder import ContextBuilder, NewsHours, ReviewDays
from app.db.base import SessionLocal
from app.db.init_db import init_db
from app.guardrails.models import PlanSource, PlanStatus, Stage, Track
from app.guardrails.schemas import AlertRead, DraftInput, PlanRead, Symbol, WatchlistInput, WatchlistRead
from app.guardrails.service import GuardrailService
from app.ledger.models import ExitReason, Side
from app.ledger.schemas import ExecutionInput, ExecutionRead, ExecutionUpdate
from app.ledger.service import DEFAULT_DELETE_REASON, LedgerService
from app.providers.base import MarketDataProvider
from app.providers.cache_service import MarketCache
from app.providers.market_provider import build_market_provider
from app.reviews.models import ReviewPeriod
from app.reviews.schemas import ReviewCreate, ReviewWindow
from app.reviews.service import create_review, list_reviews
from app.strategies.models import DEFAULT_CORE_EXIT_RULE_TEXT
from app.strategies.schemas import StrategyTemplateCreate
from app.strategies.service import list_strategies, upsert_strategy

ToolObject = dict[str, Any]


def create_mcp_server(
    session_factory: Callable[[], Session] = SessionLocal,
    provider_factory: Callable[[httpx.Client], MarketDataProvider] = build_market_provider,
) -> FastMCP:
    server = FastMCP("ashare-copilot")

    @contextmanager
    def context() -> Iterator[ContextBuilder]:
        with session_factory() as db, httpx.Client(timeout=5, follow_redirects=True) as client:
            cache = MarketCache(db, provider_factory(client), settings.intraday_poll_interval_seconds)
            yield ContextBuilder(db, cache)

    @server.tool()
    def list_watchlist(track: Track | None = None, stage: Stage | None = None) -> list[ToolObject]:
        """Read Watchlist Pool items, optionally filtered by track and stage."""
        with session_factory() as db:
            items = GuardrailService(db).list_watchlist(track, stage)
            return [WatchlistRead.model_validate(item).model_dump(mode="json") for item in items]

    @server.tool()
    def get_portfolio_status() -> ToolObject:
        """Read separate Track A/B quotas, cost exposure, holdings, Remedy Plan flags and Sentinel guidance."""
        with context() as builder:
            return builder.portfolio_status()

    @server.tool()
    def get_stock_context(symbol: Symbol) -> ToolObject:
        """Read market facts, plans, guidance, research and executions for one stock."""
        with context() as builder:
            return builder.build_stock_context(symbol)

    @server.tool()
    def get_market_snapshot() -> ToolObject:
        """Read local market breadth, sector flows, overnight global markets and portfolio context."""
        with context() as builder:
            return builder.build_market_context()

    @server.tool()
    def get_global_and_news_context(hours: NewsHours = 48, symbol: Symbol | None = None) -> ToolObject:
        """Read global markets, recent news, manual events, Catalyst Briefs and tracked symbols."""
        with context() as builder:
            return builder.build_global_and_news_context(hours, symbol)

    @server.tool()
    def list_alerts(unread_only: bool = True) -> list[ToolObject]:
        """Read recorded Signals. Set unread_only to false to include read alerts."""
        with session_factory() as db:
            alerts = GuardrailService(db).list_alerts(is_read=False if unread_only else None)
            return [AlertRead.model_validate(alert).model_dump(mode="json") for alert in alerts]

    @server.tool()
    def get_review_context(days: ReviewDays = 30, track: Track | None = None, symbol: Symbol | None = None) -> ToolObject:
        """Read Trade Ledger review data and Markdown for the requested window and optional filters."""
        with context() as builder:
            return builder.build_review_context(days, track, symbol)

    @server.tool()
    def save_trade_review(
        review_date: str, title: str, summary: str, key_findings: list[str] | None = None,
        deviation_notes: list[str] | None = None, action_items: list[str] | None = None,
        symbols: list[Symbol] | None = None, raw_markdown: str = "", period_type: ReviewPeriod = "DAILY",
        window_days: ReviewWindow = 1, track: Track | None = None, source: PlanSource = "antigravity",
    ) -> ToolObject:
        """Save a Trade Review journal entry. Use YYYY-MM-DD for the review date."""
        data = ReviewCreate(
            review_date=date.fromisoformat(review_date), title=title, summary=summary,
            key_findings_json=key_findings or [], deviation_notes_json=deviation_notes or [],
            action_items_json=action_items or [], symbols_json=symbols or [], raw_markdown=raw_markdown,
            period_type=period_type, window_days=window_days, track=track, source=source,
        )
        with session_factory() as db:
            return create_review(db, data).model_dump(mode="json")

    @server.tool()
    def list_trade_reviews(
        start_date: str | None = None, end_date: str | None = None, source: PlanSource | None = None,
        limit: PageLimit = 20,
    ) -> list[ToolObject]:
        """Read saved Trade Reviews, newest first, with optional inclusive YYYY-MM-DD dates and source."""
        start = date.fromisoformat(start_date) if start_date is not None else None
        end = date.fromisoformat(end_date) if end_date is not None else None
        with session_factory() as db:
            return [review.model_dump(mode="json") for review in list_reviews(db, start, end, source, limit=limit)]

    @server.tool()
    def list_strategy_templates(track: Track | None = None, include_archived: bool = False) -> list[ToolObject]:
        """Read reusable Strategy Templates, optionally including archived templates."""
        with session_factory() as db:
            return [strategy.model_dump(mode="json") for strategy in list_strategies(db, track, include_archived)]

    @server.tool()
    def upsert_strategy_template(
        name: str, rule_spec: dict, track: Track = "A", description: str = "",
        default_planned_position_ratio: float = 0.2, default_first_tranche_ratio: float = 0.1,
        is_left_trial: bool = False, default_core_exit_rule_text: str = DEFAULT_CORE_EXIT_RULE_TEXT,
        changelog: str = "", source: PlanSource = "antigravity", strategy_id: int | None = None,
    ) -> ToolObject:
        """Save a reusable Strategy Template by ID or name. An update increments its version."""
        data = StrategyTemplateCreate(
            name=name, rule_spec=rule_spec, track=track, description=description,
            default_planned_position_ratio=default_planned_position_ratio,
            default_first_tranche_ratio=default_first_tranche_ratio, is_left_trial=is_left_trial,
            default_core_exit_rule_text=default_core_exit_rule_text, changelog=changelog, source=source,
        )
        with session_factory() as db:
            return upsert_strategy(db, data, strategy_id).model_dump(mode="json")

    @server.tool()
    def run_stock_backtest(
        symbol: Symbol, rule_spec: dict, start_date: str, end_date: str, initial_capital: float = 100000.0,
        plan_id: int | None = None, strategy_name: str = "MCP Strategy",
    ) -> ToolObject:
        """Run and save a price-and-volume Single-Stock Backtest. Dates use YYYY-MM-DD."""
        request = BacktestRequest(
            symbol=symbol, rule_spec=rule_spec, start_date=start_date, end_date=end_date,
            initial_capital=initial_capital, plan_id=plan_id, strategy_name=strategy_name,
        )
        with context() as builder:
            run = run_backtest(builder.db, builder.cache.provider, request)
        trades = [trade.model_dump(mode="json") for trade in run.trades]
        return {
            "run_id": run.id,
            "metrics": run.metrics.model_dump(mode="json"),
            "trade_summary": {
                "buy_count": sum(trade.side == "BUY" for trade in run.trades),
                "sell_count": sum(trade.side == "SELL" for trade in run.trades),
            },
            "trades": trades,
        }

    @server.tool()
    def save_ai_analysis(
        symbol: Symbol | None, source: PlanSource, topic: str, summary: str,
        key_points: list[str], risks: list[str], raw_markdown: str = "", plan_id: int | None = None,
    ) -> ToolObject:
        """Save an analysis note from antigravity, codex, deepseek or manual."""
        data = AnalysisCreate(
            symbol=symbol, source=source, topic=topic, summary=summary, key_points_json=key_points,
            risks_json=risks, raw_markdown=raw_markdown, plan_id=plan_id,
        )
        with session_factory() as db:
            return create_analysis(db, data).model_dump(mode="json")

    @server.tool()
    def save_news_and_macro_brief(
        source: PlanSource, title: str, global_drivers: str, affected_sectors: list[str],
        affected_symbols: list[str], summary: str, risks: str,
    ) -> ToolObject:
        """Save a Catalyst Brief for human review."""
        data = BriefCreate(
            source=source, title=title, global_drivers=global_drivers, affected_sectors_json=affected_sectors,
            affected_symbols_json=affected_symbols, summary=summary, risks=risks,
        )
        with session_factory() as db:
            return create_brief(db, data).model_dump(mode="json")

    @server.tool()
    def upsert_watchlist_item(
        symbol: Symbol, name: str, track: Track, stage: Stage = "OBSERVATION",
        reason: str = "", tags: list[str] | None = None, is_left_trial: bool = False,
    ) -> ToolObject:
        """Create or update a Watchlist Pool item within its track."""
        data = WatchlistInput(
            symbol=symbol, name=name, track=track, stage=stage, reason=reason,
            tags_json=tags or [], is_left_trial=is_left_trial,
        )
        with session_factory() as db:
            item = GuardrailService(db).upsert_watchlist(data)
            return WatchlistRead.model_validate(item).model_dump(mode="json")

    @server.tool()
    def submit_plan_draft(
        symbol: Symbol, name: str, track: Track, planned_position_ratio: float, first_tranche_ratio: float,
        stop_loss_price: float | None = None, logic_stop_text: str = "",
        entry_low: float | None = None, entry_high: float | None = None,
        relief_exit_price: float | None = None, relief_exit_ratio: float | None = None,
        core_exit_rule_text: str = "", trailing_drawdown_pct: float | None = None,
        is_left_trial: bool = False, rule_spec: dict | None = None,
        thesis: str = "", source: PlanSource = "antigravity", draft_id: int | None = None,
    ) -> ToolObject:
        """Create or edit a Strategy Draft with DRAFT status for manual confirmation."""
        draft = DraftInput(
            symbol=symbol, name=name, track=track, planned_position_ratio=planned_position_ratio,
            first_tranche_ratio=first_tranche_ratio, stop_loss_price=stop_loss_price, logic_stop_text=logic_stop_text,
            entry_low=entry_low, entry_high=entry_high, relief_exit_price=relief_exit_price,
            relief_exit_ratio=relief_exit_ratio, core_exit_rule_text=core_exit_rule_text,
            trailing_drawdown_pct=trailing_drawdown_pct, is_left_trial=is_left_trial,
            rule_spec_json=rule_spec, thesis=thesis, source=source, id=draft_id,
        )
        with session_factory() as db:
            plan = GuardrailService(db).create_or_update_draft(draft)
            return PlanRead.model_validate(plan).model_dump(mode="json")

    @server.tool()
    def list_plans(
        symbol: Symbol | None = None, status: PlanStatus | None = None, track: Track | None = None,
    ) -> list[ToolObject]:
        """Read Trade Plans, optionally filtered by symbol, status and track."""
        with session_factory() as db:
            plans = GuardrailService(db).list_plans(symbol=symbol, status=status, track=track)
            return [PlanRead.model_validate(plan).model_dump(mode="json") for plan in plans]

    @server.tool()
    def delete_draft(plan_id: int) -> ToolObject:
        """Delete a Strategy Draft by plan ID."""
        with session_factory() as db:
            GuardrailService(db).delete_draft(plan_id)
            return {"deleted_plan_id": plan_id, "status": "DELETED"}

    @server.tool()
    def lock_plan(plan_id: int) -> ToolObject:
        """Lock a Strategy Draft after validating its rules and track allocation."""
        with session_factory() as db:
            plan = GuardrailService(db).lock_plan(plan_id)
            return PlanRead.model_validate(plan).model_dump(mode="json")

    @server.tool()
    def revise_plan(live_plan_id: int, draft_id: int, reason: str = "") -> ToolObject:
        """Replace a live Trade Plan with a Strategy Draft for the same symbol and track."""
        with session_factory() as db:
            plan = GuardrailService(db).revise_plan(live_plan_id, draft_id, reason)
            return PlanRead.model_validate(plan).model_dump(mode="json")

    @server.tool()
    def close_plan(plan_id: int, force: bool = False) -> ToolObject:
        """Close a Trade Plan. Set force to true to close the last live plan for an open holding."""
        with session_factory() as db:
            plan = GuardrailService(db).close_plan(plan_id, force=force)
            return PlanRead.model_validate(plan).model_dump(mode="json")

    @server.tool()
    def list_executions(
        symbol: Symbol | None = None, track: Track | None = None, limit: Annotated[int, Field(ge=1)] = 100,
    ) -> list[ToolObject]:
        """Read Trade Ledger executions, newest first, with optional symbol and track filters."""
        with session_factory() as db:
            rows = LedgerService(db).list_executions(symbol=symbol, track=track, limit=limit)
            return [ExecutionRead.model_validate(row).model_dump(mode="json") for row in rows]

    @server.tool()
    def record_execution(
        symbol: Symbol, side: Side, price: float, quantity: int, name: str = "", track: Track | None = None,
        fee: float = 0.0, tax: float = 0.0, executed_at: str | None = None, plan_id: int | None = None,
        notes: str = "", exit_reason: ExitReason | None = None, right_side_unlocked: bool = False,
        early_breakeven_exit: bool = False, legacy_holding: bool = False, init_stop_loss_price: float | None = None,
        init_logic_stop_text: str = "", init_core_exit_rule_text: str = "", init_thesis: str = "",
    ) -> ToolObject:
        """Record a completed Trade Ledger execution. The execution time defaults to the current time."""
        data = ExecutionInput(
            symbol=symbol, side=side, price=price, quantity=quantity, name=name, track=track, fee=fee, tax=tax,
            plan_id=plan_id, notes=notes, exit_reason=exit_reason, right_side_unlocked=right_side_unlocked,
            early_breakeven_exit=early_breakeven_exit, legacy_holding=legacy_holding,
            init_stop_loss_price=init_stop_loss_price, init_logic_stop_text=init_logic_stop_text,
            init_core_exit_rule_text=init_core_exit_rule_text, init_thesis=init_thesis,
            **({"executed_at": executed_at} if executed_at is not None else {}),
        )
        with session_factory() as db:
            result = LedgerService(db).record_execution(data)
            holding = result["holding"]
            return {
                "execution": result["execution"].model_dump(mode="json"),
                "holding": holding.model_dump(mode="json") if holding is not None else None,
            }

    @server.tool()
    def update_execution(
        execution_id: int, name: str | None = None, track: Track | None = None, price: float | None = None,
        quantity: int | None = None, fee: float | None = None, tax: float | None = None, notes: str | None = None,
        plan_id: int | None = None, convert_to_planned: bool = False, init_stop_loss_price: float | None = None,
        init_logic_stop_text: str = "", correction_reason: str = "",
    ) -> ToolObject:
        """Correct a Trade Ledger execution and return the resulting holding, if open."""
        data = ExecutionUpdate(
            name=name, track=track, price=price, quantity=quantity, fee=fee, tax=tax, notes=notes, plan_id=plan_id,
            convert_to_planned=convert_to_planned, init_stop_loss_price=init_stop_loss_price,
            init_logic_stop_text=init_logic_stop_text, correction_reason=correction_reason,
        )
        with session_factory() as db:
            result = LedgerService(db).update_execution(execution_id, data)
            holding = result["holding"]
            return {
                "execution": result["execution"].model_dump(mode="json"),
                "holding": holding.model_dump(mode="json") if holding is not None else None,
            }

    @server.tool()
    def delete_execution(execution_id: int, reason: str = DEFAULT_DELETE_REASON) -> ToolObject:
        """Withdraw a Trade Ledger execution and recalculate the affected holding and plan status."""
        with session_factory() as db:
            LedgerService(db).delete_execution(execution_id, reason)
            return {"deleted_execution_id": execution_id, "status": "DELETED"}

    return server


mcp = create_mcp_server()


if __name__ == "__main__":
    init_db()
    mcp.run(transport="stdio")
