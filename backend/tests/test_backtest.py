from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.backtest.engine import run_single_stock_backtest
from app.backtest.schemas import BacktestRequest
from app.db.base import Base, make_engine
from app.guardrails.models import TradePlan
from app.providers.base import DailyBar, MarketDataProvider


FIRST_DAY = date(2025, 1, 6)


def daily_bar(day, close, *, symbol="000001", open_price=None, high=None, low=None, volume=1000):
    return DailyBar(
        symbol=symbol,
        trade_date=FIRST_DAY + timedelta(days=day),
        open=close if open_price is None else open_price,
        high=close if high is None else high,
        low=close if low is None else low,
        close=close,
        volume=volume,
        source="stub",
    )


def request_for(bars, *, entry_rules=None, rules=None, **options):
    return BacktestRequest(
        symbol=bars[0].symbol,
        start_date=bars[0].trade_date,
        end_date=bars[-1].trade_date,
        rule_spec={
            "entry_rules": entry_rules if entry_rules is not None else [
                {"type": "price_in_range", "min_price": 10, "max_price": 10},
            ],
            **(rules or {}),
        },
        **options,
    )


def test_stop_loss_signal_on_buy_day_cannot_sell_until_next_trading_day():
    bars = [daily_bar(0, 10), daily_bar(1, 9.6, open_price=10, high=10), daily_bar(4, 9.7)]
    request = request_for(bars, rules={"stop_loss": {"type": "fixed_price", "price": 9.8}})

    _, equity, trades = run_single_stock_backtest(bars, request)

    assert [(trade.side, trade.trade_date, trade.price) for trade in trades] == [
        ("BUY", bars[1].trade_date, 10),
        ("SELL", bars[2].trade_date, 9.7),
    ]
    assert equity[1].shares == trades[0].shares
    assert equity[2].shares == 0


@pytest.mark.parametrize(
    ("symbol", "is_st", "limit_close"),
    [
        ("000001", False, 10.98),
        ("300001", False, 12),
        ("301001", False, 12),
        ("688001", False, 12),
        ("689001", False, 12),
        ("830001", False, 13),
        ("430001", False, 13),
        ("920001", False, 13),
        ("300001", True, 10.5),
    ],
)
def test_one_word_limit_up_blocks_buy_on_each_board(symbol, is_st, limit_close):
    bars = [daily_bar(day, close, symbol=symbol) for day, close in enumerate((10, limit_close, 10.7))]

    _, _, trades = run_single_stock_backtest(bars, request_for(bars), is_st=is_st)

    assert trades == []


def test_gapped_limit_up_with_an_intraday_range_can_fill_a_buy():
    bars = [daily_bar(0, 10), daily_bar(1, 11, low=10.8)]

    _, _, trades = run_single_stock_backtest(bars, request_for(bars))

    assert [(trade.side, trade.price) for trade in trades] == [("BUY", 11)]


def test_one_word_limit_down_defers_exit_even_if_stop_loss_no_longer_triggers():
    bars = [
        daily_bar(0, 10),
        daily_bar(1, 9.8, open_price=10, high=10),
        daily_bar(2, 8.82),
        daily_bar(3, 7.94),
        daily_bar(4, 10.1, open_price=8.5, high=10.1, low=8.5),
    ]
    request = request_for(bars, rules={"stop_loss": {"type": "fixed_price", "price": 9.8}})

    _, equity, trades = run_single_stock_backtest(bars, request)

    assert [(trade.side, trade.trade_date, trade.price) for trade in trades] == [
        ("BUY", bars[1].trade_date, 10),
        ("SELL", bars[4].trade_date, 8.5),
    ]
    assert [point.shares for point in equity[1:4]] == [trades[0].shares] * 3


def test_minimum_commission_transfer_fee_and_sell_only_stamp_duty():
    bars = [daily_bar(0, 10), daily_bar(1, 9.7, open_price=10, high=10), daily_bar(2, 9.6)]
    request = request_for(
        bars, initial_capital=2000, rules={"stop_loss": {"type": "fixed_price", "price": 9.8}},
    )

    metrics, equity, trades = run_single_stock_backtest(bars, request)

    buy, sell = trades
    assert buy.shares == sell.shares == 100  # Two lots would leave no cash for fees.
    assert buy.fees == pytest.approx(5.01)
    assert sell.fees == pytest.approx(5.4896)
    assert sell.pnl == pytest.approx(-50.4996)
    assert metrics.total_fees == pytest.approx(10.4996)
    assert equity[-1].equity == pytest.approx(1949.5004)


def test_two_stage_exit_reduces_once_then_trailing_drawdown_exits_core():
    bars = [
        daily_bar(0, 10),
        daily_bar(1, 10.4, open_price=10, high=10.6, low=10),
        daily_bar(2, 11, high=11.4),
        daily_bar(3, 11.2, high=11.8),
        daily_bar(4, 12),
        daily_bar(5, 10.9, high=11.6),
        daily_bar(6, 10.6),
    ]
    request = request_for(bars, initial_capital=11_000, rules={
        "relief_exit": {"target_pct_above_entry": 10},
        "core_exit": {"type": "trailing_drawdown_pct", "pct": 8},
    })

    _, equity, trades = run_single_stock_backtest(bars, request)

    assert [(trade.reason, trade.trade_date, trade.shares) for trade in trades] == [
        ("entry", bars[1].trade_date, 1000),
        ("relief_exit", bars[3].trade_date, 200),
        ("core_exit", bars[6].trade_date, 800),
    ]
    assert [point.shares for point in equity[3:]] == [800, 800, 800, 0]


def test_pending_relief_on_one_word_limit_down_can_become_a_full_stop_loss():
    bars = [
        daily_bar(0, 10),
        daily_bar(1, 10.2, open_price=10, high=10.2, low=10),
        daily_bar(2, 11),
        daily_bar(3, 9.9),
        daily_bar(4, 9.8),
    ]
    request = request_for(bars, initial_capital=11_000, rules={
        "stop_loss": {"type": "fixed_price", "price": 10},
        "relief_exit": {"target_price": 11},
    })
    _, _, trades = run_single_stock_backtest(bars, request)

    assert [(trade.reason, trade.trade_date, trade.shares) for trade in trades] == [
        ("entry", bars[1].trade_date, 1000),
        ("stop_loss", bars[4].trade_date, 1000),
    ]


@pytest.mark.parametrize(("entry", "trigger_bar"), [
    ({"type": "close_gt_ma", "period": 2}, daily_bar(2, 10.5)),
    ({"type": "close_lt_ma", "period": 2}, daily_bar(2, 9.5)),
    ({"type": "ma_cross_above", "fast_period": 1, "slow_period": 2}, daily_bar(2, 10.5)),
    ({"type": "volume_gt_ma_vol", "period": 2, "multiplier": 1.5}, daily_bar(2, 10, volume=4000)),
    ({"type": "no_new_low", "period": 2}, daily_bar(2, 10)),
    ({"type": "drawdown_from_high", "period": 2, "pct": 8}, daily_bar(2, 10, high=11)),
])
def test_entry_conditions_compose_with_price_range(entry, trigger_bar):
    bars = [daily_bar(0, 10), daily_bar(1, 10), trigger_bar, daily_bar(3, 10)]
    range_rule = {"type": "price_in_range", "min_price": 9.5, "max_price": 10.5}

    _, _, trades = run_single_stock_backtest(bars, request_for(bars, entry_rules=[entry, range_rule]))

    assert [(trade.side, trade.trade_date) for trade in trades] == [("BUY", bars[3].trade_date)]
    range_rule = {"type": "price_in_range", "min_price": 9, "max_price": 9}
    _, _, trades = run_single_stock_backtest(bars, request_for(bars, entry_rules=[entry, range_rule]))
    assert trades == []


@pytest.mark.parametrize(("rule_name", "rule"), [
    ("stop_loss", {"type": "pct_below_entry", "pct": 5}),
    ("stop_loss", {"type": "close_lt_ma", "period": 2}),
    ("core_exit", {"type": "close_lt_ma", "period": 2}),
])
def test_percentage_and_moving_average_exit_rules(rule_name, rule):
    bars = [daily_bar(0, 10), daily_bar(1, 9.5, open_price=10, high=10), daily_bar(2, 9.4)]

    _, _, trades = run_single_stock_backtest(bars, request_for(bars, rules={rule_name: rule}))

    assert trades[-1].reason == rule_name
    assert trades[-1].trade_date == bars[2].trade_date


def test_flat_prices_do_not_break_the_moving_average():
    bars = [daily_bar(day, 0.1) for day in range(4)]
    request = request_for(bars, entry_rules=[{"type": "close_lt_ma", "period": 3}])

    _, _, trades = run_single_stock_backtest(bars, request)

    assert trades == []


def test_benchmark_and_strategy_metrics_use_the_same_inclusive_window():
    window = [daily_bar(0, 10), daily_bar(1, 9.7, open_price=10, high=10), daily_bar(365, 9.6)]
    request = request_for(
        window, initial_capital=2000, rules={"stop_loss": {"type": "fixed_price", "price": 9.8}},
    )
    bars = [daily_bar(-1, 7), *window, daily_bar(366, 12)]

    metrics, equity, _ = run_single_stock_backtest(bars, request)

    assert [point.trade_date for point in equity] == [bar.trade_date for bar in window]
    assert metrics.benchmark_return_pct == pytest.approx(-4)
    assert metrics.total_return_pct == pytest.approx(-2.52498)
    assert metrics.annualized_return_pct == pytest.approx(-2.52498)
    assert metrics.max_drawdown_pct == pytest.approx(2.52498)
    assert metrics.trade_count == 1
    assert metrics.win_rate_pct == metrics.profit_factor == 0
    assert metrics.avg_hold_days == 364


def test_open_position_is_marked_to_market_at_window_end():
    bars = [daily_bar(0, 10), daily_bar(1, 10.5, open_price=10, high=10.5, low=10)]

    metrics, equity, trades = run_single_stock_backtest(bars, request_for(bars, initial_capital=1500))

    assert [trade.side for trade in trades] == ["BUY"]
    assert equity[-1].equity == pytest.approx(1544.99)
    assert metrics.trade_count == 0
    assert metrics.profit_factor is None
    assert metrics.benchmark_return_pct == pytest.approx(5)


class StubMarketDataProvider(MarketDataProvider):
    def get_bars(self, symbol, days):
        bars = [daily_bar(day, close, symbol=symbol) for day, close in [
            (-1, 20), (0, 10), (1, 10.5), (2, 11), (3, 15),
        ]]
        return bars[-days:]

    def get_quote(self, symbol):
        raise NotImplementedError

    def get_financials(self, symbol):
        raise NotImplementedError

    def get_overview(self):
        raise NotImplementedError

    def get_global(self):
        raise NotImplementedError

    def get_news(self, symbol, limit):
        raise NotImplementedError


@pytest.fixture
def backtest_api(tmp_path):
    from app.backtest.router import router

    url = URL.create("sqlite", database=str(tmp_path / "backtest.db"))
    engine = make_engine(url.render_as_string())
    app = FastAPI()
    app.state.session_factory = sessionmaker(bind=engine)
    app.state.market_provider = StubMarketDataProvider()
    app.include_router(router)
    try:
        Base.metadata.create_all(engine)
        with app.state.session_factory.begin() as session:
            session.add(TradePlan(
                id=7, symbol="000001", name="Test Stock", track="A",
                planned_position_ratio=0.1, first_tranche_ratio=0.1,
            ))
        with TestClient(app) as client:
            yield client
    finally:
        engine.dispose()


def test_router_runs_persists_lists_and_retrieves_single_stock_backtests(backtest_api):
    client = backtest_api
    bars = [daily_bar(0, 10), daily_bar(2, 11)]
    request = request_for(bars, plan_id=7, strategy_name="Entry Zone")

    response = client.post("/api/backtests/run", json=request.model_dump(mode="json"))

    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["strategy_name"] == "Entry Zone"
    assert saved["plan_id"] == 7
    assert saved["metrics"]["benchmark_return_pct"] == pytest.approx(10)
    assert [point["trade_date"] for point in saved["equity_curve"]] == [
        (FIRST_DAY + timedelta(days=day)).isoformat() for day in range(3)
    ]
    assert saved["trades"][0]["side"] == "BUY"
    assert client.get(f"/api/backtests/{saved['id']}").json() == saved

    other_request = request_for([bar.model_copy(update={"symbol": "600001"}) for bar in bars])
    other = client.post("/api/backtests/run", json=other_request.model_dump(mode="json")).json()
    assert other["plan_id"] is None
    assert client.get("/api/backtests/").json() == [other, saved]
    assert client.get("/api/backtests/", params={"limit": 1}).json() == [other]
    assert client.get("/api/backtests/", params={"symbol": "000001", "plan_id": 7}).json() == [saved]
    assert client.get("/api/backtests/", params={"symbol": "600001", "plan_id": 7}).json() == []
    assert client.get("/api/backtests/9999").status_code == 404


def test_router_rejects_invalid_rules_and_an_empty_bar_window(backtest_api):
    client = backtest_api
    bars = [daily_bar(0, 10), daily_bar(2, 11)]
    invalid = request_for(bars).model_dump(mode="json")
    invalid["rule_spec"]["entry_rules"] = [{"type": "close_gt_ma"}]
    assert client.post("/api/backtests/run", json=invalid).status_code == 422

    empty = request_for([daily_bar(10, 10), daily_bar(11, 10)]).model_dump(mode="json")
    response = client.post("/api/backtests/run", json=empty)
    assert response.status_code == 422
    assert response.json()["detail"] == "No daily bars in the requested date range"
    assert client.get("/api/backtests/").json() == []


@pytest.mark.parametrize(("symbol", "plan_id", "detail"), [
    ("000001", 9999, "Trade plan not found"),
    ("000001", 2**63, "Trade plan not found"),
    ("600001", 7, "Trade plan symbol does not match the backtest symbol"),
])
def test_run_rejects_invalid_trade_plan(backtest_api, symbol, plan_id, detail):
    request = request_for([daily_bar(0, 10, symbol=symbol), daily_bar(2, 11, symbol=symbol)], plan_id=plan_id)
    response = backtest_api.post("/api/backtests/run", json=request.model_dump(mode="json"))
    assert response.status_code == 422
    assert response.json()["detail"] == detail
    assert backtest_api.get("/api/backtests/").json() == []


@pytest.mark.parametrize(("limit", "status"), [(0, 422), (1, 200), (100, 200), (101, 422)])
def test_list_backtests_limit_bounds(backtest_api, limit, status):
    assert backtest_api.get("/api/backtests/", params={"limit": limit}).status_code == status


def save_run(client, symbol="000001"):
    request = request_for([daily_bar(0, 10, symbol=symbol), daily_bar(2, 11, symbol=symbol)])
    response = client.post("/api/backtests/run", json=request.model_dump(mode="json"))
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_delete_backtest_removes_only_the_requested_run_and_returns_404_on_retry(backtest_api):
    client = backtest_api
    run_id = save_run(client)
    retained_id = save_run(client)
    route = f"/api/backtests/{run_id}"

    response = client.delete(route)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(route).status_code == 404
    assert client.delete(route).status_code == 404
    assert client.delete(f"/api/backtests/{2**63}").status_code == 404
    assert client.get(f"/api/backtests/{retained_id}").status_code == 200


def test_batch_delete_removes_requested_runs_and_counts_duplicate_ids_once(backtest_api):
    client = backtest_api
    first_id, second_id = save_run(client), save_run(client)
    same_symbol_id = save_run(client)
    other_symbol_id = save_run(client, "600001")

    response = client.post("/api/backtests/batch-delete", json={"symbol": "000001", "ids": [first_id, second_id, first_id]})

    assert response.status_code == 200
    assert response.json() == {"deleted_count": 2}
    assert {run["id"] for run in client.get("/api/backtests/").json()} == {same_symbol_id, other_symbol_id}


@pytest.mark.parametrize(("invalid_id", "status"), [(9999, 404), (2**63, 404), (None, 409)])
def test_batch_delete_rolls_back_when_any_run_is_missing_or_for_another_symbol(backtest_api, invalid_id, status):
    client = backtest_api
    first_id, second_id = save_run(client), save_run(client)
    other_id = save_run(client, "600001")
    if invalid_id is None:
        invalid_id = other_id

    response = client.post("/api/backtests/batch-delete", json={"symbol": "000001", "ids": [first_id, invalid_id, second_id]})

    assert response.status_code == status
    assert {run["id"] for run in client.get("/api/backtests/").json()} == {first_id, second_id, other_id}


@pytest.mark.parametrize("ids", [[], [1, 0], [-1], [True], [1] * 201])
def test_batch_delete_rejects_invalid_id_lists(backtest_api, ids):
    response = backtest_api.post("/api/backtests/batch-delete", json={"symbol": "000001", "ids": ids})
    assert response.status_code == 422


def test_patch_backtest_updates_pin_and_note_and_lists_pinned_runs_first(backtest_api):
    client = backtest_api
    first_id, second_id, newest_id = (save_run(client) for _ in range(3))
    first_route = f"/api/backtests/{first_id}"
    saved = client.get(first_route).json()
    assert (saved["is_pinned"], saved["note"]) == (False, "")

    expected = {**saved, "is_pinned": True, "note": "Keep for comparison"}
    updated = client.patch(first_route, json={"is_pinned": True, "note": expected["note"]})
    assert updated.status_code == 200, updated.text
    assert updated.json() == expected
    assert client.get(first_route).json() == expected
    assert client.patch(f"/api/backtests/{second_id}", json={"is_pinned": True}).status_code == 200
    assert [run["id"] for run in client.get("/api/backtests/").json()] == [second_id, first_id, newest_id]

    assert client.patch(first_route, json={"note": ""}).json() == {**expected, "note": ""}
    assert client.patch(first_route, json={"is_pinned": False}).json() == saved
    assert client.patch(first_route, json={"is_pinned": None, "note": None}).json() == saved
    assert client.patch(first_route, json={"note": "x" * 201}).status_code == 422
    assert client.patch(first_route, json={"strategy_name": "Invalid update"}).status_code == 422
    assert client.patch("/api/backtests/9999", json={"note": "Missing run"}).status_code == 404


def test_prune_previews_then_deletes_only_older_unpinned_runs(backtest_api):
    client = backtest_api
    first_id, second_id, pinned_id, kept_id = (save_run(client) for _ in range(4))
    other_id = save_run(client, "600001")
    assert client.patch(f"/api/backtests/{pinned_id}", json={"is_pinned": True}).status_code == 200
    with client.app.state.session_factory.begin() as session:
        # Equal timestamps exercise the ID tie-breaker for both retention and candidate order.
        session.connection().exec_driver_sql("UPDATE backtest_runs SET created_at = '2026-01-01 00:00:00'")

    payload = {"symbol": "000001", "keep_latest": 1}
    expected = {
        "candidate_count": 2, "deleted_count": 0, "skipped_pinned_count": 1,
        "candidate_ids": [second_id, first_id],
    }
    preview = client.post("/api/backtests/prune", json=payload)
    assert preview.status_code == 200, preview.text
    assert preview.json() == expected
    assert {run["id"] for run in client.get("/api/backtests/").json()} == {
        first_id, second_id, pinned_id, kept_id, other_id,
    }

    prune = client.post("/api/backtests/prune", json={**payload, "dry_run": False})
    assert prune.status_code == 200, prune.text
    assert prune.json() == {**expected, "deleted_count": 2}
    assert {run["id"] for run in client.get("/api/backtests/").json()} == {pinned_id, kept_id, other_id}

    retry = client.post("/api/backtests/prune", json={**payload, "dry_run": False})
    assert retry.json() == {
        "candidate_count": 0, "deleted_count": 0, "skipped_pinned_count": 1, "candidate_ids": [],
    }
    prune_all = client.post("/api/backtests/prune", json={**payload, "keep_latest": 0, "dry_run": False})
    assert prune_all.json() == {
        "candidate_count": 1, "deleted_count": 1, "skipped_pinned_count": 1, "candidate_ids": [kept_id],
    }
    assert {run["id"] for run in client.get("/api/backtests/").json()} == {pinned_id, other_id}


@pytest.mark.parametrize("fields", [{"keep_latest": -1}, {"keep_latest": 101}, {"unknown": True}])
def test_prune_validates_request(backtest_api, fields):
    response = backtest_api.post("/api/backtests/prune", json={"symbol": "000001", **fields})
    assert response.status_code == 422


def test_init_db_migrates_legacy_backtest_runs_and_preserves_metadata_on_retry(backtest_api):
    from app.db.init_db import init_db

    client = backtest_api
    run_id = save_run(client)
    route = f"/api/backtests/{run_id}"
    saved = client.get(route).json()
    engine = client.app.state.session_factory.kw["bind"]
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE backtest_runs DROP COLUMN is_pinned")
        connection.exec_driver_sql("ALTER TABLE backtest_runs DROP COLUMN note")

    init_db(engine)
    assert client.get(route).json() == {**saved, "is_pinned": False, "note": ""}
    expected = {**saved, "is_pinned": True, "note": "Migrated run"}
    assert client.patch(route, json={"is_pinned": True, "note": "Migrated run"}).json() == expected
    init_db(engine)
    assert client.get(route).json() == expected
