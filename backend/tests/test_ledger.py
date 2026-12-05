from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db.base import Base, make_engine
from app.guardrails.router import router as guardrails_router

NOW = datetime.now(UTC) - timedelta(minutes=5)


@pytest.fixture
def client():
    from app.ledger.router import router

    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    app = FastAPI()
    app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.include_router(guardrails_router)
    app.include_router(router)
    try:
        with TestClient(app) as http:
            yield http
    finally:
        engine.dispose()


def post(client, path, payload):
    response = client.post(path, json=payload)
    assert response.is_success, response.text
    return response.json()


def locked_plan(client, **overrides):
    draft = post(client, "/api/plans/draft", {
        "symbol": "000001", "name": "Stock", "track": "A",
        "planned_position_ratio": 0.15, "first_tranche_ratio": 0.05,
        "stop_loss_price": 8, "core_exit_rule_text": "Exit on trend breakdown",
        **overrides,
    })
    return post(client, f"/api/plans/{draft['id']}/lock", None)


def execution(client, side="BUY", **overrides):
    return post(client, "/api/ledger/executions", {
        "symbol": "000001", "name": "Stock", "side": side,
        "price": 10, "quantity": 100,
        **overrides,
    })


def test_open_holding_keeps_its_track_when_a_conflicting_plan_exists(client):
    from sqlalchemy import delete

    from app.guardrails.models import WatchlistItem

    execution(client, track="A")
    # Simulate a watchlist deletion made before the open-holding guard existed.
    with client.app.state.session_factory.begin() as db:
        db.execute(delete(WatchlistItem).where(WatchlistItem.symbol == "000001"))

    plan = locked_plan(client, track="B")
    bought = execution(client, track="B", executed_at=plan["locked_at"])
    assert (bought["execution"]["track"], bought["execution"]["plan_id"]) == ("A", None)
    assert bought["holding"]["shares"] == 200
    response = client.post("/api/ledger/executions", json={
        "symbol": "000001", "side": "BUY", "quantity": 100, "price": 10, "plan_id": plan["id"],
    })
    assert response.status_code == 409
    assert client.get("/api/ledger/summary").json()["tracks"]["B"]["holdings"] == []


def test_draft_cannot_set_execution_track_or_be_linked(client):
    draft = post(client, "/api/plans/draft", {
        "symbol": "000001", "name": "Stock", "track": "B",
        "planned_position_ratio": 0.15, "first_tranche_ratio": 0.05,
    })
    response = client.post("/api/ledger/executions", json={
        "symbol": "000001", "side": "BUY", "quantity": 100, "price": 10, "plan_id": draft["id"],
    })
    assert response.status_code == 422
    bought = execution(client)
    assert (bought["execution"]["track"], bought["execution"]["plan_id"]) == ("A", None)


def test_locked_plan_activates_at_buy_and_closes_when_position_is_flat(client):
    plan = locked_plan(client)
    bought = execution(client)
    assert bought["execution"]["plan_id"] == plan["id"]
    assert bought["holding"]["shares"] == 100
    assert client.get("/api/plans?status=ACTIVE").json()[0]["id"] == plan["id"]
    assert client.get("/api/watchlist").json()[0]["stage"] == "HOLDING"

    sold = execution(client, "SELL", price=12)
    assert sold["holding"] is None
    assert client.get("/api/plans?status=CLOSED").json()[0]["id"] == plan["id"]
    assert client.get("/api/watchlist").json()[0]["stage"] == "OBSERVATION"
    rows = client.get("/api/ledger/executions?symbol=000001&track=A&limit=1").json()
    assert [row["side"] for row in rows] == ["SELL"]


def test_unplanned_buy_is_recorded_and_remedy_plan_clears_the_holding_prompt(client):
    bought = execution(client, track="B")
    assert bought["execution"]["plan_id"] is None
    assert bought["holding"]["needs_remedy_plan"] is True
    assert client.get("/api/watchlist").json()[0]["stage"] == "HOLDING"
    deviations = client.get("/api/deviations").json()
    assert [(row["deviation_type"], row["to_track"]) for row in deviations] == [("UNPLANNED_BUY", "B")]

    payload = {"symbol": "000001", "core_exit_rule_text": "Exit on trend breakdown"}
    assert client.post("/api/ledger/remedy-plan", json=payload).status_code == 422
    result = post(client, "/api/ledger/remedy-plan", {**payload, "logic_stop_text": "Exit if thesis breaks"})
    assert result["plan"]["status"] == "ACTIVE"
    assert result["plan"]["is_remedy"] is True
    assert result["plan"]["locked_at"]
    assert result["holding"]["needs_remedy_plan"] is False
    assert result["holding"]["plan_id"] == result["plan"]["id"]
    assert client.get("/api/deviations").json() == deviations


def test_left_side_trial_checks_cumulative_buys_before_right_side_unlock(client):
    locked_plan(client, is_left_trial=True)
    execution(client, quantity=2000)
    assert client.get("/api/deviations").json() == []
    execution(client, quantity=600)
    execution(client, quantity=100, right_side_unlocked=True)
    deviations = client.get("/api/deviations").json()
    assert [row["deviation_type"] for row in deviations] == ["OVERSIZED_LEFT_TRIAL"]
    assert deviations[0]["details_json"]["bought_ratio"] == pytest.approx(0.052)


def test_locked_entry_plan_does_not_cover_unplanned_holding(client):
    execution(client)
    entry = locked_plan(client)

    holding, = client.get("/api/ledger/summary").json()["tracks"]["A"]["holdings"]
    assert holding["needs_remedy_plan"] is True
    assert holding["plan_id"] is None
    remedy = post(client, "/api/ledger/remedy-plan", {
        "symbol": "000001", "stop_loss_price": 8, "core_exit_rule_text": "Exit on trend breakdown",
    })
    assert remedy["plan"]["status"] == "ACTIVE"
    assert remedy["holding"]["needs_remedy_plan"] is False
    assert remedy["holding"]["plan_id"] == remedy["plan"]["id"]
    assert client.get("/api/plans?status=LOCKED").json() == [entry]


@pytest.mark.parametrize("status", ["LOCKED", "ACTIVE"])
def test_backfilled_buy_does_not_match_plan_locked_after_execution(client, status):
    plan = locked_plan(client)
    if status == "ACTIVE":
        assert execution(client, executed_at=plan["locked_at"])["execution"]["plan_id"] == plan["id"]

    bought = execution(client, executed_at=NOW.isoformat())
    assert bought["execution"]["plan_id"] is None
    assert bought["holding"]["needs_remedy_plan"] is (status == "LOCKED")
    assert [row["id"] for row in client.get(f"/api/plans?status={status}").json()] == [plan["id"]]
    deviation, = client.get("/api/deviations").json()
    assert deviation["deviation_type"] == "UNPLANNED_BUY"


@pytest.mark.parametrize(("quantity", "over_cap"), [(50, False), (100, True)])
def test_remedy_plan_activates_even_when_track_quota_is_exceeded(client, quantity, over_cap):
    assert client.put("/api/settings", json={"total_capital": 10000, "track_b_max_ratio": 0.2}).is_success
    locked_plan(client, track="B", symbol="000002")
    execution(client, track="B", symbol="000002")
    locked_plan(client, track="B", symbol="000003", planned_position_ratio=0.05)
    execution(client, track="B", quantity=quantity)

    remedy = post(client, "/api/ledger/remedy-plan", {
        "symbol": "000001", "stop_loss_price": 8, "core_exit_rule_text": "Exit on trend breakdown",
    })
    assert remedy["plan"]["status"] == "ACTIVE"
    assert remedy["holding"]["needs_remedy_plan"] is False
    deviations = client.get("/api/deviations?symbol=000001").json()
    assert [row["deviation_type"] for row in deviations] == (
        ["OVER_ALLOCATED", "UNPLANNED_BUY"] if over_cap else ["UNPLANNED_BUY"]
    )
    if over_cap:
        assert deviations[0]["plan_id"] == remedy["plan"]["id"]
        assert deviations[0]["to_track"] == "B"


@pytest.mark.parametrize(("quantity", "price", "flags", "expected"), [
    (100, 10, {}, True),
    (30, 11, {}, True),
    (25, 11, {}, False),
    (100, 10, {"exit_reason": "CORE_EXIT"}, False),
    (100, 8, {}, False),
    (100, 14, {"early_breakeven_exit": True}, True),
    (10, 14, {"exit_reason": "OVERRIDE"}, True),
    (10, 8, {"exit_reason": "OVERRIDE"}, False),
])
def test_two_stage_exit_records_oversized_relief_sales(client, quantity, price, flags, expected):
    locked_plan(client, relief_exit_price=11, relief_exit_ratio=0.25)
    execution(client)
    execution(client, "SELL", quantity=quantity, price=price, **flags)
    assert [row["deviation_type"] for row in client.get("/api/deviations").json()] == (
        ["EARLY_BREAKEVEN_EXIT"] if expected else []
    )


def test_split_relief_sales_use_original_share_allowance_and_exclude_core_and_stop_loss(client):
    plan = locked_plan(client, relief_exit_price=11, relief_exit_ratio=0.25)
    execution(client, quantity=60)
    execution(client, quantity=40)
    execution(client, "SELL", quantity=10, price=12, exit_reason="CORE_EXIT")
    execution(client, "SELL", quantity=5, price=9, exit_reason="STOP_LOSS")
    execution(client, "SELL", quantity=5, price=8)
    execution(client, "SELL", quantity=15, price=11, exit_reason="RELIEF")
    execution(client, "SELL", quantity=10, price=11)
    assert client.get("/api/deviations").json() == []

    sold = execution(client, "SELL", quantity=1, price=14)
    deviation, = client.get("/api/deviations").json()
    assert deviation["deviation_type"] == "EARLY_BREAKEVEN_EXIT"
    assert deviation["plan_id"] == plan["id"]
    assert deviation["details_json"]["execution_id"] == sold["execution"]["id"]
    assert deviation["details_json"]["sold_ratio"] == pytest.approx(0.26)


def test_existing_ledger_can_record_exit_reasons_after_database_initialization(client):
    from app.db.init_db import init_db

    plan = locked_plan(client, relief_exit_ratio=0.25)
    bought = execution(client)["execution"]
    engine = client.app.state.session_factory.kw["bind"]
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE trade_executions DROP COLUMN exit_reason")

    init_db(engine)
    init_db(engine)
    assert client.get("/api/ledger/executions").json() == [bought]
    assert execution(client, "SELL", quantity=30, exit_reason="CORE_EXIT")["execution"]["plan_id"] == plan["id"]
    execution(client, "SELL", quantity=25, exit_reason="RELIEF")
    assert client.get("/api/deviations").json() == []


def test_summary_and_review_keep_track_pnl_exposure_and_deviations_separate(client):
    post_settings = client.put("/api/settings", json={"total_capital": 10000})
    assert post_settings.is_success
    old = (NOW - timedelta(days=40)).isoformat()
    execution(client, track="A", fee=10, executed_at=old)
    execution(client, "SELL", quantity=40, price=12, fee=2, tax=1)
    execution(client, symbol="000002", track="B", price=20, fee=20)
    execution(client, "SELL", symbol="000002", quantity=50, price=18, fee=3, tax=2)

    summary = client.get("/api/ledger/summary").json()
    a, b = summary["tracks"]["A"], summary["tracks"]["B"]
    assert [h["symbol"] for h in a["holdings"]] == ["000001"]
    assert [h["symbol"] for h in b["holdings"]] == ["000002"]
    assert a["holdings"][0]["avg_cost"] == pytest.approx(10.1)
    assert a["holdings"][0]["cost_value"] == pytest.approx(606)
    assert b["holdings"][0]["shares"] == 50
    assert a["exposure_ratio"] == pytest.approx(0.0606)
    assert b["exposure_ratio"] == pytest.approx(0.101)
    assert a["realized_pnl"] == pytest.approx(73)
    assert b["realized_pnl"] == pytest.approx(-115)
    assert a["deviation_counts"] == b["deviation_counts"] == {"UNPLANNED_BUY": 1}

    review = client.get("/api/ledger/review-context?days=30&track=A&symbol=000001").json()
    assert list(review["tracks"]) == ["A"]
    a_review = review["tracks"]["A"]
    assert [row["side"] for row in a_review["executions"]] == ["SELL"]
    assert a_review["deviations"] == []
    assert a_review["holdings"][0]["shares"] == 60
    assert a_review["realized_pnl"] == pytest.approx(73)


@pytest.mark.parametrize("endpoint", ["preview", "commit"])
def test_broker_import_limits_uploaded_file_to_five_mebibytes(client, endpoint):
    limit = 5 * 1024 * 1024
    trade = b"symbol,side,price,quantity,executed_at\n000001,BUY,10,100,2026-12-01T09:30:00\n"
    lines, remainder = divmod(limit - len(trade), 1024)
    content = trade + (b" " * 1023 + b"\n") * lines + b" " * remainder
    path = f"/api/ledger/import/{endpoint}"

    assert client.post(path, files={"file": ("trades.csv", content + b" ")}).status_code == 413
    assert client.get("/api/ledger/executions").json() == []
    assert client.post(path, files={"file": ("trades.csv", content)}).is_success


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_broker_import_previews_then_deduplicates_repeated_identical_fills(client, extension):
    from io import BytesIO
    from openpyxl import Workbook

    header = ["证券代码", "证券名称", "业务名称", "成交均价", "发生数量", "净佣金", "印花税", "成交日期", "成交时间"]
    buy = ["000001", "平安银行", "证券买入", 10, 100, 5, 0, "2026-12-01", "09:30:00"]
    sell = ["000001", "平安银行", "证券卖出", 12, -50, 2, 1, "2026-12-01", "10:30:00"]
    dividend = ["000001", "平安银行", "红利入账", "", "", "", "", "2026-12-01", "11:30:00"]
    rows = [header, sell, buy, buy, dividend]
    if extension == "csv":
        content = "\n".join(",".join(map(str, row)) for row in rows).encode("gbk")
    else:
        book = Workbook()
        for index, row in enumerate(rows):
            book.active.append([int(row[0]), *row[1:]] if index else row)
        stream = BytesIO()
        book.save(stream)
        content = stream.getvalue()
    files = {"file": (f"trades.{extension}", content)}

    api = "/api/ledger"
    response = client.post(f"{api}/import/preview", files=files)
    assert response.is_success, response.text
    preview = response.json()
    assert preview["skipped_count"] == 1
    assert "红利入账" in preview["skipped_rows"][0]["reason"]
    assert [row["duplicate"] for row in preview["rows"]] == [False] * 3
    assert len({row["import_hash"] for row in preview["rows"]}) == 3
    assert preview["rows"][0]["executed_at"] == "2026-12-01T02:30:00Z"
    assert preview["rows"][0]["quantity"] == 50
    assert client.get(f"{api}/executions").json() == []

    if extension == "csv":
        commit = post(client, f"{api}/import/commit", {"rows": preview["rows"]})
    else:
        response = client.post(f"{api}/import/commit", files=files)
        assert response.is_success, response.text
        commit = response.json()
    assert commit["imported_count"] == 3
    assert commit["needs_remedy_plan"] == ["000001"]
    assert commit["summary"]["tracks"]["A"]["holdings"][0]["shares"] == 150
    assert commit["summary"]["tracks"]["A"]["realized_pnl"] == pytest.approx(94.5)
    assert [row["duplicate"] for row in client.post(f"{api}/import/preview", files=files).json()["rows"]] == [True] * 3
    repeated = client.post(f"{api}/import/commit", files=files).json()
    assert repeated["imported_count"] == 0
    assert repeated["duplicate_count"] == 3
    assert len(client.get(f"{api}/executions").json()) == 3


def test_track_switch_carries_open_cost_basis_and_keeps_earlier_pnl_in_original_track(client):
    plan = locked_plan(client, track="B")
    execution(client)
    execution(client, "SELL", quantity=20, price=12)
    post(client, "/api/plans/000001/switch-track", {"to_track": "A", "reason": "Swing thesis confirmed"})

    summary = client.get("/api/ledger/summary").json()["tracks"]
    assert summary["B"]["holdings"] == []
    assert summary["B"]["realized_pnl"] == 40
    assert summary["A"]["holdings"][0]["cost_value"] == 800

    execution(client, "SELL", price=13, quantity=80, executed_at=datetime.now(UTC).isoformat())
    review = client.get("/api/ledger/review-context").json()["tracks"]
    assert review["A"]["holdings"] == []
    assert review["A"]["realized_pnl"] == 240
    assert review["B"]["realized_pnl"] == 40
    assert review["A"]["deviation_counts"] == {"TRACK_SWITCH": 1}
    assert [(row["id"], row["status"]) for row in review["A"]["plans"]] == [(plan["id"], "CLOSED")]


def test_sell_before_cost_basis_is_recorded_and_backfill_reconciles_it(client):
    plan = locked_plan(client)
    later = datetime.fromisoformat(plan["locked_at"]) + timedelta(seconds=1)
    sold = execution(client, "SELL", price=12, executed_at=later.isoformat())
    assert sold["execution"]["plan_id"] == plan["id"]
    summary = client.get("/api/ledger/summary").json()["tracks"]["A"]
    assert summary["unmatched_sell_shares"] == 100
    assert summary["realized_pnl"] == 0

    execution(client, executed_at=plan["locked_at"])
    summary = client.get("/api/ledger/summary").json()["tracks"]["A"]
    assert summary["unmatched_sell_shares"] == 0
    assert summary["realized_pnl"] == 200
    assert summary["holdings"] == []
    assert client.get("/api/plans?status=CLOSED").json()[0]["id"] == plan["id"]
