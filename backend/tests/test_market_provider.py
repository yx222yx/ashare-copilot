from collections import Counter
from datetime import UTC, date, datetime, timedelta
from time import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, inspect, update
from sqlalchemy.engine import URL

from app.db.base import make_engine
from app.main import create_app
from app.providers import market_provider, models
from app.providers.base import (
    DailyBar, FinancialSummary, GlobalMarket, MarketBreadth, MarketDataProvider,
    MarketInstrument, MarketOverview, NewsItem, SectorConstituent, SectorDetail, SectorFlow, StockQuote, UpstreamError,
)

NOW = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
SYMBOL = "000001"
EXTENDED_QUOTE = {
    "open": 12.09, "high": 12.20, "low": 11.92, "amount": 1_849_950_000,
    "turnover_rate": 0.79, "volume_ratio": 1.07, "amplitude": 2.31, "pe": 5.44, "pb": 0.50,
    "float_market_cap": 236_555_000_000, "total_market_cap": 236_558_000_000,
    "limit_up": 13.31, "limit_down": 10.89,
}


class StubMarketDataProvider(MarketDataProvider):
    def __init__(self):
        self.calls = Counter()
        self.offline = False
        self.bars_requests = []
        self.index_requests = []
        self.sector_requests = []
        self.detail_requests = []
        self.news_requests = []

    def _next(self, name):
        self.calls[name] += 1
        if self.offline:
            raise UpstreamError("simulated outage")
        return self.calls[name]

    def get_bars(self, symbol, days, adj="raw"):
        self.bars_requests.append((symbol, days, adj))
        return self._bars(symbol, days, self._next("bars"))

    def get_index_bars(self, index_code, days):
        self.index_requests.append((index_code, days))
        return self._bars(index_code, days, self._next("index_bars"))

    @staticmethod
    def _bars(symbol, days, price):
        return [
            DailyBar(
                symbol=symbol, trade_date=NOW.date() - timedelta(days=age),
                open=price, high=price, low=price, close=price, volume=100, source="stub",
            )
            for age in range(days - 1, -1, -1)
        ]

    def get_sectors(self, kind, limit=30):
        self.sector_requests.append((kind, limit))
        version = self._next("sectors")
        return [SectorFlow(name=f"Sector {i}", code=f"sector_{i}", kind=kind, net_inflow=version) for i in range(limit)]

    def get_sector_detail(self, code, kind, name="", limit=30, order="desc"):
        self.detail_requests.append((code, kind, limit, order))
        version = self._next("sector_detail")
        return SectorDetail(code=code, kind=kind, name=name or code, as_of=NOW, source="stub", constituents=[
            SectorConstituent(symbol=f"{i:06}", name=f"Stock {i}", price=version, source="stub") for i in range(limit)
        ])

    def get_quote(self, symbol):
        return StockQuote(
            symbol=symbol, name="Test Stock", price=self._next("quote"), as_of=NOW, source="stub",
        )

    def get_financials(self, symbol):
        return [
            FinancialSummary(
                symbol=symbol, report_date=date(2026, 9, 30), eps=self._next("financials"), source="stub",
            )
        ]

    def get_overview(self):
        price = self._next("overview")
        return MarketOverview(
            as_of=NOW,
            indices=[MarketInstrument(symbol="sh000001", name="Shanghai", category="index", price=price, source="stub")],
            breadth=MarketBreadth(advancing=20, declining=10, unchanged=3),
            sector_flows=[SectorFlow(name="Energy", kind="industry", net_inflow=300)],
            source="stub",
        )

    def get_global(self):
        price = self._next("global")
        return GlobalMarket(as_of=NOW, instruments=[
            MarketInstrument(symbol="SPX", name="S&P 500", category="index", price=price, source="stub"),
            MarketInstrument(symbol="USDCNH", name="USD/CNH", category="fx", price=7, source="stub"),
            MarketInstrument(symbol="GC", name="Gold", category="commodity", price=3000, source="stub"),
        ])

    def get_news(self, symbol, limit):
        self.news_requests.append((symbol, limit))
        version = self._next("news")
        return [
            NewsItem(title=f"{version} News {index}", published_at=NOW - timedelta(minutes=index),
                     symbol=symbol, source="stub")
            for index in range(limit)
        ]


@pytest.fixture
def market_api(tmp_path):
    database = tmp_path / "nested" / "market.db"
    engine = make_engine(URL.create("sqlite", database=str(database)).render_as_string())
    provider = StubMarketDataProvider()
    try:
        with TestClient(create_app(provider=provider, bind=engine)) as client:
            yield client, provider, engine
    finally:
        engine.dispose()


def test_health_startup_and_cors(market_api):
    client, provider, engine = market_api
    assert client.get("/api/health").json() == {"status": "ok"}
    assert {
        "stock_daily_bars", "stock_financials", "market_snapshots",
        "global_market_snapshots", "news_events", "stock_quotes",
        "sector_rank_snapshots", "sector_detail_snapshots",
    }.issubset(set(inspect(engine).get_table_names()))
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
    for host in ("localhost", "127.0.0.1"):
        origin = f"http://{host}:5173"
        response = client.get("/api/health", headers={"Origin": origin})
        assert response.headers["access-control-allow-origin"] == origin
    assert not provider.calls


@pytest.mark.parametrize(("route", "operation", "params"), [
    ("/api/market/overview", "overview", {}),
    ("/api/market/global", "global", {}),
    ("/api/market/news", "news", {"limit": 3}),
    ("/api/market/news", "news", {"symbol": SYMBOL, "limit": 3}),
    ("/api/market/indices/sh000001/bars", "index_bars", {"days": 3}),
    ("/api/market/sectors", "sectors", {"kind": "concept", "limit": 3}),
    ("/api/market/sectors/sector_0/constituents", "sector_detail", {"limit": 3}),
    (f"/api/stocks/{SYMBOL}/bars", "bars", {"days": 3}),
    (f"/api/stocks/{SYMBOL}/quote", "quote", {}),
    (f"/api/stocks/{SYMBOL}/financials", "financials", {}),
])
def test_cache_hit_refresh_and_stale_across_routes(market_api, route, operation, params):
    client, provider, _ = market_api
    first = client.get(route, params=params, headers={"Origin": "http://localhost:5173"})
    assert first.status_code == 200
    assert first.headers["X-Market-Cache"] == "MISS"
    assert first.headers["access-control-expose-headers"] == "X-Market-Cache"
    assert provider.calls[operation] == 1

    hit = client.get(route, params=params)
    assert hit.headers["X-Market-Cache"] == "HIT"
    assert hit.json() == first.json()
    assert provider.calls[operation] == 1

    refresh_params = {**params, "refresh": "true"}
    refreshed = client.get(route, params=refresh_params)
    assert refreshed.headers["X-Market-Cache"] == "MISS"
    assert refreshed.json() != first.json()
    assert provider.calls[operation] == 2

    provider.offline = True
    stale = client.get(route, params=refresh_params)
    assert stale.status_code == 200
    assert stale.headers["X-Market-Cache"] == "STALE"
    assert stale.json() == refreshed.json()
    assert provider.calls[operation] == 3


def test_expired_cache_retries_then_serves_stale(market_api):
    client, provider, engine = market_api
    route = f"/api/stocks/{SYMBOL}/quote"
    first = client.get(route).json()
    with engine.begin() as connection:
        connection.execute(update(models.CachedStockQuote).values(fetched_at=0))
    provider.offline = True
    result = client.get(route)
    assert result.headers["X-Market-Cache"] == "STALE"
    assert result.json() == first


def test_coverage_and_scope(market_api):
    client, provider, _ = market_api
    bars = f"/api/stocks/{SYMBOL}/bars"
    first_bars = client.get(bars).json()
    assert len(first_bars) == 120
    assert client.get(bars, params={"days": 2}).json() == first_bars[-2:]
    assert len(client.get(bars, params={"days": 150}).json()) == 150
    client.get(bars, params={"days": 2, "refresh": "true"})
    assert provider.bars_requests == [(SYMBOL, 120, "raw"), (SYMBOL, 150, "raw"), (SYMBOL, 150, "raw")]

    news = "/api/market/news"
    assert len(client.get(news).json()) == 30
    assert client.get(news, params={"symbol": "", "limit": 2}).headers["X-Market-Cache"] == "HIT"
    company = client.get(news, params={"symbol": SYMBOL, "limit": 2}).json()
    assert [item["symbol"] for item in company] == [SYMBOL, SYMBOL]
    assert provider.news_requests == [(None, 30), (SYMBOL, 2)]


def test_stock_bars_route_isolates_price_adjustment_cache(market_api):
    client, provider, engine = market_api
    route = f"/api/stocks/{SYMBOL}/bars"

    raw = client.get(route, params={"days": 2})
    adjusted = client.get(route, params={"days": 2, "adj": "qfq"})
    assert raw.headers["X-Market-Cache"] == adjusted.headers["X-Market-Cache"] == "MISS"
    assert [(bar["symbol"], bar["close"]) for bar in raw.json()] == [(SYMBOL, 1)] * 2
    assert [(bar["symbol"], bar["close"]) for bar in adjusted.json()] == [(SYMBOL, 2)] * 2

    refreshed = client.get(route, params={"days": 2, "adj": "qfq", "refresh": True})
    assert refreshed.headers["X-Market-Cache"] == "MISS"
    assert [bar["close"] for bar in refreshed.json()] == [3, 3]

    for adj, expected in [("raw", raw), ("qfq", refreshed)]:
        cached = client.get(route, params={"days": 2, "adj": adj})
        assert cached.headers["X-Market-Cache"] == "HIT"
        assert cached.json() == expected.json()

    with engine.connect() as connection:
        rows = connection.execute(models.StockDailyBar.__table__.select())
        assert {row.scope: row.payload for row in rows} == {SYMBOL: raw.json(), f"{SYMBOL}:qfq": refreshed.json()}
    assert provider.bars_requests == [(SYMBOL, 2, "raw"), (SYMBOL, 2, "qfq"), (SYMBOL, 2, "qfq")]
    assert client.get(route, params={"adj": "hfq"}).status_code == 422


def test_index_bars_cache_slices_latest_and_isolates_index_and_stock_scopes(market_api):
    client, provider, engine = market_api
    route = "/api/market/indices/sz000001/bars"
    bars = client.get(route).json()
    assert len(bars) == 120
    assert client.get(route, params={"days": 2}).json() == bars[-2:]
    assert len(client.get(route, params={"days": 150}).json()) == 150
    assert client.get(route, params={"days": 2, "refresh": True}).headers["X-Market-Cache"] == "MISS"
    assert provider.index_requests == [("sz000001", 120), ("sz000001", 150), ("sz000001", 150)]
    assert client.get(f"/api/stocks/{SYMBOL}/bars", params={"days": 2}).headers["X-Market-Cache"] == "MISS"
    with engine.connect() as connection:
        assert set(connection.execute(models.StockDailyBar.__table__.select()).scalars()) == {"idx:sz000001", SYMBOL}


def test_sector_rank_cache_limits_by_coverage_and_kind(market_api):
    client, provider, _ = market_api
    route = "/api/market/sectors"
    rows = client.get(route).json()
    assert len(rows) == 30
    assert client.get(route, params={"limit": 2}).json() == rows[:2]
    assert len(client.get(route, params={"limit": 50}).json()) == 50
    assert client.get(route, params={"limit": 2, "refresh": True}).headers["X-Market-Cache"] == "MISS"
    assert client.get(route, params={"kind": "concept", "limit": 2}).json()[0]["kind"] == "concept"
    assert provider.sector_requests == [("industry", 30), ("industry", 50), ("industry", 50), ("concept", 2)]


def test_sector_detail_cache_slices_and_isolates_kind_code_and_order(market_api):
    client, provider, _ = market_api
    route = "/api/market/sectors/sector_0/constituents"
    first = client.get(route).json()
    assert len(first["constituents"]) == 30
    hit = client.get(route, params={"limit": 2, "name": "Energy"})
    assert hit.headers["X-Market-Cache"] == "HIT"
    assert hit.json()["name"] == "Energy"
    assert hit.json()["constituents"] == first["constituents"][:2]
    assert len(client.get(route, params={"limit": 50}).json()["constituents"]) == 50
    refreshed = client.get(route, params={"limit": 2, "refresh": True})
    assert refreshed.headers["X-Market-Cache"] == "MISS"
    assert len(refreshed.json()["constituents"]) == 2
    assert client.get(route, params={"kind": "concept", "limit": 2}).json()["kind"] == "concept"
    assert client.get(route.replace("sector_0", "sector_1"), params={"limit": 2}).json()["code"] == "sector_1"
    params = {"order": "asc", "limit": 2}
    decliners = client.get(route, params=params)
    assert decliners.headers["X-Market-Cache"] == "MISS"
    assert client.get(route, params=params).json() == decliners.json()
    assert client.get(route, params={"order": "desc", "limit": 2}).json() == refreshed.json()
    assert client.get(route, params={"order": "unknown"}).status_code == 422
    assert provider.detail_requests == [
        ("sector_0", "industry", 30, "desc"), ("sector_0", "industry", 50, "desc"),
        ("sector_0", "industry", 50, "desc"), ("sector_0", "concept", 2, "desc"),
        ("sector_1", "industry", 2, "desc"), ("sector_0", "industry", 2, "asc"),
    ]


@pytest.mark.parametrize(("route", "table", "ttl"), [
    ("/api/market/indices/sh000001/bars?days=2", models.StockDailyBar, 4 * 60 * 60),
    ("/api/market/sectors?limit=2", models.SectorRankSnapshot, 2 * 60),
    ("/api/market/sectors/sector_0/constituents?limit=2", models.SectorDetailSnapshot, 2 * 60),
])
def test_market_browsing_cache_expires_at_expected_ttl(market_api, monkeypatch, route, table, ttl):
    from app.providers import cache_service

    client, provider, engine = market_api
    now = NOW.timestamp()
    monkeypatch.setattr(cache_service, "time", lambda: now)
    first = client.get(route)
    with engine.connect() as connection:
        assert connection.execute(table.__table__.select()).one().fetched_at == now
    now += ttl - 1
    assert client.get(route).headers["X-Market-Cache"] == "HIT"
    now += 1
    provider.offline = True
    stale = client.get(route)
    assert stale.headers["X-Market-Cache"] == "STALE"
    assert stale.json() == first.json()


@pytest.mark.parametrize("route", [
    "/api/market/indices/bj000001/bars", "/api/market/indices/sh00001/bars",
    "/api/market/indices/sh000001/bars?days=0", "/api/market/indices/sh000001/bars?days=1001",
    "/api/market/sectors?kind=theme", "/api/market/sectors?limit=0", "/api/market/sectors?limit=101",
    "/api/market/sectors/sector-1/constituents", "/api/market/sectors/sector_1/constituents?limit=101",
])
def test_new_market_routes_validate_paths_and_parameters(market_api, route):
    client, provider, _ = market_api
    assert client.get(route).status_code == 422
    assert not provider.calls


def test_cold_failure_and_input_validation(market_api):
    client, provider, _ = market_api
    provider.offline = True
    assert client.get("/api/market/global").status_code == 503
    assert client.get("/api/market/news?limit=0").status_code == 422
    assert client.get("/api/market/news?symbol=wrong").status_code == 422
    assert client.get("/api/stocks/invalid/bars").status_code == 422
    assert client.get(f"/api/stocks/{SYMBOL}/bars?days=1001").status_code == 422
    assert provider.calls == {"global": 1}


@pytest.mark.parametrize("route", [
    "/api/market/indices/sh000001/bars", "/api/market/sectors", "/api/market/sectors/sector_1/constituents",
])
def test_market_browsing_cold_upstream_error_returns_503(market_api, route):
    client, provider, _ = market_api
    provider.offline = True
    assert client.get(route).status_code == 503


@pytest.mark.parametrize(("symbol", "code", "volume"), [
    ("000001", "sz000001", 153_325_500),
    ("688981", "sh688981", 1_533_255),
])
def test_http_adapter_retries_transient_error_and_normalizes_quote(monkeypatch, symbol, code, volume):
    statuses = iter([503, 429, 200])
    sleeps = []
    monkeypatch.setattr(market_provider, "sleep", sleeps.append)
    fields = [""] * 33
    fields[1], fields[3], fields[4], fields[6] = "Test Stock", "12.19", "12.10", "1533255"
    fields[30], fields[32] = "20261204161500", "0.74"

    def handle(request):
        assert request.url.host == "qt.gtimg.cn"
        status = next(statuses)
        return httpx.Response(status, text=f'v_{code}="{"~".join(fields)}";')

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        quote = market_provider.PublicHttpMarketDataProvider(client).get_quote(symbol)
    assert quote.price == 12.19
    assert quote.volume == volume
    assert quote.as_of.astimezone(UTC).hour == 8
    assert sleeps == [0.25, 0.5]


def tencent_quote_response(row_length=50, unavailable=False):
    fields = [""] * 50
    fields[1], fields[3], fields[4], fields[6] = "Test Stock", "12.19", "12.10", "1533255"
    fields[30], fields[32] = "20261204161500", "0.74"
    extended = {
        5: "12.09", 33: "12.20", 34: "11.92", 37: "184995", 38: "0.79", 39: "5.44",
        43: "2.31", 44: "2365.55", 45: "2365.58", 46: "0.50", 47: "13.31", 48: "10.89", 49: "1.07",
    }
    for index, value in extended.items():
        fields[index] = value if not unavailable else ("", "--", "NaN", "invalid")[index % 4]
    return httpx.Response(200, text=f'v_sz{SYMBOL}="{"~".join(fields[:row_length])}";')


@pytest.mark.parametrize(("row_length", "unavailable", "expected"), [
    (50, False, EXTENDED_QUOTE),
    (31, False, dict.fromkeys(EXTENDED_QUOTE) | {"open": 12.09}),
    (50, True, dict.fromkeys(EXTENDED_QUOTE)),
])
def test_tencent_quote_parses_extended_fields_and_tolerates_missing_values(row_length, unavailable, expected):
    transport = httpx.MockTransport(lambda _: tencent_quote_response(row_length, unavailable))
    with httpx.Client(transport=transport) as client:
        quote = market_provider.PublicHttpMarketDataProvider(client).get_quote(SYMBOL)
    assert quote.price == 12.19
    assert quote.change_pct == (0.74 if row_length > 32 else None)
    assert quote.model_dump(include=set(EXTENDED_QUOTE)) == pytest.approx(expected)


def test_akshare_quote_uses_xueqiu_fields_and_native_cny_units():
    quote_items = {
        "名称": "Test Stock", "现价": 12.19, "时间": "2026-12-04 16:15:00", "今开": 12.09,
        "最高": 12.20, "最低": 11.92, "成交额": 1_849_950_000, "周转率": 0.79, "振幅": 2.31,
        "市盈率(TTM)": 5.44, "市净率": 0.50, "流通值": 236_555_000_000,
        "资产净值/总市值": 236_558_000_000, "涨停": 13.31, "跌停": 10.89,
    }
    akshare = SimpleNamespace(stock_individual_spot_xq=lambda symbol: {
        "item": quote_items.keys(), "value": quote_items.values(),
    })
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("Unexpected HTTP fallback"))) as client:
        quote = market_provider.AkshareMarketDataProvider(client, akshare).get_quote(SYMBOL)
    assert quote.source == "akshare:xueqiu"
    assert quote.model_dump(include=set(EXTENDED_QUOTE)) == EXTENDED_QUOTE | {"volume_ratio": None}


def test_legacy_and_extended_quote_json_round_trip_through_sqlite(market_api, monkeypatch):
    client, provider, engine = market_api
    route = f"/api/stocks/{SYMBOL}/quote"
    legacy_quote = {"symbol": SYMBOL, "name": "Test Stock", "price": 12.10, "as_of": NOW.isoformat(), "source": "stub"}
    with engine.begin() as connection:
        connection.execute(insert(models.CachedStockQuote).values(scope=SYMBOL, fetched_at=time(), payload=legacy_quote))

    legacy = client.get(route)
    assert legacy.status_code == 200
    assert legacy.headers["X-Market-Cache"] == "HIT"
    assert {field: legacy.json()[field] for field in EXTENDED_QUOTE} == dict.fromkeys(EXTENDED_QUOTE)
    assert not provider.calls

    transport = httpx.MockTransport(lambda _: tencent_quote_response())
    with httpx.Client(transport=transport) as http_client:
        upstream = market_provider.PublicHttpMarketDataProvider(http_client)
        monkeypatch.setattr(provider, "get_quote", upstream.get_quote)
        fresh = client.get(route, params={"refresh": True})
    cached = client.get(route)
    assert fresh.status_code == cached.status_code == 200
    assert fresh.headers["X-Market-Cache"] == "MISS"
    assert cached.headers["X-Market-Cache"] == "HIT"
    assert cached.json() == fresh.json()
    assert {field: cached.json()[field] for field in EXTENDED_QUOTE} == pytest.approx(EXTENDED_QUOTE)


def test_http_financial_summaries_page_within_public_endpoint_limit():
    pages = []

    def handle(request):
        params = request.url.params
        assert params["pageSize"] == "50"
        assert params["filter"] == '(SECUCODE="000001.SZ")'
        page = int(params["pageNumber"])
        pages.append(page)
        return httpx.Response(200, json={"result": {"pages": 2, "data": [{
            "REPORT_DATE": f"2026-0{12 - page * 3}-30 00:00:00",
            "TOTALOPERATEREVE": 100, "PARENTNETPROFIT": 10, "EPSJB": 0.5, "ROEJQ": 3,
        }]}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        reports = market_provider.PublicHttpMarketDataProvider(client).get_financials(SYMBOL)
    assert pages == [1, 2]
    assert [row.report_date for row in reports] == [date(2026, 9, 30), date(2026, 6, 30)]
    assert reports[0].net_profit == 10


def test_http_sector_fallback_labels_total_flow():
    def handle(request):
        if request.url.host == "push2delay.eastmoney.com":
            return httpx.Response(404)
        assert request.url.path.endswith("/MoneyFlow.ssl_bkzj_bk")
        category = request.url.params["fenlei"]
        return httpx.Response(200, json=[{
            "cate_type": category, "name": "Test Sector",
            "netamount": "158.2", "avg_changeratio": "0.01",
        }])

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        flows, source = market_provider.PublicHttpMarketDataProvider(client)._sector_flows()
    assert source == "sina"
    assert [item.kind for item in flows] == ["industry", "concept"]
    assert [(item.measure, item.net_inflow, item.change_pct) for item in flows] == [("total", 158.2, 1)] * 2


def test_tencent_index_bars_paginate_chronologically_and_preserve_volume_units():
    index_code = "sh000688"
    calls = []
    latest = NOW.date()

    def handle(request):
        assert request.url.host == "proxy.finance.qq.com"
        assert request.url.path.endswith("/newfqkline/get")
        code, unit, start, end, count, adjust = request.url.params["param"].split(",")
        assert (code, unit, start, adjust) == (index_code, "day", "", "")
        calls.append((end, int(count)))
        last = date.fromisoformat(end) if end else latest
        rows = [
            [(last - timedelta(days=offset)).isoformat(), "10", "11", "12", "9", "1500.9", "", "", "12.5"]
            for offset in range(int(count))
        ]
        return httpx.Response(200, json={"code": 0, "data": {code: {"day": rows}}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        bars = market_provider.AkshareMarketDataProvider(client, object()).get_index_bars(index_code, 700)
    assert calls == [("", 640), ((latest - timedelta(days=640)).isoformat(), 60)]
    assert len(bars) == 700
    assert [bar.trade_date for bar in bars] == [latest - timedelta(days=age) for age in range(699, -1, -1)]
    assert (bars[-1].symbol, bars[-1].open, bars[-1].close, bars[-1].high, bars[-1].low) == (
        index_code, 10, 11, 12, 9,
    )
    assert (bars[-1].volume, bars[-1].amount, bars[-1].source) == (1500, 125000, "tencent")


@pytest.mark.parametrize(("symbol", "code", "volume"), [
    ("000001", "sz000001", 1500), ("688981", "sh688981", 15),
])
def test_shared_tencent_kline_keeps_stock_volume_conversion(symbol, code, volume):
    def handle(request):
        assert request.url.params["param"] == f"{code},day,,,1,"
        return httpx.Response(200, json={"code": 0, "data": {code: {
            "day": [[NOW.date().isoformat(), "10", "11", "12", "9", "15"]],
        }}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        bar, = market_provider.PublicHttpMarketDataProvider(client).get_bars(symbol, 1)
    assert (bar.symbol, bar.volume, bar.amount) == (symbol, volume, None)


@pytest.mark.parametrize(("adj", "adjusted_close", "expected_close"), [
    ("raw", "9", 11), ("qfq", "9", 9), ("qfq", None, 11),
])
def test_tencent_stock_bars_use_requested_adjustment(adj, adjusted_close, expected_close):
    code = f"sz{SYMBOL}"
    trade_date = NOW.date().isoformat()

    def handle(request):
        adjustment = "qfq" if adj == "qfq" else ""
        assert request.url.params["param"] == f"{code},day,,,1,{adjustment}"
        return httpx.Response(200, json={"code": 0, "data": {code: {
            "day": [[trade_date, "10", "11", "12", "9", "15"]],
            "qfqday": [[trade_date, "8", adjusted_close, "10", "7", "15"]] if adjusted_close else [],
        }}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        bar, = market_provider.PublicHttpMarketDataProvider(client).get_bars(SYMBOL, 1, adj=adj)
    assert (bar.symbol, bar.close, bar.volume) == (SYMBOL, expected_close, 1500)


@pytest.mark.parametrize(("adj", "expected_adjust"), [("raw", ""), ("qfq", "qfq")])
def test_akshare_stock_bars_use_requested_adjustment(adj, expected_adjust):
    def stock_zh_a_hist_em(*, symbol, start_date, adjust):
        assert symbol == SYMBOL
        assert adjust == expected_adjust
        return SimpleNamespace(to_dict=lambda _: [
            {"日期": NOW.date(), "开盘": 8, "收盘": 9, "最高": 10, "最低": 7, "成交量": 15, "成交额": 12000},
        ])

    akshare = SimpleNamespace(stock_zh_a_hist_em=stock_zh_a_hist_em)
    with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("Unexpected HTTP fallback"))) as client:
        bar, = market_provider.AkshareMarketDataProvider(client, akshare).get_bars(SYMBOL, 1, adj=adj)
    assert (bar.symbol, bar.close, bar.volume) == (SYMBOL, 9, 1500)


def test_http_overview_reads_six_indices_and_optional_turnover():
    indices = ("sh000001", "sz399001", "sz399006", "sh000688", "sh000300", "sh000852")

    def handle(request):
        if request.url.host == "qt.gtimg.cn":
            assert request.url.path == "/q=" + ",".join(indices)
            extended = [""] * 38
            extended[1], extended[3], extended[30], extended[32], extended[37] = (
                "Test Index", "3000", "20261130150000", "1.5", "12.5",
            )
            short = extended[:34]
            return httpx.Response(200, text="\n".join(
                f'v_{code}="{"~".join(short if code == "sz399001" else extended)}";' for code in indices
            ))
        if request.url.path.endswith("/Market_Center.getHQNodeDataSimple"):
            return httpx.Response(200, json=[{
                "symbol": "sh600000", "volume": "100", "ticktime": "15:00:00", "changepercent": "1", "amount": "1200",
            }])
        if request.url.path.endswith("/clist/get"):
            return httpx.Response(200, json={"data": {"diff": [{"f14": "Sector", "f3": "0", "f62": "200"}]}})
        assert request.url.host == "push2ex.eastmoney.com"
        return httpx.Response(200, json={"data": {"qdate": 20261130, "tc": 1}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        overview = market_provider.PublicHttpMarketDataProvider(client).get_overview()
    assert [index.symbol for index in overview.indices] == list(indices)
    assert [index.turnover for index in overview.indices] == [125000, None, 125000, 125000, 125000, 125000]
    assert overview.breadth.turnover == 1200


@pytest.mark.parametrize(("kind", "category", "prefix"), [("industry", "0", "sh"), ("concept", "1", "bj")])
def test_sina_sector_ranking_populates_leader_and_turnover(kind, category, prefix):
    def handle(request):
        assert request.url.path.endswith("/MoneyFlow.ssl_bkzj_bk")
        assert dict(request.url.params) == {"page": "1", "num": "2", "sort": "netamount", "asc": "0", "fenlei": category}
        return httpx.Response(200, json=[
            {"cate_type": category, "category": "sector_1", "name": "Sector A", "netamount": "1250",
             "avg_changeratio": "0.0125", "ts_symbol": prefix + "600000", "ts_name": "Leader",
             "ts_changeratio": "0.025", "turnover": "123456"},
            {"cate_type": category, "name": "Sector B", "netamount": "-100", "avg_changeratio": "--"},
        ])

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        lead, missing = market_provider.AkshareMarketDataProvider(client, object()).get_sectors(kind, 2)
    assert (lead.kind, lead.code, lead.measure, lead.net_inflow, lead.change_pct, lead.turnover) == (
        kind, "sector_1", "total", 1250, 1.25, 123456,
    )
    assert (lead.leader_symbol, lead.leader_name, lead.leader_change_pct) == ("600000", "Leader", 2.5)
    assert (missing.code, missing.change_pct, missing.leader_symbol, missing.leader_name, missing.turnover) == (None,) * 5


@pytest.mark.parametrize(("kind", "category"), [("industry", "2"), ("concept", "3")])
def test_sector_ranking_falls_back_to_the_requested_eastmoney_kind(kind, category):
    hosts = []

    def handle(request):
        hosts.append(request.url.host)
        if request.url.path.endswith("/MoneyFlow.ssl_bkzj_bk"):
            return httpx.Response(200, text="invalid json")
        assert request.url.params["fs"] == f"m:90 t:{category}"
        assert request.url.params["pz"] == "1"
        assert request.url.params["fields"] == "f12,f14,f3,f62"
        return httpx.Response(200, json={"data": {"diff": {"0": {
            "f12": "BK0123", "f14": "Sector", "f3": "-1.5", "f62": "500",
        }}}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        flow, = market_provider.PublicHttpMarketDataProvider(client).get_sectors(kind, 1)
    assert hosts == ["vip.stock.finance.sina.com.cn", "push2delay.eastmoney.com"]
    assert (flow.kind, flow.code, flow.measure, flow.net_inflow, flow.change_pct) == (kind, "BK0123", "main_fund", 500, -1.5)


@pytest.mark.parametrize("ticktime", ["14:59:58", None])
@pytest.mark.parametrize(("order", "asc"), [("desc", "0"), ("asc", "1")])
def test_sina_sector_detail_parses_constituents_and_as_of(ticktime, order, asc):
    def handle(request):
        assert request.url.path.endswith("/Market_Center.getHQNodeData")
        assert dict(request.url.params) == {
            "page": "1", "num": "2", "sort": "changepercent", "asc": asc, "node": "sector_1",
        }
        return httpx.Response(200, json=[
            {"code": "000001", "name": "Stock A", "trade": "15.6", "changepercent": "2.5", "volume": "456700",
             "amount": "1234000", "turnoverratio": "0.45", "ticktime": ticktime},
            {"code": "600000", "name": "Stock B", "trade": "10", "volume": "--"},
        ])

    start = datetime.now(market_provider.CHINA)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        detail = market_provider.AkshareMarketDataProvider(client, object()).get_sector_detail(
            "sector_1", "concept", "Energy", 2, order=order,
        )
    assert (detail.code, detail.name, detail.kind, detail.source) == ("sector_1", "Energy", "concept", "sina")
    assert detail.as_of.utcoffset() == timedelta(hours=8)
    if ticktime:
        assert detail.as_of.time().isoformat() == ticktime
    else:
        assert start <= detail.as_of <= datetime.now(market_provider.CHINA)
    lead, missing = detail.constituents
    assert lead == SectorConstituent(
        symbol="000001", name="Stock A", price=15.6, change_pct=2.5, volume=456700,
        amount=1234000, turnover_rate=0.45, source="sina",
    )
    assert (missing.change_pct, missing.volume, missing.amount, missing.turnover_rate) == (None,) * 4


def test_sina_sector_detail_rejects_empty_upstream_payload():
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=[]))
    with httpx.Client(transport=transport) as client:
        provider = market_provider.PublicHttpMarketDataProvider(client)
        with pytest.raises(UpstreamError, match="sector constituents"):
            provider.get_sector_detail("sector_1", "industry")


@pytest.mark.parametrize(("order", "po", "code"), [("desc", "1", "BK1234"), ("asc", "0", "bk1234")])
def test_eastmoney_sector_detail_routes_bk_codes_and_requests_rank_order(order, po, code):
    def handle(request):
        assert request.url.path.endswith("/clist/get")
        assert request.url.host.endswith(".eastmoney.com")
        query = request.url.params
        assert (query["fs"], query["fid"], query["po"], query["pz"]) == (f"b:{code}", "f3", po, "2")
        assert query["fields"] == "f12,f14,f2,f3,f5,f6,f8"
        rows = [
            {"f12": "000001", "f14": "Stock A", "f2": 15.6, "f3": -2.5, "f5": 4567, "f6": 1234000, "f8": 0.45},
            {"f12": "600000", "f14": "Stock B", "f2": 10, "f3": "-"},
        ]
        return httpx.Response(200, json={"data": {"diff": {"0": rows[0], "1": rows[1]} if order == "asc" else rows}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        detail = market_provider.PublicHttpMarketDataProvider(client).get_sector_detail(code, "industry", limit=2, order=order)
    assert (detail.code, detail.name, detail.source) == (code, code, "eastmoney")
    lead, missing = detail.constituents
    assert lead == SectorConstituent(
        symbol="000001", name="Stock A", price=15.6, change_pct=-2.5, volume=456700,
        amount=1234000, turnover_rate=0.45, source="eastmoney",
    )
    assert (missing.change_pct, missing.volume, missing.amount, missing.turnover_rate) == (None,) * 4
