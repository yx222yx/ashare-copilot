from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base, make_engine
from app.providers.base import DailyBar, StockQuote, UpstreamError
from app.providers.cache_service import MarketCache


NOW = datetime(2026, 11, 30, 2, 0, tzinfo=UTC)


@pytest.fixture
def db():
    from app.guardrails import models
    from app.ledger import models as ledger_models

    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine, expire_on_commit=False) as session:
            yield session
    finally:
        engine.dispose()


def draft_fields(symbol="000001", track="A", **overrides):
    return {
        "symbol": symbol, "name": f"Stock {symbol}", "track": track,
        "planned_position_ratio": 0.15, "first_tranche_ratio": 0.05,
        "entry_low": 9, "entry_high": 10, "stop_loss_price": 8,
        "core_exit_rule_text": "Exit after a 10% drawdown from the peak",
        "relief_exit_price": 12, "relief_exit_ratio": 0.25,
        "trailing_drawdown_pct": 10,
        **overrides,
    }


@pytest.mark.parametrize(("track", "cap"), [("A", 0.75), ("B", 0.25)])
def test_locked_and_active_plans_use_only_their_own_track_quota(db, track, cap):
    from app.guardrails.schemas import DraftInput
    from app.guardrails.service import GuardrailConflict, GuardrailService

    service = GuardrailService(db)
    existing = service.create_or_update_draft(DraftInput(**draft_fields(
        track=track, planned_position_ratio=cap - 0.05,
    )))
    service.lock_plan(existing.id)
    existing.status = "ACTIVE"  # A manual execution has been recorded by the ledger.
    db.commit()

    final = service.create_or_update_draft(DraftInput(**draft_fields(
        "000002", track, planned_position_ratio=0.05,
    )))
    assert service.lock_plan(final.id).status == "LOCKED"

    excess = service.create_or_update_draft(DraftInput(**draft_fields("000003", track)))
    with pytest.raises(GuardrailConflict, match="quota"):
        service.lock_plan(excess.id)
    assert excess.status == "DRAFT"

    other_track = "B" if track == "A" else "A"
    independent = service.create_or_update_draft(DraftInput(**draft_fields("000004", other_track)))
    assert service.lock_plan(independent.id).status == "LOCKED"


def test_left_side_trial_rejects_oversized_first_tranche_and_accepts_one_third(db):
    from app.guardrails.schemas import DraftInput
    from app.guardrails.service import GuardrailService, GuardrailValidationError

    service = GuardrailService(db)
    fields = draft_fields(is_left_trial=True, first_tranche_ratio=0.06)
    draft = service.create_or_update_draft(DraftInput(**fields))
    with pytest.raises(GuardrailValidationError, match="1/3"):
        service.lock_plan(draft.id)
    assert draft.status == "DRAFT"
    fields["first_tranche_ratio"] = 0.05
    assert service.create_or_update_draft(DraftInput(id=draft.id, **fields)).status == "DRAFT"
    assert service.lock_plan(draft.id).locked_at is not None


@pytest.mark.parametrize(("symbols", "ratio", "conflict"), [
    (("000001", "000002"), 0.15, "Track B quota exceeded"),
    (("000001", "000001"), 0.1, "A live Trade Plan already exists for this symbol; use revise to replace it"),
])
def test_simultaneous_locks_enforce_quota_and_one_live_plan(tmp_path, symbols, ratio, conflict):
    from app.guardrails.schemas import DraftInput
    from app.guardrails.service import GuardrailConflict, GuardrailService

    engine = make_engine(URL.create("sqlite", database=str(tmp_path / "guardrails.db")).render_as_string())
    start = Barrier(2, timeout=5)

    def lock(plan_id):
        with Session(engine) as session:
            start.wait()
            try:
                return GuardrailService(session).lock_plan(plan_id).status
            except GuardrailConflict as error:
                assert str(error) == conflict
                return "BLOCKED"

    try:
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            service = GuardrailService(session)
            ids = [
                service.create_or_update_draft(DraftInput(**draft_fields(symbol, "B", planned_position_ratio=ratio))).id
                for symbol in symbols
            ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(lock, ids)) == ["BLOCKED", "LOCKED"]
    finally:
        engine.dispose()


@pytest.mark.parametrize(("overrides", "error"), [
    ({"planned_position_ratio": 0, "first_tranche_ratio": 0}, "greater than 0"),
    ({"first_tranche_ratio": 0.150002}, "at most the planned position ratio"),
    ({"first_tranche_ratio": 0.15}, None),
    ({"first_tranche_ratio": 0.1500005}, None),
    ({"stop_loss_price": None, "logic_stop_text": "  "}, "stop-loss"),
    ({"core_exit_rule_text": "  "}, "core exit rule"),
    ({"relief_exit_ratio": 0}, "Two-Stage Exit"),
    ({"relief_exit_ratio": -0.1}, "Two-Stage Exit"),
    ({"relief_exit_ratio": 0.3501}, "Two-Stage Exit"),
    ({"relief_exit_ratio": 0.35}, None),
    ({"relief_exit_ratio": None}, "must both be set or both omitted"),
    ({"relief_exit_price": None}, "must both be set or both omitted"),
    ({"relief_exit_ratio": None, "relief_exit_price": None}, None),
    ({"stop_loss_price": None, "logic_stop_text": "Thesis no longer holds"}, None),
])
def test_plan_lock_validates_position_and_exit_rules(db, overrides, error):
    from app.guardrails.schemas import DraftInput
    from app.guardrails.service import GuardrailService, GuardrailValidationError

    service = GuardrailService(db)
    draft = service.create_or_update_draft(DraftInput(**draft_fields(**overrides)))
    if error is None:
        assert service.lock_plan(draft.id).status == "LOCKED"
    else:
        with pytest.raises(GuardrailValidationError, match=error):
            service.lock_plan(draft.id)
        assert draft.status == "DRAFT"


def test_mid_holding_track_switch_checks_quota_and_preserves_deviation(db):
    from app.guardrails.models import PlanDeviation, TradePlan
    from app.guardrails.schemas import DraftInput, WatchlistInput
    from app.guardrails.service import GuardrailConflict, GuardrailService, GuardrailValidationError

    service = GuardrailService(db)
    item = WatchlistInput(symbol="000001", name="Stock", track="B", stage="HOLDING")
    service.upsert_watchlist(item)
    with pytest.raises(GuardrailConflict, match="switch"):
        service.upsert_watchlist(item.model_copy(update={"track": "A"}))
    held = service.create_or_update_draft(DraftInput(**draft_fields(track="B")))
    service.lock_plan(held.id)
    # A second live plan could already exist in databases written before Ticket #16.
    second = TradePlan(status="LOCKED", **draft_fields(track="B", planned_position_ratio=0.1))
    db.add(second)
    held.status = "ACTIVE"
    db.commit()
    assert service.list_plans(symbol=item.symbol) == service.live_plans(item.symbol) == [held, second]

    blocker = service.create_or_update_draft(DraftInput(**draft_fields(
        "000002", planned_position_ratio=0.6,
    )))
    service.lock_plan(blocker.id)
    with pytest.raises(GuardrailValidationError, match="reason"):
        service.switch_track(item.symbol, "A", "  ")
    with pytest.raises(GuardrailConflict, match="quota"):
        service.switch_track(item.symbol, "A", "Fundamental trend confirmed")
    assert service.list_watchlist(track="B", stage="HOLDING")[0].symbol == item.symbol
    assert held.track == second.track == "B"
    assert service.list_deviations() == []

    service.close_plan(blocker.id)
    deviation = service.switch_track(item.symbol, "A", " Fundamental trend confirmed ")
    assert service.list_watchlist(track="A", stage="HOLDING")[0].symbol == item.symbol
    assert (held.track, held.status, second.track, second.status) == ("A", "ACTIVE", "A", "LOCKED")
    assert (deviation.deviation_type, deviation.plan_id, deviation.from_track, deviation.to_track) == (
        "TRACK_SWITCH", held.id, "B", "A",
    )

    with pytest.raises(IntegrityError, match="immutable"):
        db.execute(update(PlanDeviation).where(PlanDeviation.id == deviation.id).values(reason="edited"))
    db.rollback()
    with pytest.raises(IntegrityError, match="immutable"):
        db.delete(deviation)
        db.commit()
    db.rollback()
    assert service.list_deviations()[0].reason == "Fundamental trend confirmed"


def test_correction_filter_and_immutable_deviation_triggers(db, guardrails_api):
    from app.guardrails.models import PlanDeviation, PlanDeviationCorrection
    from app.guardrails.service import GuardrailService

    corrected = PlanDeviation(symbol="000001", deviation_type="UNPLANNED_BUY", reason="Original")
    open_deviation = PlanDeviation(symbol="000002", deviation_type="UNPLANNED_BUY", reason="Pending")
    db.add_all([corrected, open_deviation])
    db.flush()
    corrected_id = corrected.id
    db.add(PlanDeviationCorrection(deviation_id=corrected_id, reason="Verified receipt"))
    db.commit()

    service = GuardrailService(db)
    assert service.list_deviations() == [open_deviation]
    assert service.list_deviations("000001", include_corrected=True) == [corrected]
    db.rollback()

    for sql in (
        "UPDATE plan_deviations SET reason = 'Modified' WHERE id = ?",
        "DELETE FROM plan_deviations WHERE id = ?",
        "INSERT OR REPLACE INTO plan_deviations SELECT * FROM plan_deviations WHERE id = ?",
    ):
        with pytest.raises(IntegrityError, match="immutable"):
            with db.get_bind().begin() as connection:
                connection.exec_driver_sql(sql, (corrected_id,))

    with pytest.raises(IntegrityError, match="UNIQUE"):
        db.add(PlanDeviationCorrection(deviation_id=corrected_id))
        db.commit()
    db.rollback()

    assert guardrails_api.get("/api/deviations?symbol=000001").json() == []
    row, = guardrails_api.get("/api/deviations?symbol=000001&include_corrected=true").json()
    assert (row["id"], row["reason"]) == (corrected_id, "Original")
    assert guardrails_api.get("/api/deviations?include_corrected=maybe").status_code == 422


def quote_at(price, as_of=NOW, symbol="000001"):
    return StockQuote(symbol=symbol, name="Stock", price=price, volume=200, source="test", as_of=as_of)


def daily_bars(symbol, as_of):
    return [
        DailyBar(
            symbol=symbol, trade_date=as_of.date() - timedelta(days=age),
            open=20 - age, close=20 - age, high=20 - age, low=20 - age,
            volume=100, source="test",
        )
        for age in range(21)
    ]


@pytest.mark.parametrize(("status", "price", "state"), [
    ("LOCKED", 8, "WAIT_ENTRY"),
    ("LOCKED", 9, "IN_ENTRY_ZONE"),
    ("LOCKED", 10, "IN_ENTRY_ZONE"),
    ("ACTIVE", 11.9, "HOLD_PLAN_INTACT"),
    ("ACTIVE", 12, "TRIGGER_RELIEF_REDUCE"),
    ("ACTIVE", 20, "TRIGGER_RELIEF_REDUCE"),
    ("ACTIVE", 8, "TRIGGER_STOP_LOSS"),
    ("ACTIVE", 10.8, "TRIGGER_TRAILING_STOP"),
])
def test_sentinel_guidance_is_pure_and_uses_completed_bars(status, price, state):
    from app.guardrails.models import TradePlan
    from app.guardrails.sentinel import SignalSentinel

    plan = TradePlan(id=1, status=status, peak_price_seen=12, **draft_fields())
    quote = quote_at(price)
    bars = daily_bars(quote.symbol, quote.as_of)
    result = SignalSentinel.evaluate(quote, bars, plan)
    assert result.guidance_state == state
    assert (result.ma5, result.ma10, result.ma20, result.vol_ratio_5) == (17, 14.5, 9.5, 2)
    assert plan.peak_price_seen == 12


class StubMarket:
    def __init__(self):
        self.quote = quote_at(15)
        self.unavailable_symbols = set()

    def get_quote(self, symbol):
        if symbol in self.unavailable_symbols:
            raise UpstreamError("unavailable")
        return self.quote.model_copy(update={"symbol": symbol})

    def get_bars(self, symbol, days):
        return daily_bars(symbol, self.quote.as_of)[-days:]


def test_sentinel_scan_persists_active_peak_and_deduplicates_by_trading_day(db):
    from app.guardrails.schemas import DraftInput
    from app.guardrails.sentinel import SignalSentinel
    from app.guardrails.service import GuardrailService

    service = GuardrailService(db)
    plan = service.create_or_update_draft(DraftInput(**draft_fields()))
    service.lock_plan(plan.id)
    plan.status = "ACTIVE"
    db.commit()
    unavailable = service.create_or_update_draft(DraftInput(**draft_fields("000002")))
    service.lock_plan(unavailable.id)

    provider = StubMarket()
    provider.unavailable_symbols.add(unavailable.symbol)
    cache = MarketCache(db, provider, quote_ttl=0)
    sentinel = SignalSentinel(cooldown=timedelta(minutes=5))
    assert [item.signal_type for item in sentinel.scan_all(db, cache, now=NOW)] == ["TRIGGER_RELIEF_REDUCE"]
    assert plan.peak_price_seen == 15
    assert sentinel.scan_all(db, cache, now=NOW + timedelta(seconds=15)) == []

    provider.quote = quote_at(13)
    trailing, = sentinel.scan_all(db, cache, now=NOW + timedelta(seconds=30))
    assert (trailing.signal_type, trailing.plan_id, trailing.trigger_price) == (
        "TRIGGER_TRAILING_STOP", plan.id, 13,
    )
    assert plan.peak_price_seen == 15
    assert sentinel.scan_all(db, cache, now=NOW + timedelta(seconds=45)) == []
    assert len(sentinel.scan_all(db, cache, now=NOW + timedelta(minutes=6))) == 1

    # Cross Shanghai midnight while still inside the cooldown window.
    before_midnight = NOW.replace(hour=15, minute=59)
    provider.quote = quote_at(13, before_midnight)
    assert len(sentinel.scan_all(db, cache, now=before_midnight)) == 1
    after_midnight = before_midnight + timedelta(minutes=2)
    provider.quote = quote_at(13, after_midnight)
    assert len(sentinel.scan_all(db, cache, now=after_midnight)) == 1


@pytest.fixture
def guardrails_api(db):
    from app.guardrails.router import router
    from app.ledger.router import router as ledger_router

    app = FastAPI()
    app.state.session_factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    app.state.market_provider = StubMarket()
    app.state.market_provider.quote = quote_at(9.5)
    app.include_router(router)
    app.include_router(ledger_router)
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("status", ["LOCKED", "ACTIVE"])
def test_lock_rejects_second_live_plan_and_revision_preserves_lifecycle(db, guardrails_api, status):
    from app.guardrails.models import PlanRevision, TradePlan

    client = guardrails_api
    fields = draft_fields(track="B")
    live = client.post("/api/plans/draft", json=fields).json()
    live_path = f"/api/plans/{live['id']}"
    locked = client.post(f"{live_path}/lock").json()
    peak = None
    if status == "ACTIVE":
        bought = client.post("/api/ledger/executions", json={
            "symbol": fields["symbol"], "side": "BUY", "price": 10, "quantity": 100,
            "executed_at": locked["locked_at"],
        })
        assert bought.json()["holding"]["plan_id"] == live["id"]
        peak = 13.25
        db.get(TradePlan, live["id"]).peak_price_seen = peak
        db.commit()

    other = client.post("/api/plans/draft", json=draft_fields(
        "000002", "B", planned_position_ratio=0.05,
    )).json()
    assert client.post(f"/api/plans/{other['id']}/lock").is_success
    replacement = {**fields, "planned_position_ratio": 0.200001, "stop_loss_price": 8.5}
    draft = client.post("/api/plans/draft", json=replacement).json()
    duplicate = client.post(f"/api/plans/{draft['id']}/lock")
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "A live Trade Plan already exists for this symbol; use revise to replace it"

    revision = {"draft_id": draft["id"], "reason": "Tighten the stop-loss"}
    rejected = client.post(f"{live_path}/revise", json=revision)
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Track B quota exceeded"
    plans = client.get("/api/plans", params={"symbol": fields["symbol"]}).json()
    assert [(row["id"], row["status"]) for row in plans] == [(live["id"], status), (draft["id"], "DRAFT")]
    assert db.get(PlanRevision, live["id"]) is None
    db.rollback()

    assert client.post("/api/plans/draft", json={
        **replacement, "id": draft["id"], "planned_position_ratio": 0.20,
    }).is_success
    response = client.post(f"{live_path}/revise", json=revision)
    assert response.status_code == 200, response.text
    promoted = response.json()
    assert (promoted["id"], promoted["status"], promoted["peak_price_seen"]) == (draft["id"], status, peak)
    assert promoted["locked_at"] >= locked["locked_at"]
    assert promoted["stop_loss_price"] == 8.5
    current, closed = client.get("/api/plans", params={"symbol": fields["symbol"]}).json()
    assert current == promoted
    assert (closed["id"], closed["status"], closed["stop_loss_price"], closed["locked_at"]) == (
        live["id"], "CLOSED", locked["stop_loss_price"], locked["locked_at"],
    )
    audit = db.get(PlanRevision, live["id"])
    assert (audit.replacement_plan_id, audit.reason) == (draft["id"], revision["reason"])


def test_revise_rejects_invalid_targets_and_drafts(guardrails_api):
    client = guardrails_api
    live = client.post("/api/plans/draft", json=draft_fields()).json()
    path = f"/api/plans/{live['id']}"
    draft = client.post("/api/plans/draft", json=draft_fields(relief_exit_ratio=None)).json()
    assert client.post(f"{path}/revise", json={"draft_id": draft["id"]}).status_code == 409
    assert client.post(f"{path}/lock").status_code == 200

    other_symbol = client.post("/api/plans/draft", json=draft_fields("000002")).json()
    other_track = client.post("/api/plans/draft", json=draft_fields(track="B")).json()
    for draft_id, code, detail in (
        (live["id"], 409, "The replacement must be a Strategy Draft"),
        (other_symbol["id"], 409, "Strategy Draft symbol does not match the live Trade Plan"),
        (other_track["id"], 409, "Use the explicit track switch to change the symbol's track"),
        (draft["id"], 422, "Two-Stage Exit relief price and ratio must both be set or both omitted"),
        (999, 404, "Trade Plan not found"),
    ):
        response = client.post(f"{path}/revise", json={"draft_id": draft_id})
        assert (response.status_code, response.json()["detail"]) == (code, detail)
    assert client.post(f"{path}/revise", json={"draft_id": 0}).status_code == 422
    assert client.post("/api/plans/999/revise", json={"draft_id": draft["id"]}).status_code == 404
    assert [row["status"] for row in client.get("/api/plans").json()] == ["LOCKED", "DRAFT", "DRAFT", "DRAFT"]


def test_draft_can_be_edited_and_deleted_but_symbol_cannot_change(guardrails_api):
    client = guardrails_api
    fields = draft_fields()
    draft = client.post("/api/plans/draft", json=fields).json()
    path = f"/api/plans/{draft['id']}"
    locked = client.post("/api/plans/draft", json=fields).json()
    assert client.post(f"/api/plans/{locked['id']}/lock").status_code == 200
    response = client.post("/api/plans/draft", json={**fields, "id": draft["id"], "symbol": "000002"})
    assert (response.status_code, response.json()["detail"]) == (409, "Strategy Draft symbol cannot be changed")
    updated = client.post("/api/plans/draft", json={**fields, "id": draft["id"], "thesis": "Revised thesis"})
    assert updated.status_code == 200
    assert (updated.json()["symbol"], updated.json()["thesis"]) == (fields["symbol"], "Revised thesis")
    assert client.delete(f"/api/plans/{locked['id']}").status_code == 409
    deleted = client.delete(path)
    assert (deleted.status_code, deleted.content) == (204, b"")
    assert client.delete(path).status_code == 404
    assert [row["id"] for row in client.get("/api/plans").json()] == [locked["id"]]


@pytest.mark.parametrize("status", ["LOCKED", "ACTIVE"])
def test_close_plan_requires_force_when_holding_would_lose_coverage(guardrails_api, status):
    client = guardrails_api
    trade = {"symbol": "000001", "side": "BUY", "price": 10, "quantity": 100}
    if status == "LOCKED":
        assert client.post("/api/ledger/executions", json=trade).is_success
    draft = client.post("/api/plans/draft", json=draft_fields()).json()
    path = f"/api/plans/{draft['id']}"
    locked = client.post(f"{path}/lock").json()
    if status == "ACTIVE":
        assert client.post("/api/ledger/executions", json={**trade, "executed_at": locked["locked_at"]}).is_success

    for suffix in ("", "?force=false"):
        blocked = client.post(f"{path}/close{suffix}")
        assert blocked.status_code == 409
        assert blocked.json()["detail"] == (
            "Open holding exists for this symbol; confirm force=true to close the live Trade Plan without coverage"
        )
    assert client.get("/api/plans").json()[0]["status"] == status
    closed = client.post(f"{path}/close?force=true")
    assert closed.status_code == 200
    assert closed.json()["status"] == "CLOSED"
    holding, = client.get("/api/ledger/summary").json()["tracks"]["A"]["holdings"]
    assert (holding["shares"], holding["needs_remedy_plan"]) == (100, True)


def test_legacy_duplicate_plans_keep_authoritative_order_and_can_be_closed(db, guardrails_api):
    from app.guardrails.models import TradePlan
    from app.guardrails.service import GuardrailService

    client = guardrails_api
    fields = draft_fields()
    active = TradePlan(status="ACTIVE", **fields)
    locked = TradePlan(status="LOCKED", **fields)
    draft = TradePlan(status="DRAFT", **fields)
    closed = TradePlan(status="CLOSED", **fields)
    expired = TradePlan(status="EXPIRED", **fields)
    db.add_all([active, locked, draft, closed, expired])
    db.commit()
    assert GuardrailService(db).live_plans(fields["symbol"]) == [active, locked]
    assert [plan["id"] for plan in client.get("/api/plans").json()] == [
        active.id, locked.id, draft.id, expired.id, closed.id,
    ]
    assert client.get("/api/guardrails/guidance/000001").json()["plan_id"] == active.id
    bought = client.post("/api/ledger/executions", json={
        "symbol": fields["symbol"], "side": "BUY", "price": 10, "quantity": 100,
    })
    assert bought.json()["holding"]["plan_id"] == active.id
    assert client.post(f"/api/plans/{locked.id}/close").status_code == 200
    assert client.post(f"/api/plans/{active.id}/close").status_code == 409


def test_settings_and_watchlist_api(guardrails_api):
    client = guardrails_api
    settings = client.get("/api/settings").json()
    assert (settings["id"], settings["total_capital"], settings["poll_interval_seconds"]) == (1, 500000, 120)
    assert client.put("/api/settings", json={"track_a_max_ratio": 1.01}).status_code == 422
    assert client.put("/api/settings", json={"track_b_max_ratio": 1.01}).status_code == 422
    independent_caps = client.put("/api/settings", json={"track_a_max_ratio": 1.0, "track_b_max_ratio": 0.5})
    assert independent_caps.status_code == 200
    assert (independent_caps.json()["track_a_max_ratio"], independent_caps.json()["track_b_max_ratio"]) == (1.0, 0.5)
    response = client.put("/api/settings", json={"track_a_max_ratio": 0.7, "poll_interval_seconds": 60})
    assert response.status_code == 200
    assert response.json()["track_a_max_ratio"] == 0.7
    assert client.get("/api/settings").json()["poll_interval_seconds"] == 60

    entry = {"symbol": "000001", "name": "Stock", "track": "B", "tags_json": ["trend"]}
    assert client.post("/api/watchlist", json=entry).json()["stage"] == "OBSERVATION"
    response = client.patch("/api/watchlist/000001", json={"stage": "READY"})
    assert (response.status_code, response.json()["tags_json"]) == (200, ["trend"])
    assert client.patch("/api/watchlist/000001", json={"track": "A"}).status_code == 409
    assert client.get("/api/watchlist", params={"track": "A"}).json() == []
    assert client.get("/api/watchlist", params={"track": "B", "stage": "READY"}).json() == [response.json()]
    assert client.delete("/api/watchlist/000001").status_code == 204
    assert client.patch("/api/watchlist/000001", json={"stage": "READY"}).status_code == 404


@pytest.mark.parametrize("status", ["LOCKED", "ACTIVE"])
def test_delete_watchlist_conflicts_with_live_plan(guardrails_api, status):
    client = guardrails_api
    fields = draft_fields()
    assert client.post("/api/watchlist", json={
        "symbol": fields["symbol"], "name": fields["name"], "track": fields["track"],
    }).status_code == 200
    draft = client.post("/api/plans/draft", json=fields).json()
    locked = client.post(f"/api/plans/{draft['id']}/lock").json()
    if status == "ACTIVE":
        bought = client.post("/api/ledger/executions", json={
            "symbol": fields["symbol"], "side": "BUY", "price": 10, "quantity": 100,
            "executed_at": locked["locked_at"],
        })
        assert bought.json()["holding"]["plan_id"] == draft["id"]
    assert client.delete("/api/watchlist/000001").status_code == 409
    assert len(client.get("/api/watchlist").json()) == 1


def test_delete_watchlist_conflicts_with_open_shares_until_position_is_flat(guardrails_api):
    client = guardrails_api
    trade = {"symbol": "000001", "quantity": 100, "price": 10}
    assert client.post("/api/ledger/executions", json={**trade, "side": "BUY"}).is_success
    assert client.post("/api/plans/000001/switch-track", json={
        "to_track": "B", "reason": "Tactical thesis",
    }).is_success
    assert client.delete("/api/watchlist/000001").status_code == 409
    assert client.post("/api/ledger/executions", json={**trade, "side": "SELL"}).is_success
    assert client.delete("/api/watchlist/000001").status_code == 204


def test_plan_signal_and_deviation_api(guardrails_api):
    client = guardrails_api
    fields = draft_fields(track="B", source="codex")
    assert client.post("/api/plans/draft", json={**fields, "status": "LOCKED"}).status_code == 422
    draft = client.post("/api/plans/draft", json=fields).json()
    plan_id = draft["id"]
    assert draft["status"] == "DRAFT"
    assert client.get("/api/guardrails/guidance/000001").status_code == 404
    locked = client.post(f"/api/plans/{plan_id}/lock")
    assert locked.json()["status"] == "LOCKED"
    assert client.put("/api/settings", json={"track_b_max_ratio": 0.1}).status_code == 409
    assert client.post("/api/plans/draft", json={**fields, "id": plan_id}).status_code == 409
    assert client.get("/api/plans", params={"status": "LOCKED"}).json() == [locked.json()]

    guidance = client.get("/api/guardrails/guidance/000001")
    assert guidance.json()["guidance_state"] == "IN_ENTRY_ZONE"
    assert client.get("/api/alerts").json() == []
    alert, = client.post("/api/alerts/scan").json()
    assert (alert["signal_type"], alert["severity"], alert["is_read"]) == ("IN_ENTRY_ZONE", "INFO", False)
    assert client.post("/api/alerts/scan").json() == []
    assert client.get("/api/alerts", params={"is_read": False}).json() == [alert]
    assert client.post(f"/api/alerts/{alert['id']}/read").json()["is_read"]
    assert client.get("/api/alerts", params={"is_read": False}).json() == []

    switch = client.post("/api/plans/000001/switch-track", json={"to_track": "A", "reason": "Research confirmed"})
    assert switch.json()["deviation_type"] == "TRACK_SWITCH"
    assert client.get("/api/deviations").json() == [switch.json()]
    assert client.post(f"/api/plans/{plan_id}/close").json()["status"] == "CLOSED"
    assert client.get("/api/guardrails/guidance/000001").status_code == 404


def test_sentinel_scheduler_uses_saved_poll_interval(db):
    from apscheduler.schedulers.background import BackgroundScheduler

    from app.guardrails.schemas import SettingsUpdate
    from app.guardrails.sentinel import configure_sentinel_scheduler
    from app.guardrails.service import GuardrailService

    service = GuardrailService(db)
    service.update_settings(SettingsUpdate(poll_interval_seconds=60))
    scheduler = BackgroundScheduler()
    job = configure_sentinel_scheduler(scheduler, sessionmaker(bind=db.get_bind()), StubMarket())
    assert job.trigger.interval == timedelta(seconds=60)
    scheduler.start(paused=True)
    try:
        service.update_settings(SettingsUpdate(poll_interval_seconds=30))
        job.func()
        assert scheduler.get_job(job.id).trigger.interval == timedelta(seconds=30)
    finally:
        scheduler.shutdown()
