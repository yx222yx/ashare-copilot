import json
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.deepseek_client import DeepSeekClient
from app.ai.router import get_deepseek_client
from app.config import Settings
from app.db.base import make_engine
from app.guardrails.models import MARKET_TIMEZONE, utc_now
from app.ledger.schemas import ExecutionInput
from app.ledger.service import LedgerService
from app.main import create_app
from test_market_provider import StubMarketDataProvider

REVIEW = {"review_date": "2026-12-04", "title": "Trade Ledger review", "summary": "Reviewed entries"}
STRATEGY = {
    "name": "Test strategy",
    "rule_spec": {"entry_rules": [{"type": "close_gt_ma", "period": 20}]},
}
GENERATED = {
    "title": "Weekly Trade Review",
    "summary": "Found an unplanned entry in Track B.",
    "key_findings_json": ["One entry"],
    "deviation_notes_json": ["Unplanned buy"],
    "action_items_json": ["Review entry criteria"],
    "symbols_json": ["600000"],
    "raw_markdown": "# Weekly Trade Review",
}


@pytest.fixture
def api():
    engine = make_engine("sqlite://")
    app = create_app(provider=StubMarketDataProvider(), bind=engine)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        engine.dispose()


def post(api, path, payload):
    response = api.post(path, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_review_crud_and_filters(api):
    path = "/api/reviews"
    first = post(api, path, {**REVIEW, "track": "A", "symbols_json": ["000001"]})
    second = post(api, path, {**REVIEW, "source": "codex", "period_type": "WEEKLY", "window_days": 7})
    older = post(api, path, {**REVIEW, "review_date": "2026-12-03"})
    assert first["source"] == "manual" and first["period_type"] == "DAILY"
    assert first["key_findings_json"] == [] and first["created_at"].endswith("Z")
    assert api.get(path).json() == [second, first, older]
    assert api.get(path, params={
        "start_date": REVIEW["review_date"], "end_date": REVIEW["review_date"],
        "source": "codex", "period_type": "WEEKLY", "limit": 1,
    }).json() == [second]
    assert api.get(path, params={"limit": 1}).json() == [second]

    detail = f"{path}/{first['id']}"
    changed = api.patch(detail, json={"title": "Updated", "track": None, "action_items_json": ["Follow up"]})
    assert changed.status_code == 200, changed.text
    assert changed.json()["track"] is None and changed.json()["symbols_json"] == ["000001"]
    assert changed.json()["updated_at"].endswith("Z")
    assert api.get(detail).json() == changed.json()
    for patch in ({"title": None}, {"source": None}, {"window_days": 366}, {"symbols_json": ["1"]}, {"title": "  "}):
        assert api.patch(detail, json=patch).status_code == 422
    assert api.post(path, json={**REVIEW, "window_days": 0}).status_code == 422
    response = api.delete(detail)
    assert response.status_code == 204 and response.content == b""
    assert api.get(detail).status_code == 404
    assert api.patch(detail, json={"title": "Missing"}).status_code == 404
    assert api.delete(detail).status_code == 404


@pytest.mark.parametrize("key", ["", "your_deepseek_api_key_here"])
def test_review_generate_unconfigured(api, key):
    def unexpected_request(request):
        pytest.fail("An unconfigured DeepSeek client attempted HTTP")

    with httpx.Client(transport=httpx.MockTransport(unexpected_request)) as http:
        client = DeepSeekClient(Settings(_env_file=None, deepseek_api_key=key), client=http)
        api.app.dependency_overrides[get_deepseek_client] = lambda: client
        response = api.post("/api/reviews/generate", json={})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "unconfigured" and response.json()["configured"] is False
    assert response.json()["review"] is None and api.get("/api/reviews").json() == []


def test_review_generate_preview_and_save(api):
    with api.app.state.session_factory() as db:
        LedgerService(db).record_execution(ExecutionInput(
            symbol="600000", track="B", side="BUY", price=10, quantity=100, executed_at=utc_now(),
        ))

    def complete(request):
        payload = json.loads(request.content)
        assert payload["model"] == "deepseek-reasoner"
        assert payload["response_format"] == {"type": "json_object"}
        user = json.loads(payload["messages"][-1]["content"])
        assert user["question"] == "How did entries compare with the plans?"
        assert user["period_type"] == "WEEKLY" and user["facts"]["days"] == 7
        assert list(user["facts"]["tracks"]) == ["B"]
        assert user["facts"]["tracks"]["B"]["deviation_counts"] == {"UNPLANNED_BUY": 1}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(GENERATED)}}]})

    request = {
        "period_type": "WEEKLY", "track": "B", "days": 7, "reasoner": True,
        "question": "How did entries compare with the plans?",
    }
    with httpx.Client(transport=httpx.MockTransport(complete)) as http:
        client = DeepSeekClient(Settings(_env_file=None, deepseek_api_key="stub-key"), client=http)
        api.app.dependency_overrides[get_deepseek_client] = lambda: client
        preview = api.post("/api/reviews/generate", json={**request, "save": False})
        assert preview.status_code == 200, preview.text
        assert preview.json()["status"] == "ok" and preview.json()["review"] is None
        assert preview.json()["raw_markdown"] == GENERATED["raw_markdown"]
        assert api.get("/api/reviews").json() == []

        before = datetime.now(MARKET_TIMEZONE).date().isoformat()
        saved = api.post("/api/reviews/generate", json={**request, "review_date": before})
        default_date = api.post("/api/reviews/generate", json=request)
        after = datetime.now(MARKET_TIMEZONE).date().isoformat()

    assert saved.status_code == default_date.status_code == 200
    assert saved.json()["model"] == "deepseek-reasoner"
    record = saved.json()["review"]
    assert record["source"] == "deepseek" and record["review_date"] == before
    assert (record["track"], record["period_type"], record["window_days"]) == ("B", "WEEKLY", 7)
    assert {key: record[key] for key in GENERATED} == GENERATED
    assert default_date.json()["review"]["review_date"] in {before, after}
    assert api.get(f"/api/reviews/{record['id']}").json() == record


@pytest.mark.parametrize("upstream_status,content", [(200, "invalid JSON"), (200, '{"title":"incomplete"}'), (503, "")])
def test_review_generate_errors_do_not_save(api, upstream_status, content):
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(
        upstream_status, json={"choices": [{"message": {"content": content}}]},
    ))) as http:
        client = DeepSeekClient(Settings(_env_file=None, deepseek_api_key="stub-key"), client=http)
        api.app.dependency_overrides[get_deepseek_client] = lambda: client
        response = api.post("/api/reviews/generate", json={})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "error" and response.json()["message"]
    assert response.json()["review"] is None and api.get("/api/reviews").json() == []


def test_historical_review_ends_at_shanghai_midnight(api):
    now = datetime.now(MARKET_TIMEZONE)
    cutoff = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=3)
    payload = {"symbol": "600000", "track": "B", "side": "BUY", "price": 10, "quantity": 100}
    with api.app.state.session_factory() as db:
        ledger = LedgerService(db)
        ledger.record_execution(ExecutionInput(**payload, executed_at=cutoff - timedelta(days=2)))
        in_window = ledger.record_execution(ExecutionInput(**payload, executed_at=cutoff - timedelta(microseconds=1)))
        ledger.record_execution(ExecutionInput(**payload, executed_at=cutoff))
        planned_payload = {**payload, "symbol": "600001"}
        planned = ledger.record_execution(ExecutionInput(
            **planned_payload, executed_at=cutoff - timedelta(microseconds=1), legacy_holding=True,
            init_stop_loss_price=8,
        ))
        ledger.record_execution(ExecutionInput(**{**planned_payload, "side": "SELL", "price": 12}, executed_at=cutoff))

    def complete(request):
        message = json.loads(json.loads(request.content)["messages"][-1]["content"])
        facts = message["facts"]["tracks"]["B"]
        fill_id = in_window["execution"].id
        assert [row["id"] for row in facts["executions"]] == [fill_id, planned["execution"].id]
        assert [row["details_json"]["execution_id"] for row in facts["deviations"]] == [fill_id]
        assert facts["deviation_counts"] == {"UNPLANNED_BUY": 1}
        assert [(holding["symbol"], holding["shares"]) for holding in facts["holdings"]] == [
            ("600000", 200), ("600001", 100),
        ]
        assert facts["realized_pnl"] == 0
        assert facts["plans"] == []
        assert all("needs_remedy_plan" not in holding for holding in facts["holdings"])
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(GENERATED)}}]})

    with httpx.Client(transport=httpx.MockTransport(complete)) as http:
        client = DeepSeekClient(Settings(_env_file=None, deepseek_api_key="stub-key"), client=http)
        api.app.dependency_overrides[get_deepseek_client] = lambda: client
        response = api.post("/api/reviews/generate", json={
            "review_date": (cutoff.date() - timedelta(days=1)).isoformat(), "days": 1, "track": "B",
        })
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "ok"
        future = api.post("/api/reviews/generate", json={"review_date": (now.date() + timedelta(days=1)).isoformat()})
        assert future.status_code == 422


def test_deleting_all_seeded_strategies_leaves_collection_empty(api):
    path = "/api/strategies"
    presets = api.get(path).json()
    assert len(presets) == 4
    for row in presets:
        assert api.delete(f"{path}/{row['id']}").status_code == 204
    assert api.get(path).json() == []
    assert api.get(path, params={"include_archived": "true"}).json() == []


def test_strategy_defaults_are_seeded_once_before_filtering(api):
    path = "/api/strategies"
    track_b = api.get(path, params={"track": "B"}).json()
    strategies = api.get(path).json()
    assert len(strategies) == 4
    assert strategies == api.get(path).json()
    assert all(row["source"] == "manual" and row["version"] == 1 for row in strategies)
    assert [row["track"] for row in strategies] == ["A", "A", "A", "B"]
    assert track_b == strategies[-1:]
    assert track_b[0]["default_first_tranche_ratio"] == track_b[0]["default_planned_position_ratio"] == 0.15
    assert track_b[0]["rule_spec"]["stop_loss"]["pct"] == 5
    left_trial = strategies[2]
    assert left_trial["is_left_trial"] and left_trial["default_planned_position_ratio"] == 0.24
    assert left_trial["default_first_tranche_ratio"] == 0.08


def test_strategy_crud_versioning_and_clone(api):
    path = "/api/strategies"
    original = post(api, path, {**STRATEGY, "source": "codex", "track": "B"})
    assert original["version"] == 1 and original["created_at"].endswith("Z")
    assert original["rule_spec"]["entry_rules"][0]["type"] == "close_gt_ma"
    assert "rule_spec_json" not in original
    assert api.get(path).json() == [original]
    assert api.post(path, json=STRATEGY).status_code == 409

    detail = f"{path}/{original['id']}"
    changed = api.put(detail, json={"description": "Updated rationale", "changelog": "Revised"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["version"] == 2 and changed.json()["rule_spec"] == original["rule_spec"]
    assert api.get(detail).json() == changed.json()
    clone_response = api.post(f"{detail}/clone")
    assert clone_response.status_code == 201, clone_response.text
    clone = clone_response.json()
    assert clone["name"] == f"{STRATEGY['name']} (副本)"
    assert clone["source"] == "manual" and clone["version"] == 1
    assert clone["description"] == changed.json()["description"] and clone["rule_spec"] == original["rule_spec"]
    assert post(api, f"{detail}/clone", {})["name"] == f"{clone['name']} 2"
    named = post(api, f"{detail}/clone", {"name": "Explicit clone"})
    assert named["name"] == "Explicit clone"
    assert api.post(f"{detail}/clone", json={"name": clone["name"]}).status_code == 409
    assert api.put(detail, json={"name": clone["name"]}).status_code == 409

    archive = api.put(detail, json={"is_archived": True})
    assert archive.status_code == 200 and archive.json()["version"] == 3
    assert original["id"] not in {row["id"] for row in api.get(path).json()}
    assert archive.json() in api.get(path, params={"track": "B", "include_archived": True}).json()
    response = api.delete(detail)
    assert response.status_code == 204 and response.content == b""
    assert api.get(detail).status_code == 404
    assert api.put(detail, json={}).status_code == 404
    assert api.post(f"{detail}/clone").status_code == 404
    assert api.delete(detail).status_code == 404


def test_strategy_validates_rules_and_merged_left_trial_ratios(api):
    path = "/api/strategies"
    invalid_spec = {"entry_rules": [{"type": "close_gt_ma", "period": 20, "unexpected": 1}]}
    assert api.post(path, json={**STRATEGY, "rule_spec": invalid_spec}).status_code == 422
    assert api.post(path, json={**STRATEGY, "is_left_trial": True}).status_code == 422
    strategy = post(api, path, {
        **STRATEGY, "is_left_trial": True, "default_planned_position_ratio": 0.24, "default_first_tranche_ratio": 0.08,
    })
    detail = f"{path}/{strategy['id']}"
    for patch in (
        {"default_planned_position_ratio": 0.21}, {"default_first_tranche_ratio": 0.09},
        {"default_first_tranche_ratio": None}, {"rule_spec": invalid_spec},
    ):
        assert api.put(detail, json=patch).status_code == 422
    assert api.get(detail).json() == strategy
    valid = api.put(detail, json={"default_first_tranche_ratio": 0.07, "default_planned_position_ratio": 0.21})
    assert valid.status_code == 200 and valid.json()["version"] == 2
