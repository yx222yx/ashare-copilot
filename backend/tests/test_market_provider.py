from collections import Counter
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, update
from sqlalchemy.engine import URL

from app.db.base import make_engine
from app.main import create_app
from app.providers import market_provider, models
from app.providers.base import (
    DailyBar, FinancialSummary, GlobalMarket, MarketBreadth, MarketDataProvider,
    MarketInstrument, MarketOverview, NewsItem, SectorFlow, StockQuote, UpstreamError,
)

NOW = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
SYMBOL = "000001"


class StubMarketDataProvider(MarketDataProvider):
    def __init__(self):
        self.calls = Counter()
        self.offline = False
        self.bars_requests = []
        self.news_requests = []

    def _next(self, name):
        self.calls[name] += 1
        if self.offline:
            raise UpstreamError("simulated outage")
        return self.calls[name]

    def get_bars(self, symbol, days):
        self.bars_requests.append((symbol, days))
        price = self._next("bars")
        return [
            DailyBar(
                symbol=symbol, trade_date=NOW.date() - timedelta(days=age),
                open=price, high=price, low=price, close=price, volume=100, source="stub",
            )
            for age in range(days - 1, -1, -1)
        ]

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
    (f"/api/stocks/{SYMBOL}/bars", "bars", {"days": 3}),
    (f"/api/stocks/{SYMBOL}/quote", "quote", {}),
    (f"/api/stocks/{SYMBOL}/financials", "financials", {}),
])
def test_cache_hit_refresh_and_stale_across_routes(market_api, route, operation, params):
    client, provider, _ = market_api
    first = client.get(route, params=params)
    assert first.status_code == 200
    assert first.headers["X-Market-Cache"] == "MISS"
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
    assert provider.bars_requests == [(SYMBOL, 120), (SYMBOL, 150), (SYMBOL, 150)]

    news = "/api/market/news"
    assert len(client.get(news).json()) == 30
    assert client.get(news, params={"symbol": "", "limit": 2}).headers["X-Market-Cache"] == "HIT"
    company = client.get(news, params={"symbol": SYMBOL, "limit": 2}).json()
    assert [item["symbol"] for item in company] == [SYMBOL, SYMBOL]
    assert provider.news_requests == [(None, 30), (SYMBOL, 2)]


def test_cold_failure_and_input_validation(market_api):
    client, provider, _ = market_api
    provider.offline = True
    assert client.get("/api/market/global").status_code == 503
    assert client.get("/api/market/news?limit=0").status_code == 422
    assert client.get("/api/market/news?symbol=wrong").status_code == 422
    assert client.get("/api/stocks/invalid/bars").status_code == 422
    assert client.get(f"/api/stocks/{SYMBOL}/bars?days=1001").status_code == 422
    assert provider.calls == {"global": 1}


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
