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


@pytest.mark.parametrize("legacy_holding", [False, True])
def test_open_holding_keeps_its_track_when_a_conflicting_plan_exists(client, legacy_holding):
    from sqlalchemy import delete

    from app.guardrails.models import WatchlistItem

    execution(client, track="A")
    # Simulate a watchlist deletion made before the open-holding guard existed.
    with client.app.state.session_factory.begin() as db:
        db.execute(delete(WatchlistItem).where(WatchlistItem.symbol == "000001"))

    plan = locked_plan(client, track="B")
    bought = execution(client, track="B", executed_at=plan["locked_at"], legacy_holding=legacy_holding)
    assert (bought["execution"]["track"], bought["execution"]["plan_id"]) == ("A", None)
    assert bought["holding"]["shares"] == 200
    response = client.post("/api/ledger/executions", json={
        "symbol": "000001", "side": "BUY", "quantity": 100, "price": 10, "plan_id": plan["id"],
    })
    assert response.status_code == 409
    assert client.get("/api/ledger/summary").json()["tracks"]["B"]["holdings"] == []
    assert client.get("/api/plans").json() == [plan]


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


def test_remedy_plan_replaces_locked_entry_plan_for_unplanned_holding(client):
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
    assert client.get("/api/plans?status=LOCKED").json() == []
    closed, = client.get("/api/plans?status=CLOSED").json()
    assert closed["id"] == entry["id"]


def test_revision_carries_ledger_coverage_without_rebinding_old_fills(client):
    old = locked_plan(client)
    bought = execution(client)["execution"]
    draft = post(client, "/api/plans/draft", {
        "symbol": "000001", "name": "Stock", "track": "A",
        "planned_position_ratio": 0.15, "stop_loss_price": 9, "core_exit_rule_text": "Exit on trend breakdown",
        "relief_exit_price": 12, "relief_exit_ratio": 0.25,
    })
    replacement = post(client, f"/api/plans/{old['id']}/revise", {"draft_id": draft["id"]})
    assert replacement["status"] == "ACTIVE"
    holding, = client.get("/api/ledger/summary").json()["tracks"]["A"]["holdings"]
    assert (holding["plan_id"], holding["needs_remedy_plan"]) == (replacement["id"], False)

    path = f"/api/ledger/executions/{bought['id']}"
    corrected = client.patch(path, json={"price": 10.5})
    assert corrected.is_success, corrected.text
    assert corrected.json()["execution"]["plan_id"] == old["id"]
    assert corrected.json()["holding"]["plan_id"] == replacement["id"]
    assert client.get("/api/plans?status=ACTIVE").json() == [replacement]

    sale = execution(client, "SELL", quantity=25, price=12, exit_reason="RELIEF")["execution"]
    assert sale["plan_id"] == replacement["id"]
    assert client.get("/api/deviations").json() == []
    execution(client, "SELL", quantity=1, price=12, exit_reason="RELIEF")
    deviation, = client.get("/api/deviations").json()
    assert (deviation["plan_id"], deviation["details_json"]["sold_ratio"]) == (replacement["id"], 0.26)

    assert client.post(f"/api/plans/{replacement['id']}/close?force=true").is_success
    corrected = client.patch(path, json={"fee": 5})
    assert corrected.is_success, corrected.text
    assert corrected.json()["execution"]["plan_id"] == old["id"]
    assert corrected.json()["holding"]["needs_remedy_plan"] is True
    assert client.get("/api/plans?status=ACTIVE").json() == []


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

    plan = locked_plan(client, relief_exit_price=11, relief_exit_ratio=0.25)
    bought = execution(client)["execution"]
    engine = client.app.state.session_factory.kw["bind"]
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE trade_executions DROP COLUMN exit_reason")
        connection.exec_driver_sql("ALTER TABLE trade_executions DROP COLUMN deleted_at")
        connection.exec_driver_sql("ALTER TABLE trade_executions DROP COLUMN right_side_unlocked")
        connection.exec_driver_sql("DROP TABLE plan_revisions")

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


@pytest.mark.parametrize(("price", "quantity", "expected_ratio"), [(10, 100, 0.01), (50, 2000, 0.20002), (60, 10000, 1.0)])
def test_legacy_holding_creates_active_plan_without_quota_rejection(client, price, quantity, expected_ratio):
    from app.ledger.schemas import ExecutionInput
    from app.ledger.service import LedgerService

    locked_plan(client, symbol="000002", track="B", planned_position_ratio=0.25)
    with client.app.state.session_factory() as db:
        result = LedgerService(db).record_execution(ExecutionInput(
            symbol="000001", name="Stock", track="B", side="BUY", price=price, quantity=quantity,
            fee=8, tax=2, executed_at=NOW, legacy_holding=True,
        ))
    holding = result["holding"]
    assert (holding.track, holding.shares, holding.needs_remedy_plan) == ("B", quantity, True)
    assert holding.plan_id == result["execution"].plan_id
    plan, = client.get("/api/plans?symbol=000001").json()
    assert plan["planned_position_ratio"] == pytest.approx(expected_ratio)
    assert plan["first_tranche_ratio"] == plan["planned_position_ratio"]
    assert (plan["status"], plan["is_remedy"], plan["source"]) == ("ACTIVE", False, "manual")
    assert datetime.fromisoformat(plan["locked_at"]) == NOW
    assert plan["stop_loss_price"] is None
    assert plan["logic_stop_text"] == ""
    assert plan["core_exit_rule_text"] == "跌破 20 日均线或主线逻辑破坏离场"
    assert plan["thesis"] == "历史存量持仓初始化"
    assert client.get("/api/deviations?include_corrected=true").json() == []
    assert client.get("/api/watchlist").json()[0]["stage"] == "HOLDING"


def test_legacy_holding_import_uses_initial_rules_and_reuses_plan(client):
    old = {"symbol": "000001", "side": "BUY", "price": 10, "quantity": 100, "executed_at": NOW.isoformat()}
    batch = {"rows": [
        {**old, "legacy_holding": True, "init_stop_loss_price": 8,
         "init_logic_stop_text": "  Trend breaks  ", "init_core_exit_rule_text": "  Thesis fails  ",
         "init_thesis": "  Historical entry  "},
        {**old, "executed_at": (NOW + timedelta(seconds=1)).isoformat(), "legacy_holding": True},
    ]}
    result = post(client, "/api/ledger/import/commit", batch)
    assert result["imported_count"] == 2
    assert result["needs_remedy_plan"] == []
    holding, = result["summary"]["tracks"]["A"]["holdings"]
    plan, = client.get("/api/plans").json()
    assert (holding["shares"], holding["plan_id"]) == (200, plan["id"])
    assert (plan["stop_loss_price"], plan["logic_stop_text"], plan["core_exit_rule_text"], plan["thesis"]) == (
        8, "Trend breaks", "Thesis fails", "Historical entry",
    )
    assert client.get("/api/deviations").json() == []
    assert post(client, "/api/ledger/import/commit", batch)["duplicate_count"] == 2


def test_patch_execution_binds_locked_plan_and_only_corrects_unplanned_buy(client):
    from sqlalchemy import select

    from app.guardrails.models import PlanDeviation, PlanDeviationCorrection

    plan = locked_plan(client)
    row = execution(client, executed_at=NOW.isoformat())["execution"]
    path = f"/api/ledger/executions/{row['id']}"
    with client.app.state.session_factory.begin() as db:
        db.add_all([
            PlanDeviation(symbol="000001", deviation_type="OVER_ALLOCATED", to_track="B",
                          reason="Imported marker", details_json={"execution_id": row["id"]}),
            PlanDeviation(symbol="000001", deviation_type="OVER_ALLOCATED", to_track="A", reason="Unrelated"),
        ])
    response = client.patch(path, json={
        "name": "Corrected name", "track": "A", "price": 12, "quantity": 150,
        "fee": 4, "tax": 1, "notes": "broker receipt", "plan_id": plan["id"],
        "correction_reason": "  Original plan verified  ",
    })
    assert response.status_code == 200, response.text
    result = response.json()
    expected = {
        "name": "Corrected name", "track": "A", "price": 12, "quantity": 150,
        "fee": 4, "tax": 1, "notes": "broker receipt", "plan_id": plan["id"],
    }
    assert {key: result["execution"][key] for key in expected} == expected
    assert result["holding"]["cost_value"] == 1805
    assert result["holding"]["plan_id"] == plan["id"]
    assert client.get("/api/plans?status=ACTIVE").json()[0]["id"] == plan["id"]
    assert client.patch(path, json={"plan_id": plan["id"], "correction_reason": "retry"}).status_code == 200
    with client.app.state.session_factory() as db:
        assert list(db.scalars(select(PlanDeviationCorrection.reason))) == ["Original plan verified"]
    assert {row["reason"] for row in client.get("/api/deviations").json()} == {"Unrelated", "Imported marker"}
    assert len(client.get("/api/deviations?include_corrected=true").json()) == 3
    summary = client.get("/api/ledger/summary").json()["tracks"]
    assert summary["B"]["holdings"] == []
    assert summary["A"]["deviation_counts"] == {"OVER_ALLOCATED": 1}
    assert summary["B"]["deviation_counts"] == {"OVER_ALLOCATED": 1}
    review = client.get("/api/ledger/review-context?symbol=000001").json()["tracks"]
    assert [row["reason"] for row in review["A"]["deviations"]] == ["Unrelated"]
    assert [row["reason"] for row in review["B"]["deviations"]] == ["Imported marker"]


@pytest.mark.parametrize("existing_plan", ["none", "locked", "remedy"])
def test_convert_to_planned_creates_or_reuses_plan_and_only_corrects_unplanned_buy(client, existing_plan):
    from app.guardrails.models import PlanDeviation

    row = execution(client, price=30, quantity=2000, executed_at=NOW.isoformat())["execution"]
    if existing_plan == "locked":
        plan = locked_plan(client)
    elif existing_plan == "remedy":
        plan = post(client, "/api/ledger/remedy-plan", {
            "symbol": "000001", "stop_loss_price": 28, "core_exit_rule_text": "Trend break",
        })["plan"]
    with client.app.state.session_factory.begin() as db:
        db.add(PlanDeviation(symbol="000001", deviation_type="OVER_ALLOCATED", to_track="A",
                             reason="Separate deviation", details_json={"execution_id": row["id"]}))

    path = f"/api/ledger/executions/{row['id']}"
    for _ in range(2):
        response = client.patch(path, json={"convert_to_planned": True, "correction_reason": "Verified"})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["holding"]["needs_remedy_plan"] is (existing_plan == "none")
        assert result["holding"]["plan_id"] == result["execution"]["plan_id"]
    saved_plan, = client.get("/api/plans").json()
    assert (saved_plan["status"], saved_plan["is_remedy"]) == ("ACTIVE", False)
    if existing_plan == "none":
        assert datetime.fromisoformat(saved_plan["locked_at"]) == NOW
    else:
        assert saved_plan["id"] == plan["id"]
    if existing_plan == "remedy":
        assert (saved_plan["stop_loss_price"], saved_plan["core_exit_rule_text"]) == (28, "Trend break")
    if existing_plan != "locked":
        assert saved_plan["planned_position_ratio"] == saved_plan["first_tranche_ratio"] == 0.12
    assert [row["deviation_type"] for row in client.get("/api/deviations").json()] == ["OVER_ALLOCATED"]


def test_patch_execution_validates_plan_and_rolls_back_fields(client):
    row = execution(client)["execution"]
    path = f"/api/ledger/executions/{row['id']}"
    wrong_symbol = locked_plan(client, symbol="000002")
    draft = post(client, "/api/plans/draft", {
        "symbol": "000001", "name": "Stock", "track": "A", "planned_position_ratio": 0.15,
    })
    for plan_id, status in [(wrong_symbol["id"], 422), (draft["id"], 422), (999, 404)]:
        assert client.patch(path, json={"price": 13, "plan_id": plan_id}).status_code == status
    for invalid in ({"quantity": 0}, {"price": 0}, {"fee": -1}, {"tax": -1}, {"plan_id": 0}, {"side": "SELL"},
                    {"name": " \t "}):
        assert client.patch(path, json=invalid).status_code == 422
    assert client.get("/api/ledger/executions").json() == [row]
    assert client.patch("/api/ledger/executions/999", json={}).status_code == 404
    assert client.get("/api/deviations").json()[0]["deviation_type"] == "UNPLANNED_BUY"


def test_patch_and_delete_sell_recompute_pnl_and_watchlist_stage(client):
    execution(client, price=10, quantity=100, executed_at=NOW.isoformat())
    sold = execution(
        client, "SELL", price=12, quantity=100, executed_at=(NOW + timedelta(seconds=1)).isoformat(),
    )["execution"]
    path = f"/api/ledger/executions/{sold['id']}"
    assert client.get("/api/watchlist").json()[0]["stage"] == "OBSERVATION"

    response = client.patch(path, json={"quantity": 90, "fee": 5, "convert_to_planned": True})
    assert response.status_code == 200, response.text
    assert response.json()["holding"]["shares"] == 10
    assert response.json()["execution"]["plan_id"] is None
    assert client.get("/api/plans").json() == []
    assert client.get("/api/watchlist").json()[0]["stage"] == "HOLDING"
    assert client.get("/api/ledger/summary").json()["tracks"]["A"]["realized_pnl"] == 175

    assert client.delete(path).status_code == 204
    summary = client.get("/api/ledger/summary").json()["tracks"]["A"]
    assert summary["holdings"][0]["shares"] == 100
    assert summary["realized_pnl"] == 0
    assert summary["deviation_counts"] == {"UNPLANNED_BUY": 1}


@pytest.mark.parametrize(("reason", "saved_reason"), [("  Duplicate fill  ", "Duplicate fill"), ("  ", "误录成交撤销")])
def test_delete_execution_records_correction_and_preserves_remaining_holding(client, reason, saved_reason):
    from sqlalchemy import select

    from app.guardrails.models import PlanDeviationCorrection

    first = execution(client)["execution"]
    second = execution(client)["execution"]
    first_path = f"/api/ledger/executions/{first['id']}"
    response = client.delete(first_path, params={"reason": reason})
    assert (response.status_code, response.content) == (204, b"")
    assert client.delete(first_path).status_code == 404
    with client.app.state.session_factory() as db:
        assert list(db.scalars(select(PlanDeviationCorrection.reason))) == [saved_reason]
    assert client.get("/api/watchlist").json()[0]["stage"] == "HOLDING"
    summary = client.get("/api/ledger/summary").json()["tracks"]["A"]
    assert summary["holdings"][0]["shares"] == 100
    assert summary["deviation_counts"] == {"UNPLANNED_BUY": 1}
    assert client.delete(f"/api/ledger/executions/{second['id']}").status_code == 204
    assert client.get("/api/watchlist").json()[0]["stage"] == "OBSERVATION"
    assert client.get("/api/ledger/executions").json() == []
    assert client.get("/api/deviations").json() == []
    assert len(client.get("/api/deviations?include_corrected=true").json()) == 2


def test_delete_last_planned_execution_after_track_switch_resets_current_stage(client):
    plan = locked_plan(client, track="B")
    row = execution(client)["execution"]
    post(client, "/api/plans/000001/switch-track", {"to_track": "A", "reason": "Swing thesis confirmed"})
    assert client.delete(f"/api/ledger/executions/{row['id']}").status_code == 204
    item, = client.get("/api/watchlist").json()
    assert (item["track"], item["stage"]) == ("A", "OBSERVATION")
    remaining_plan, = client.get("/api/plans?status=LOCKED").json()
    assert remaining_plan["id"] == plan["id"]
    assert [row["deviation_type"] for row in client.get("/api/deviations").json()] == ["TRACK_SWITCH"]


@pytest.mark.parametrize("bind_plan", [False, True])
@pytest.mark.parametrize("other_fill", [False, True])
def test_patch_execution_rejects_silent_track_move_and_split(client, bind_plan, other_fill):
    plan = locked_plan(client, track="B")
    fill = execution(client, executed_at=NOW.isoformat())["execution"]
    if other_fill:
        execution(client, executed_at=NOW.isoformat())
    patch = {"plan_id": plan["id"]} if bind_plan else {"track": "B"}
    response = client.patch(f"/api/ledger/executions/{fill['id']}", json={**patch, "price": 11})
    assert response.status_code == 409
    tracks = client.get("/api/ledger/summary").json()["tracks"]
    assert tracks["B"]["holdings"] == []
    assert tracks["A"]["holdings"][0]["cost_value"] == (2000 if other_fill else 1000)
    assert client.get("/api/plans?status=LOCKED").json() == [plan]


def test_patch_plan_binding_preserves_execution_track_before_logged_switch(client):
    plan = locked_plan(client, track="B")
    fill = execution(client)["execution"]
    post(client, "/api/plans/000001/switch-track", {"to_track": "A", "reason": "Swing thesis confirmed"})
    response = client.patch(f"/api/ledger/executions/{fill['id']}", json={"plan_id": plan["id"], "price": 11})
    assert response.status_code == 200, response.text
    assert response.json()["execution"]["track"] == "B"
    assert response.json()["holding"]["track"] == "A"


def test_patch_and_delete_reconcile_linked_plan_and_watchlist(client):
    plan = locked_plan(client, relief_exit_price=12, relief_exit_ratio=0.25)
    execution(client)
    sell = execution(client, "SELL", quantity=100, price=12)["execution"]
    path = f"/api/ledger/executions/{sell['id']}"

    def assert_state(status, stage):
        current, = client.get(f"/api/plans?status={status}").json()
        assert current["id"] == plan["id"]
        assert client.get("/api/watchlist").json()[0]["stage"] == stage

    assert_state("CLOSED", "OBSERVATION")
    assert client.patch(path, json={"quantity": 50, "plan_id": plan["id"]}).status_code == 200
    assert_state("ACTIVE", "HOLDING")
    assert [row["deviation_type"] for row in client.get("/api/deviations").json()] == ["EARLY_BREAKEVEN_EXIT"]
    assert client.patch(path, json={"quantity": 100}).status_code == 200
    assert_state("CLOSED", "OBSERVATION")
    assert client.delete(path).status_code == 204
    assert_state("ACTIVE", "HOLDING")


def test_delete_last_buy_keeps_remedy_plan_closed(client):
    fill = execution(client)["execution"]
    plan = post(client, "/api/ledger/remedy-plan", {
        "symbol": "000001", "stop_loss_price": 8, "core_exit_rule_text": "Trend break",
    })["plan"]
    assert client.delete(f"/api/ledger/executions/{fill['id']}").status_code == 204
    assert [row["id"] for row in client.get("/api/plans?status=CLOSED").json()] == [plan["id"]]
    assert client.get("/api/watchlist").json()[0]["stage"] == "OBSERVATION"


@pytest.mark.parametrize("active", [False, True])
def test_legacy_buy_reuses_live_plan_locked_after_the_fill(client, active):
    plan = locked_plan(client, track="B")
    if active:
        execution(client, executed_at=plan["locked_at"])
    result = execution(client, legacy_holding=True, executed_at=NOW.isoformat())
    assert result["execution"]["plan_id"] == plan["id"]
    saved, = client.get("/api/plans").json()
    assert (saved["id"], saved["status"], saved["planned_position_ratio"]) == (plan["id"], "ACTIVE", 0.15)


def test_fully_sold_legacy_holding_initializes_closed_plan_with_symbol_name(client):
    execution(client, "SELL", executed_at=NOW.isoformat())
    result = execution(client, name=" \t ", legacy_holding=True, executed_at=(NOW - timedelta(days=1)).isoformat())
    assert result["holding"] is None
    plan, = client.get("/api/plans").json()
    assert (plan["name"], plan["status"]) == ("000001", "CLOSED")


@pytest.mark.parametrize("init_stop", [{"init_stop_loss_price": 8}, {"init_logic_stop_text": " Trend breaks "}, {}])
def test_converted_holding_stop_reminder_and_plan_name(client, init_stop):
    fill = execution(client, name=" \t ")["execution"]
    response = client.patch(f"/api/ledger/executions/{fill['id']}", json={"convert_to_planned": True, **init_stop})
    assert response.status_code == 200, response.text
    assert response.json()["holding"]["needs_remedy_plan"] is (not init_stop)
    plan, = client.get("/api/plans").json()
    assert plan["name"] == "000001"
    if not init_stop:
        repaired = post(client, "/api/ledger/remedy-plan", {
            "symbol": "000001", "stop_loss_price": 8, "core_exit_rule_text": "Trend break",
        })
        assert repaired["plan"]["id"] == plan["id"]
        assert repaired["holding"]["needs_remedy_plan"] is False


def test_patch_buy_rechecks_cumulative_left_trial_on_later_fills(client):
    plan = locked_plan(client, is_left_trial=True)
    first = execution(client, quantity=2000)["execution"]
    later = execution(client, quantity=600)["execution"]
    execution(client, quantity=100, right_side_unlocked=True)
    path = f"/api/ledger/executions/{first['id']}"
    assert client.patch(path, json={"price": 9}).status_code == 200
    assert client.get("/api/deviations").json() == []
    assert client.patch(path, json={"quantity": 2200, "plan_id": plan["id"]}).status_code == 200
    deviation, = client.get("/api/deviations").json()
    assert deviation["deviation_type"] == "OVERSIZED_LEFT_TRIAL"
    assert deviation["details_json"]["execution_id"] == later["id"]


def test_deleted_execution_id_is_retained_and_excluded_from_ledger_and_guardrails(client):
    locked_plan(client, is_left_trial=True)
    old = execution(client, quantity=3000)["execution"]
    old_path = f"/api/ledger/executions/{old['id']}"
    assert client.delete(old_path).status_code == 204
    fill = execution(client, quantity=2500)["execution"]
    assert fill["id"] > old["id"]
    assert client.patch(old_path, json={"quantity": 1}).status_code == 404
    assert client.get("/api/ledger/executions").json() == [fill]
    review = client.get("/api/ledger/review-context").json()["tracks"]["A"]
    assert [row["id"] for row in review["executions"]] == [fill["id"]]
    assert review["holdings"][0]["shares"] == 2500
    assert review["deviations"] == []


def test_withdrawn_broker_fill_can_be_reimported_under_a_new_id(client):
    batch = {"rows": [{"symbol": "000001", "side": "BUY", "price": 10, "quantity": 100,
                       "executed_at": NOW.isoformat()}]}
    assert post(client, "/api/ledger/import/commit", batch)["imported_count"] == 1
    first, = client.get("/api/ledger/executions").json()
    assert client.delete(f"/api/ledger/executions/{first['id']}").status_code == 204
    assert post(client, "/api/ledger/import/commit", batch)["imported_count"] == 1
    restored, = client.get("/api/ledger/executions").json()
    assert restored["id"] > first["id"]
    assert [row["details_json"]["execution_id"] for row in client.get("/api/deviations").json()] == [restored["id"]]


def test_deleted_sale_is_excluded_from_cumulative_relief_exit(client):
    locked_plan(client, relief_exit_price=11, relief_exit_ratio=0.25)
    execution(client)
    withdrawn = execution(client, "SELL", quantity=25, exit_reason="RELIEF")["execution"]
    assert client.delete(f"/api/ledger/executions/{withdrawn['id']}").status_code == 204
    assert execution(client, "SELL", quantity=25, exit_reason="RELIEF")["holding"]["shares"] == 75
    assert client.get("/api/deviations").json() == []
