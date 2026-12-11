import asyncio
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from mcp.shared.memory import create_connected_server_and_client_session
from sqlalchemy import func, select
from sqlalchemy.engine import URL

from app.ai.models import AIAnalysis
from app.backtest.models import BacktestRun
from app.catalysts.models import CatalystBrief
from app.catalysts.schemas import EventCreate
from app.catalysts.service import create_event
from app.context import ContextBuilder
from app.db.base import make_engine
from app.guardrails.models import MARKET_TIMEZONE, AlertEvent, PlanRevision, TradePlan, utc_now
from app.guardrails.schemas import DraftInput
from app.guardrails.service import GuardrailService
from app.ledger.models import TradeExecution
from app.ledger.schemas import ExecutionInput
from app.ledger.service import LedgerService
from app.main import create_app
from app.mcp_server import create_mcp_server
from app.providers.base import DailyBar, FinancialSummary, NewsItem, StockQuote
from app.providers.cache_service import MarketCache
from test_market_provider import StubMarketDataProvider

A, B, NEW = "000001", "600000", "300001"
NOW = utc_now() - timedelta(seconds=1)
TODAY = NOW.astimezone(MARKET_TIMEZONE).date()
DRAFT = {
    "symbol": NEW, "name": "Candidate", "track": "A",
    "planned_position_ratio": 0.1, "first_tranche_ratio": 0.03, "stop_loss_price": 8,
}
ANALYSIS = {
    "symbol": A, "source": "codex", "topic": "Trend",
    "summary": "Reviewed the trend", "key_points": ["Price trend"], "risks": ["Liquidity"],
}
BRIEF = {
    "source": "antigravity", "title": "Macro update", "global_drivers": "Global drivers",
    "affected_sectors": ["Energy"], "affected_symbols": [A], "summary": "Sector update", "risks": "Volatility",
}
RULES = {"entry_rules": [{"type": "price_in_range", "min_price": 8, "max_price": 12}]}


class ContextProvider(StubMarketDataProvider):
    def get_quote(self, symbol):
        self._next("quote")
        return StockQuote(symbol=symbol, name="Test Stock", price=10, volume=200, as_of=NOW, source="stub")

    def get_bars(self, symbol, days):
        self._next("bars")
        self.bars_requests.append((symbol, days))
        return [
            DailyBar(
                symbol=symbol, trade_date=TODAY - timedelta(days=age),
                open=10, close=10, high=12 if age < 30 else 15, low=8 if age < 30 else 6,
                volume=100, source="stub",
            )
            for age in range(days - 1, -1, -1)
        ]

    def get_financials(self, symbol):
        self._next("financials")
        return [
            FinancialSummary(symbol=symbol, report_date=TODAY - timedelta(days=90 * age), eps=age, source="stub")
            for age in (3, 0, 4, 2, 1)
        ]

    def get_news(self, symbol, limit):
        self._next("news")
        return [
            NewsItem(title=title, published_at=NOW - timedelta(hours=age), symbol=symbol, source="stub")
            for title, age in (("Current news", 2), ("Old news", 72))
        ]


@pytest.fixture
def setup(tmp_path):
    engine = make_engine(URL.create("sqlite", database=str(tmp_path / "mcp.db")).render_as_string())
    provider = ContextProvider()
    app = create_app(provider=provider, bind=engine)
    try:
        with TestClient(app) as client:
            sessions = app.state.session_factory
            with sessions() as db:
                service = GuardrailService(db)
                live = service.create_or_update_draft(DraftInput(
                    **{**DRAFT, "symbol": A}, core_exit_rule_text="Exit on trend breakdown",
                ))
                service.lock_plan(live.id)
                service.close_plan(service.create_or_update_draft(DraftInput(**{**DRAFT, "symbol": A})).id)
                for symbol, track in ((A, "A"), (B, "B")):
                    LedgerService(db).record_execution(ExecutionInput(
                        symbol=symbol, track=track, side="BUY", price=10,
                        quantity=100, executed_at=live.locked_at if symbol == A else NOW,
                    ))
                for age, symbol, read in ((1, A, False), (2, B, True), (48, B, True)):
                    db.add(AlertEvent(
                        symbol=symbol, signal_type="STOP_LOSS", severity="CRITICAL",
                        message="Signal", guidance_state="TRIGGER_STOP_LOSS", is_read=read,
                        created_at=NOW - timedelta(hours=age),
                    ))
                db.commit()
                for title, symbols, age in (("Relevant", [A], 1), ("Other stock", [B], 1), ("Expired", [A], 72)):
                    create_event(db, EventCreate(
                        title=title, summary="Manual note", event_type="STOCK", symbols_json=symbols,
                        published_at=NOW - timedelta(hours=age),
                    ))
            yield client, provider, sessions
    finally:
        engine.dispose()


def test_builder_facts_and_markdown(setup):
    _, provider, sessions = setup
    with sessions() as db:
        builder = ContextBuilder(db, MarketCache(db, provider))
        market = builder.build_market_context()
        assert market["market_overview"]["breadth"]["advancing"] == 20
        assert market["sector_flows"][0]["name"] == "Energy"
        assert market["global_market"]["instruments"][0]["symbol"] == "SPX"
        assert market["recent_alert_count"] == 2
        assert "## Sector flows" in market["markdown"]
        stock = builder.build_stock_context(A)
        indicators = stock["technicals"]
        assert indicators["bar_count"] == 60
        assert [indicators[name] for name in ("ma5", "ma10", "ma20")] == [10, 10, 10]
        assert indicators["distance_from_20d_high_pct"] == pytest.approx((10 / 12 - 1) * 100)
        assert indicators["distance_from_20d_low_pct"] == 25
        assert indicators["distance_from_60d_high_pct"] == pytest.approx((10 / 15 - 1) * 100)
        assert indicators["distance_from_60d_low_pct"] == pytest.approx((10 / 6 - 1) * 100)
        assert indicators["vol_ratio_5"] == 2
        assert [row["eps"] for row in stock["financials"]] == [0, 1, 2, 3]
        assert stock["watchlist_item"]["stage"] == "HOLDING"
        assert [row["status"] for row in stock["live_plans"]] == ["ACTIVE"]
        assert [row["status"] for row in stock["historical_plans"]] == ["CLOSED"]
        assert stock["guidance"][0]["data"]["guidance_state"] == "HOLD_PLAN_INTACT"
        assert stock["recent_executions"][0]["side"] == "BUY"
        assert json.loads(json.dumps(stock)) == stock
        news = builder.build_global_and_news_context(hours=48, symbol=A)
        assert [row["title"] for row in news["provider_news"]] == ["Current news"]
        assert [row["title"] for row in news["manual_events"]] == ["Relevant"]
        assert news["tracks"]["B"] == {"holding_symbols": [B], "watchlist_symbols": [B]}
        review = builder.build_review_context(days=5, track="B", symbol=B)
        assert list(review["tracks"]) == ["B"]
        assert review["tracks"]["B"]["deviation_counts"] == {"UNPLANNED_BUY": 1}
        assert "**Track B**" in review["markdown"]


@pytest.mark.parametrize(("route", "title"), [
    ("/market", "Market context"),
    (f"/stock/{A}", f"Stock context — {A}"),
    ("/global-news?hours=48&symbol=", "Global markets and news"),
    ("/review?days=5&track=&symbol=", "Trade Ledger review"),
])
def test_rest_formats(setup, route, title):
    client, _, _ = setup
    url = f"/api/context{route}"
    suffix = "&" if "?" in url else "?"
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.json()["markdown"].startswith(f"# {title}\n")
    markdown = client.get(f"{url}{suffix}format=markdown")
    assert markdown.status_code == 200
    assert markdown.headers["content-type"].startswith("text/markdown")
    assert markdown.text.startswith(f"# {title}\n")


@pytest.mark.parametrize("warm_cache", [False, True])
def test_upstream_outage_preserves_local_context(setup, warm_cache):
    client, provider, _ = setup
    routes = ("/market", f"/stock/{A}", "/global-news")
    if warm_cache:
        for route in routes:
            assert client.get(f"/api/context{route}").is_success
    provider.offline = True
    market, stock, news = (client.get(f"/api/context{route}?refresh=true").json() for route in routes)
    assert market["market_overview_status"] == market["global_market_status"] == "UNAVAILABLE"
    assert market["market_overview"] is None and market["recent_alert_count"] == 2
    assert stock["quote_status"] == stock["technicals_status"] == stock["financials_status"] == "UNAVAILABLE"
    assert stock["quote"] is None and stock["technicals"]["ma5"] is None
    assert stock["live_plans"][0]["status"] == "ACTIVE"
    assert stock["guidance"][0]["status"] == "UNAVAILABLE"
    assert news["provider_news_status"] == "UNAVAILABLE" and news["provider_news"] == []
    assert news["manual_events"] and news["tracks"]["A"]["holding_symbols"] == [A]
    assert "UNAVAILABLE" in stock["markdown"]


async def call(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    assert not result.isError, result.content
    return result.structuredContent


def test_mcp_tool_round_trips(setup):
    _, provider, sessions = setup
    server = create_mcp_server(sessions, lambda client: provider)

    async def round_trip():
        async with create_connected_server_and_client_session(server) as client:
            tools = await client.list_tools()
            assert {tool.name for tool in tools.tools} == {
                "list_watchlist", "get_portfolio_status", "get_stock_context", "get_market_snapshot",
                "get_global_and_news_context", "list_alerts", "get_review_context", "run_stock_backtest",
                "save_ai_analysis", "save_news_and_macro_brief", "upsert_watchlist_item", "submit_plan_draft",
                "save_trade_review", "list_trade_reviews", "list_strategy_templates", "upsert_strategy_template",
                "list_plans", "delete_draft", "lock_plan", "revise_plan", "close_plan", "list_executions",
                "record_execution", "update_execution", "delete_execution",
            }
            created = await call(client, "upsert_watchlist_item", symbol=NEW, name="Candidate", track="A")
            updated = await call(
                client, "upsert_watchlist_item", symbol=NEW, name="Candidate", track="A", stage="READY", tags=["trend"],
            )
            assert created["id"] == updated["id"]
            watchlist = await call(client, "list_watchlist", track="A", stage="READY")
            assert [(item["symbol"], item["tags_json"]) for item in watchlist["result"]] == [(NEW, ["trend"])]
            rejected = await client.call_tool(
                "upsert_watchlist_item", {"symbol": NEW, "name": "Candidate", "track": "B"},
            )
            assert rejected.isError

            draft = await call(client, "submit_plan_draft", **DRAFT, rule_spec=RULES)
            assert draft["status"] == "DRAFT" and draft["rule_spec_json"] == RULES
            portfolio = (await call(client, "get_portfolio_status"))["tracks"]
            assert portfolio["A"]["quota"] == {"max_ratio": 0.75, "allocated_ratio": 0.1, "remaining_ratio": 0.65}
            assert portfolio["B"]["quota"] == {"max_ratio": 0.25, "allocated_ratio": 0, "remaining_ratio": 0.25}
            assert portfolio["A"]["exposure_ratio"] == portfolio["B"]["exposure_ratio"] == 1000 / 500000
            a, b = (portfolio[track]["holdings"][0] for track in ("A", "B"))
            assert (a["symbol"], a["needs_remedy_plan"], a["guidance"]["status"]) == (A, False, "AVAILABLE")
            assert (b["symbol"], b["needs_remedy_plan"], b["guidance"]) == (B, True, None)

            analysis = await call(client, "save_ai_analysis", **ANALYSIS, plan_id=a["plan_id"])
            brief = await call(client, "save_news_and_macro_brief", **BRIEF)
            stock = await call(client, "get_stock_context", symbol=A)
            assert stock["recent_analyses"][0]["id"] == analysis["id"]
            assert stock["recent_briefs"][0]["id"] == brief["id"]
            assert (await call(client, "get_market_snapshot"))["recent_alert_count"] == 2
            news = await call(client, "get_global_and_news_context", symbol=A, hours=48)
            assert news["recent_briefs"][0]["id"] == brief["id"]
            alerts = await call(client, "list_alerts")
            assert [row["is_read"] for row in alerts["result"]] == [False]
            assert len((await call(client, "list_alerts", unread_only=False))["result"]) == 3
            review = await call(client, "get_review_context", days=30, track="A", symbol=A)
            assert list(review["tracks"]) == ["A"] and review["tracks"]["A"]["executions"][0]["symbol"] == A
            run = await call(
                client, "run_stock_backtest", symbol=NEW, rule_spec=RULES, plan_id=draft["id"],
                start_date=(TODAY - timedelta(days=12)).isoformat(), end_date=TODAY.isoformat(),
            )
            assert run["trade_summary"] == {"buy_count": 1, "sell_count": 0}
            assert run["trades"][0]["side"] == "BUY"
            with sessions() as db:
                assert db.get(TradePlan, draft["id"]).status == "DRAFT"
                assert db.get(AIAnalysis, analysis["id"]).source == "codex"
                assert db.get(CatalystBrief, brief["id"]).affected_symbols_json == [A]
                assert db.get(BacktestRun, run["run_id"]).metrics_json == run["metrics"]

    asyncio.run(round_trip())


def test_mcp_plan_and_ledger_lifecycle_round_trips(setup):
    _, provider, sessions = setup
    server = create_mcp_server(sessions, lambda client: provider)

    async def round_trip():
        async with create_connected_server_and_client_session(server) as client:
            draft = await call(client, "submit_plan_draft", **DRAFT)
            plan_id = draft["id"]
            edited = await call(
                client, "submit_plan_draft", **DRAFT, draft_id=plan_id,
                core_exit_rule_text="Exit on trend breakdown", status="LOCKED",
            )
            assert (edited["id"], edited["status"], edited["locked_at"]) == (plan_id, "DRAFT", None)
            assert edited["core_exit_rule_text"] == "Exit on trend breakdown"

            unused = await call(client, "submit_plan_draft", **{**DRAFT, "track": "B"})
            await call(client, "submit_plan_draft", **{**DRAFT, "symbol": B})
            plans = await call(client, "list_plans", symbol=NEW, status="DRAFT", track="A")
            assert plans["result"] == [edited]
            deleted = await call(client, "delete_draft", plan_id=unused["id"])
            assert deleted == {"deleted_plan_id": unused["id"], "status": "DELETED"}
            assert (await call(client, "list_plans", symbol=NEW))["result"] == [edited]

            locked = await call(client, "lock_plan", plan_id=plan_id)
            assert locked["id"] == plan_id and locked["status"] == "LOCKED" and locked["locked_at"]
            for tool, payload, message in (
                ("delete_draft", {"plan_id": plan_id}, "Only a Strategy Draft can be deleted"),
                ("submit_plan_draft", {**DRAFT, "draft_id": plan_id}, "Only a Strategy Draft can be edited"),
            ):
                error = await client.call_tool(tool, payload)
                assert error.isError and message in error.content[0].text
            assert (await call(client, "list_plans", symbol=NEW, status="LOCKED"))["result"] == [locked]

            before = utc_now()
            bought = await call(
                client, "record_execution", symbol=NEW, side="BUY", price=10, quantity=100,
                name="Candidate", track="A", fee=4, plan_id=plan_id, notes="Entry",
            )
            buy = bought["execution"]
            assert before <= datetime.fromisoformat(buy["executed_at"]) <= utc_now()
            assert (buy["plan_id"], buy["source"], buy["notes"]) == (plan_id, "MANUAL", "Entry")
            assert (bought["holding"]["shares"], bought["holding"]["avg_cost"]) == pytest.approx((100, 10.04))
            assert bought["holding"]["plan_id"] == plan_id
            plans = await call(client, "list_plans", symbol=NEW, status="ACTIVE")
            assert [plan["id"] for plan in plans["result"]] == [plan_id]

            partial = await call(
                client, "record_execution", symbol=NEW, side="SELL", price=12, quantity=40,
                fee=2, tax=1, exit_reason="RELIEF", executed_at=buy["executed_at"],
            )
            sell = partial["execution"]
            assert sell["executed_at"] == buy["executed_at"] and sell["plan_id"] == plan_id
            assert partial["holding"]["shares"] == 60
            review = await call(client, "get_review_context", symbol=NEW, track="A")
            assert review["tracks"]["A"]["realized_pnl"] == pytest.approx(75.4)
            assert (await call(client, "list_plans", symbol=NEW))["result"][0]["status"] == "ACTIVE"

            rows = await call(client, "list_executions", symbol=NEW, track="A")
            assert rows["result"] == [sell, buy]
            assert (await call(client, "list_executions", symbol=NEW, limit=1))["result"] == [sell]
            assert (await call(client, "list_executions", symbol=NEW, track="B"))["result"] == []

            corrected = await call(
                client, "update_execution", execution_id=sell["id"], price=11, quantity=50, notes="Corrected fill",
            )
            assert corrected["execution"] == {**sell, "price": 11, "quantity": 50, "notes": "Corrected fill"}
            assert corrected["holding"]["shares"] == 50
            final = await call(
                client, "record_execution", symbol=NEW, side="SELL", price=13, quantity=50, exit_reason="CORE_EXIT",
            )
            assert final["holding"] is None
            plans = await call(client, "list_plans", symbol=NEW, status="CLOSED")
            assert [plan["id"] for plan in plans["result"]] == [plan_id]
            review = await call(client, "get_review_context", symbol=NEW, track="A")
            assert review["tracks"]["A"]["realized_pnl"] == pytest.approx(193)

            final_id = final["execution"]["id"]
            removed = await call(client, "delete_execution", execution_id=final_id, reason="Duplicate entry")
            assert removed == {"deleted_execution_id": final_id, "status": "DELETED"}
            rows = await call(client, "list_executions", symbol=NEW)
            assert rows["result"] == [corrected["execution"], buy]
            review = await call(client, "get_review_context", symbol=NEW, track="A")
            assert review["tracks"]["A"]["realized_pnl"] == pytest.approx(45)
            assert review["tracks"]["A"]["holdings"] == [corrected["holding"]]
            plans = await call(client, "list_plans", symbol=NEW, status="ACTIVE")
            assert [plan["id"] for plan in plans["result"]] == [plan_id]

    asyncio.run(round_trip())


def test_mcp_revise_and_close_plan_round_trips(setup):
    _, provider, sessions = setup
    server = create_mcp_server(sessions, lambda client: provider)

    async def round_trip():
        async with create_connected_server_and_client_session(server) as client:
            active, = (await call(client, "list_plans", symbol=A, status="ACTIVE"))["result"]
            replacement = await call(
                client, "submit_plan_draft", **{**DRAFT, "symbol": A, "stop_loss_price": 9},
                core_exit_rule_text="Exit on trend breakdown",
            )
            reason = "Raise the stop-loss price"
            revised = await call(client, "revise_plan", live_plan_id=active["id"], draft_id=replacement["id"], reason=reason)
            assert (revised["id"], revised["status"], revised["stop_loss_price"]) == (replacement["id"], "ACTIVE", 9)
            closed = await call(client, "list_plans", symbol=A, status="CLOSED")
            assert active["id"] in {plan["id"] for plan in closed["result"]}
            with sessions() as db:
                revision = db.scalar(select(PlanRevision).where(PlanRevision.replacement_plan_id == revised["id"]))
                assert (revision.replaced_plan_id, revision.reason) == (active["id"], reason)

            rejected = await client.call_tool("close_plan", {"plan_id": revised["id"], "force": False})
            assert rejected.isError and "Open holding exists" in rejected.content[0].text
            assert (await call(client, "list_plans", symbol=A, status="ACTIVE"))["result"] == [revised]
            closed = await call(client, "close_plan", plan_id=revised["id"], force=True)
            assert (closed["id"], closed["status"]) == (revised["id"], "CLOSED")
            assert (await call(client, "list_plans", symbol=A, status="ACTIVE"))["result"] == []
            review = await call(client, "get_review_context", symbol=A, track="A")
            holding, = review["tracks"]["A"]["holdings"]
            assert holding["shares"] == 100 and holding["needs_remedy_plan"] is True

    asyncio.run(round_trip())


def test_mcp_plan_and_ledger_tool_validation(setup):
    _, provider, sessions = setup
    server = create_mcp_server(sessions, lambda client: provider)

    async def validate():
        async with create_connected_server_and_client_session(server) as client:
            initial = (await call(client, "list_executions"))["result"]
            buy = {"symbol": NEW, "side": "BUY", "price": 10, "quantity": 100}
            for tool, payload, invalid_field in (
                ("list_plans", {"status": "UNKNOWN"}, "status"),
                ("list_executions", {"limit": 0}, "limit"),
                ("list_executions", {"limit": -1}, "limit"),
                ("record_execution", {**buy, "side": "HOLD"}, "side"),
                ("record_execution", {**buy, "executed_at": "invalid"}, "executed_at"),
                ("record_execution", {**buy, "quantity": 0}, "quantity"),
                ("update_execution", {"execution_id": initial[0]["id"], "fee": -1}, "fee"),
            ):
                error = await client.call_tool(tool, payload)
                assert error.isError and invalid_field in error.content[0].text
            assert (await call(client, "list_executions"))["result"] == initial

    asyncio.run(validate())


def test_mcp_review_and_strategy_round_trips(setup):
    api, provider, sessions = setup
    server = create_mcp_server(sessions, lambda client: provider)
    today = TODAY.isoformat()

    async def round_trip():
        async with create_connected_server_and_client_session(server) as client:
            review = await call(
                client, "save_trade_review", review_date=today, title="Weekly review", summary="Documented deviations",
                key_findings=["Trend held"], deviation_notes=["Unplanned buy"], action_items=["Check entry"],
                symbols=[B], track="B", window_days=7, period_type="WEEKLY", raw_markdown="# Findings",
            )
            assert review["source"] == "antigravity"
            assert review["deviation_notes_json"] == ["Unplanned buy"] and review["symbols_json"] == [B]
            assert api.get(f"/api/reviews/{review['id']}").json() == review
            await call(
                client, "save_trade_review", review_date=today, title="Another review", summary="Logged",
                source="manual",
            )
            matching = await call(
                client, "list_trade_reviews", start_date=today, end_date=today, source="antigravity", limit=1,
            )
            assert matching["result"] == [review]
            for tool, payload in (
                ("save_trade_review", {"review_date": "invalid", "title": "Bad date", "summary": "Invalid"}),
                ("list_trade_reviews", {"limit": 0}),
                ("upsert_strategy_template", {"name": "Invalid", "rule_spec": {"entry_rules": []}}),
            ):
                assert (await client.call_tool(tool, payload)).isError

            initial = (await call(client, "list_strategy_templates", track="B"))["result"]
            assert len(initial) == 1 and initial[0]["source"] == "manual"
            payload = {"name": "MCP strategy", "rule_spec": RULES, "track": "B"}
            strategy = await call(client, "upsert_strategy_template", **payload)
            assert strategy["version"] == 1 and strategy["source"] == "antigravity"
            assert strategy["rule_spec"]["entry_rules"][0]["type"] == "price_in_range"
            changed = await call(client, "upsert_strategy_template", **payload, changelog="Refined entry")
            assert changed["id"] == strategy["id"] and changed["version"] == 2
            renamed = await call(
                client, "upsert_strategy_template", **{**payload, "name": "Renamed"}, strategy_id=strategy["id"],
            )
            assert renamed["version"] == 3 and renamed["id"] == strategy["id"]
            assert renamed["name"] == "Renamed"
            url = f"/api/strategies/{strategy['id']}"
            assert api.get(url).json() == renamed
            assert api.put(url, json={"is_archived": True}).status_code == 200
            assert (await call(client, "list_strategy_templates", track="B"))["result"] == initial
            rows = (await call(client, "list_strategy_templates", track="B", include_archived=True))["result"]
            assert rows == [*initial, api.get(url).json()]

    asyncio.run(round_trip())


def test_mcp_draft_safety_and_source_validation(setup):
    _, provider, sessions = setup
    server = create_mcp_server(sessions, lambda client: provider)

    async def attempt_writes():
        async with create_connected_server_and_client_session(server) as client:
            for status in ("LOCKED", "ACTIVE"):
                result = await call(
                    client, "submit_plan_draft", **DRAFT, status=status, locked=True, active=True, is_remedy=True,
                )
                assert result["status"] == "DRAFT" and result["locked_at"] is None
                assert result["is_remedy"] is False
            for tool, payload in (
                ("submit_plan_draft", DRAFT), ("save_ai_analysis", ANALYSIS), ("save_news_and_macro_brief", BRIEF),
            ):
                result = await client.call_tool(tool, {**payload, "source": "unrecognized", "status": "LOCKED"})
                assert result.isError

    asyncio.run(attempt_writes())
    with sessions() as db:
        drafts = list(db.scalars(select(TradePlan).where(TradePlan.symbol == NEW)))
        assert [draft.status for draft in drafts] == ["DRAFT", "DRAFT"]
        assert all(draft.locked_at is None for draft in drafts)
        assert db.scalar(select(func.count(AIAnalysis.id))) == 0
        assert db.scalar(select(func.count(CatalystBrief.id))) == 0
        assert db.scalar(select(func.count(TradeExecution.id))) == 2
