import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.deepseek_client import DeepSeekClient
from app.ai.router import get_deepseek_client, router as ai_router
from app.catalysts.router import router as catalysts_router
from app.config import Settings
from app.db.base import make_engine
from app.guardrails.models import TradePlan
from app.main import create_app
from test_market_provider import StubMarketDataProvider


@pytest.fixture
def deepseek():
    requests = []
    responses = []

    def handle(request):
        assert str(request.url) == "https://deepseek.test/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer stub-key"
        requests.append(json.loads(request.content))
        answer = responses.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}],
        })

    config = Settings(_env_file=None, deepseek_api_key="stub-key", deepseek_base_url="https://deepseek.test/v1/")
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        yield DeepSeekClient(config, client=http), requests, responses


@pytest.fixture
def api(deepseek):
    engine = make_engine("sqlite://")
    provider = StubMarketDataProvider()
    app = create_app(provider=provider, bind=engine)
    app.include_router(catalysts_router)
    app.include_router(ai_router)
    app.dependency_overrides[get_deepseek_client] = lambda: deepseek[0]
    try:
        with TestClient(app) as client:
            yield client, provider
    finally:
        engine.dispose()


def post(client, path, payload):
    response = client.post(f"/api/{path}", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_catalyst_overview_merges_and_refreshes_sources(api):
    client, provider = api
    event = post(client, "catalysts/events", {
        "title": "Grid policy", "summary": "New grid investment guidance",
        "source": "codex", "event_type": "POLICY", "sectors_json": ["Energy"],
        "symbols_json": ["000001"], "published_at": "2026-12-03T08:00:00+08:00",
    })
    assert event["published_at"] == "2026-12-03T00:00:00Z"
    assert client.get("/api/catalysts/events").json() == [event]

    brief = post(client, "catalysts/briefs", {
        "title": "Grid demand", "source": "antigravity", "global_drivers": "Higher power demand",
        "summary": "Watch investment plans", "risks": "Execution delays",
        "affected_symbols_json": ["000001"], "affected_sectors_json": ["Energy"],
    })
    post(client, "catalysts/briefs", {
        "title": "Unrelated", "summary": "Another sector", "global_drivers": "", "risks": "",
        "affected_symbols_json": ["000002"], "affected_sectors_json": ["Retail"],
    })
    assert client.get("/api/catalysts/briefs", params={
        "symbol": "000001", "sector": "Energy", "limit": 1,
    }).json() == [brief]

    overview = client.get("/api/catalysts/overview").json()
    assert overview["global_market"]["instruments"][0]["symbol"] == "SPX"
    assert overview["provider_news"][0]["title"] == "1 News 0"
    assert overview["manual_events"] == [event]
    assert brief in overview["recent_briefs"]
    assert client.get("/api/catalysts/overview").json() == {
        **overview, "global_market_status": "HIT", "provider_news_status": "HIT",
    }
    refreshed = client.get("/api/catalysts/overview?refresh=true").json()
    assert refreshed["provider_news"][0]["title"] == "2 News 0"
    assert refreshed["global_market"]["instruments"][0]["price"] == 2
    provider.offline = True
    assert client.get("/api/catalysts/overview?refresh=true").json()["provider_news_status"] == "STALE"


def test_highlights_match_watchlist_and_live_plans_without_changes(api):
    client, _ = api
    watch = client.post("/api/watchlist", json={"symbol": "000001", "name": "Watch", "track": "A"})
    assert watch.status_code in (200, 201), watch.text
    draft = client.post("/api/plans/draft", json={
        "symbol": "000002", "name": "Plan", "track": "B", "planned_position_ratio": 0.1,
        "entry_low": 10, "stop_loss_price": 8, "core_exit_rule_text": "Trend breakdown",
    })
    assert draft.status_code in (200, 201), draft.text
    locked = client.post(f"/api/plans/{draft.json()['id']}/lock")
    assert locked.status_code == 200, locked.text
    active = plan_draft(client, "000004")
    with client.app.state.session_factory() as db:
        db.get(TradePlan, active["id"]).status = "ACTIVE"
        db.commit()
    before = client.get("/api/plans").json()
    now = datetime.now(UTC)
    event = post(client, "catalysts/events", {
        "title": "Sector update", "summary": "Capacity update", "event_type": "SECTOR",
        "symbols_json": ["000001", "000002", "000003", "000004"], "published_at": now.isoformat(),
    })
    post(client, "catalysts/events", {
        "title": "Old update", "summary": "Historical", "event_type": "STOCK",
        "symbols_json": ["000001"], "published_at": (now - timedelta(days=30)).isoformat(),
    })
    brief = post(client, "catalysts/briefs", {
        "title": "Impact", "summary": "Watch demand", "global_drivers": "", "risks": "",
        "affected_symbols_json": ["000002", "000002"],
    })
    highlights = client.get("/api/catalysts/highlights").json()
    assert set(highlights) == {"000001", "000002", "000004"}
    assert [(badge["kind"], badge["id"]) for badge in highlights["000001"]] == [("event", event["id"])]
    assert highlights["000004"] == highlights["000001"]
    assert {(badge["kind"], badge["id"]) for badge in highlights["000002"]} == {
        ("event", event["id"]), ("brief", brief["id"]),
    }
    assert len(highlights["000002"]) == 2
    assert client.get("/api/plans").json() == before


@pytest.mark.parametrize("key", ["", "  ", "your_deepseek_api_key_here"])
def test_unconfigured_client_and_web_route_make_no_upstream_calls(key, api, monkeypatch):
    client, provider = api

    def unexpected(request):
        pytest.fail("DeepSeek must not be called without a configured key")

    with httpx.Client(transport=httpx.MockTransport(unexpected)) as http:
        deepseek = DeepSeekClient(Settings(_env_file=None, deepseek_api_key=key), client=http)
        monkeypatch.setitem(client.app.dependency_overrides, get_deepseek_client, lambda: deepseek)
        result = deepseek.complete([{"role": "user", "content": "Stock check"}])
        response = client.post("/api/ai/stock-check", json={"symbol": "000001"}).json()
    assert result.status == response["status"] == "unconfigured"
    assert result.configured is response["configured"] is False
    assert response["message"] == (
        "DEEPSEEK_API_KEY is not configured in .env. Fill your key or use Antigravity/Codex via MCP."
    )
    assert not provider.calls
    assert client.get("/api/ai/analyses").json() == []


def analysis_answer():
    return {
        "summary": "Review the supplied quote and monitor the plan.",
        "key_points_json": ["Check trend confirmation"],
        "risks_json": ["News may be incomplete"],
        "raw_markdown": "## Review\nUse the supplied quote.",
    }


def test_stock_check_saves_analysis_with_cache_facts_and_honors_save_false(api, deepseek):
    client, _ = api
    _, requests, responses = deepseek
    responses.extend([analysis_answer(), analysis_answer()])
    payload = {"symbol": "000001", "question": "Is the entry confirmed?"}
    response = client.post("/api/ai/stock-check", json=payload).json()
    assert response["status"] == "ok"
    assert response["facts"]["quote"]["price"] == 1
    prompt = json.loads(requests[0]["messages"][-1]["content"])
    assert prompt["facts"]["quote"] == response["facts"]["quote"]
    assert prompt["question"] == payload["question"]
    assert requests[0]["model"] == "deepseek-chat"
    saved, = client.get("/api/ai/analyses?symbol=000001&limit=1").json()
    assert saved["id"] == response["analysis"]["id"]
    assert saved["source"] == "deepseek"
    assert len(saved["fact_hash"]) == 64
    preview = client.post("/api/ai/stock-check", json={**payload, "save": False}).json()
    assert preview["analysis"] is None
    assert preview["fact_hash"] == saved["fact_hash"]
    assert client.get("/api/ai/analyses").json() == [saved]


def test_external_and_manual_notes_are_retrievable_by_symbol(api):
    client, _ = api
    note = post(client, "ai/analyses", {
        **analysis_answer(), "symbol": "000001", "topic": "Earnings", "source": "codex",
        "fact_hash": "external-facts-v1",
    })
    manual = post(client, "ai/analyses", {
        **analysis_answer(), "topic": "Market review", "source": "manual",
    })
    assert manual["symbol"] is None
    assert client.get("/api/ai/analyses?symbol=000001").json() == [note]
    assert client.get("/api/ai/analyses?limit=1").json() == [manual]


def plan_draft(client, symbol="000001"):
    response = client.post("/api/plans/draft", json={
        "symbol": symbol, "name": "Test Stock", "track": "A", "planned_position_ratio": 0.1,
        "entry_low": 1, "stop_loss_price": 0.8, "core_exit_rule_text": "Trend breakdown",
        "rule_spec_json": {"entry_rules": [{"type": "close_gt_ma", "period": 5}]},
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_holding_check_uses_live_plan_and_deterministic_guidance(api, deepseek):
    client, _ = api
    draft = plan_draft(client)
    locked = client.post(f"/api/plans/{draft['id']}/lock").json()
    deepseek[2].append(analysis_answer())
    result = client.post("/api/ai/holding-check", json={"symbol": "000001"}).json()
    assert result["status"] == "ok"
    assert result["facts"]["guidance"]["guidance_state"] == "IN_ENTRY_ZONE"
    assert result["facts"]["guidance"]["price"] == 1
    assert result["analysis"]["plan_id"] == locked["id"]
    assert client.get("/api/plans").json() == [locked]
    assert client.post("/api/ai/holding-check", json={"symbol": "000002"}).status_code == 404


def test_ai_catalyst_brief_uses_global_news_and_tracked_symbols(api, deepseek):
    client, _ = api
    plan = plan_draft(client, "000002")
    assert client.post(f"/api/plans/{plan['id']}/lock").status_code == 200
    assert client.post("/api/watchlist", json={
        "symbol": "000001", "name": "Watch", "track": "A", "stage": "HOLDING",
    }).status_code == 200
    answer = {
        "title": "Overnight drivers", "global_drivers": "Global spillover",
        "affected_sectors_json": ["Energy"], "affected_symbols_json": ["000001", "000002"],
        "summary": "Review tracked exposure", "risks": "Follow-through uncertain",
    }
    deepseek[2].extend([answer, answer])
    response = client.post("/api/ai/catalyst-brief", json={}).json()
    assert response["status"] == "ok"
    facts = json.loads(deepseek[1][0]["messages"][-1]["content"])["facts"]
    assert facts["global_market"]["instruments"][0]["symbol"] == "SPX"
    assert facts["provider_news"][0]["title"] == "1 News 0"
    assert facts["watchlist"][0]["stage"] == "HOLDING"
    assert facts["live_plans"][0]["symbol"] == "000002"
    saved, = client.get("/api/catalysts/briefs").json()
    assert saved["source"] == "deepseek"
    assert saved["id"] == response["brief"]["id"]
    preview = client.post("/api/ai/catalyst-brief", json={"save": False}).json()
    assert preview["brief"] is None
    assert client.get("/api/catalysts/briefs").json() == [saved]


def test_draft_tweak_continues_conversation_and_leaves_strategy_draft_intact(api, deepseek):
    client, _ = api
    draft = plan_draft(client)
    suggested = {"entry_rules": [{"type": "close_gt_ma", "period": 10}]}
    deepseek[2].extend([{**analysis_answer(), "rule_spec": suggested}, analysis_answer()])
    first = client.post("/api/ai/draft-tweak", json={
        "symbol": "000001", "question": "Try a longer moving average", "reasoner": True,
    }).json()
    assert first["status"] == "ok"
    assert first["facts"]["strategy_draft"]["rule_spec_json"] == draft["rule_spec_json"]
    assert first["result"]["rule_spec"]["entry_rules"][0]["period"] == 10
    assert deepseek[1][0]["model"] == "deepseek-reasoner"
    second = client.post("/api/ai/draft-tweak", json={
        "symbol": "000001", "question": "Explain the downside", "conversation_id": first["conversation_id"],
    }).json()
    assert second["conversation_id"] == first["conversation_id"]
    messages = deepseek[1][1]["messages"]
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    assert "Try a longer moving average" in messages[1]["content"]
    assert client.get("/api/plans").json() == [draft]


def test_failed_or_invalid_deepseek_response_does_not_archive(api, deepseek):
    client, _ = api
    deepseek[2].extend([httpx.Response(503, text="private upstream detail"), {"unexpected": "data"}])
    for _ in range(2):
        response = client.post("/api/ai/stock-check", json={"symbol": "000001"}).json()
        assert response["status"] == "error"
        assert "private upstream detail" not in response["message"]
    assert client.get("/api/ai/analyses").json() == []


def test_cold_market_outage_preserves_manual_catalysts_and_marks_missing_price(api, deepseek):
    client, market = api
    market.offline = True
    event = post(client, "catalysts/events", {
        "title": "Manual update", "summary": "Published report", "event_type": "STOCK",
        "symbols_json": ["000001"], "published_at": datetime.now(UTC).isoformat(),
    })
    overview = client.get("/api/catalysts/overview").json()
    assert overview["manual_events"] == [event]
    assert overview["global_market"] is None
    assert overview["provider_news_status"] == "UNAVAILABLE"
    deepseek[2].append(analysis_answer())
    response = client.post("/api/ai/stock-check", json={"symbol": "000001"}).json()
    assert response["status"] == "ok"
    assert response["facts"]["quote"] is None
    assert response["facts"]["quote_status"] == "UNAVAILABLE"
