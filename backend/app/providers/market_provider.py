import hashlib
import json
import logging
import math
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, time, timedelta
from functools import wraps
from html import unescape
from time import sleep
from typing import TypeVar
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx

from app.providers.base import (
    DailyBar, FinancialSummary, GlobalMarket, MarketBreadth, MarketDataProvider,
    MarketInstrument, MarketOverview, NewsItem, PriceAdjustment, SectorConstituent, SectorDetail, SectorFlow, SectorKind,
    SectorOrder, StockQuote, UpstreamError,
)

CHINA = ZoneInfo("Asia/Shanghai")
EASTMONEY = "https://push2delay.eastmoney.com/api/qt"
SINA_QUOTES = "https://hq.sinajs.cn/list="
SINA_MARKET = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php"
TENCENT_QUOTES = "https://qt.gtimg.cn/q="
DOMESTIC_INDICES = ("sh000001", "sz399001", "sz399006", "sh000688", "sh000300", "sh000852")
GLOBAL_CODES = {
    "gb_dji": "DJIA", "gb_ixic": "IXIC", "gb_inx": "SPX", "hkHSI": "HSI",
    "fx_susdcnh": "USDCNH", "hf_GC": "GC", "hf_CL": "CL",
}
logger = logging.getLogger(__name__)
T = TypeVar("T")


def _number(value) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _field(row: list[str], idx: int, multiplier: int = 1) -> float | None:
    try:
        value = _number(row[idx]) if 0 <= idx < len(row) else None
    except ValueError:
        return None
    return _number(value * multiplier) if value is not None else None


def _china_time(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value.replace("/", "-"))
    return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=CHINA)


def _exchange(symbol: str) -> str:
    if symbol.startswith("6"):
        return "sh"
    if symbol.startswith(("4", "8", "9")):
        return "bj"
    return "sz"


def _tencent_stock_volume_multiplier(symbol: str) -> int:
    # Tencent reports STAR Market volume in shares and other A-share volume in lots.
    return 1 if symbol.startswith(("688", "689")) else 100


def _required(value: T, name: str) -> T:
    if not value:
        raise UpstreamError(f"Upstream supplied no {name}")
    return value


def _normalize_errors(operation):
    @wraps(operation)
    def fetch(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError) as error:
            raise UpstreamError(f"Invalid upstream data for {operation.__name__}") from error
    return fetch


def _assignments(text: str, prefix: str, separator: str) -> dict[str, list[str]]:
    return {
        symbol: values.split(separator)
        for symbol, values in re.findall(rf'{prefix}([A-Za-z0-9_]+)="([^"]+)"', text)
    }


def _financials(symbol: str, rows: list[dict], source: str) -> list[FinancialSummary]:
    result = [
        FinancialSummary(
            symbol=symbol, report_date=row["REPORT_DATE"][:10],
            revenue=_number(row.get("TOTALOPERATEREVE")), net_profit=_number(row.get("PARENTNETPROFIT")),
            eps=_number(row.get("EPSJB")), roe_pct=_number(row.get("ROEJQ")), source=source,
        )
        for row in rows
    ]
    return sorted(result, key=lambda item: item.report_date, reverse=True)


def _clean_text(text: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", text)).strip()


def _news_item(title: str, summary: str, published_at: datetime, source: str, **fields) -> NewsItem:
    title, summary = _clean_text(title), _clean_text(summary)
    if not title:
        heading = re.match(r"【([^】]+)】", summary)
        title = heading[1] if heading else summary[:80]
    return NewsItem(title=title, summary=summary, published_at=published_at, source=source, **fields)


def _latest_news(items: list[NewsItem], limit: int) -> list[NewsItem]:
    unique = {}
    for item in sorted(items, key=lambda item: item.published_at, reverse=True):
        if item.title:
            unique.setdefault(item.url or (item.title, item.published_at), item)
    return list(unique.values())[:limit]


class PublicHttpMarketDataProvider(MarketDataProvider):
    def __init__(self, client: httpx.Client):
        self.client = client

    def _request(self, url: str, params=None, referer: str | None = None) -> httpx.Response:
        headers = {"User-Agent": "Mozilla/5.0"}
        if referer:
            headers["Referer"] = referer
        for attempt in range(3):
            try:
                response = self.client.get(url, params=params, headers=headers)
                response.raise_for_status()
                return response
            except (httpx.TransportError, httpx.HTTPStatusError) as error:
                if isinstance(error, httpx.HTTPStatusError):
                    status = error.response.status_code
                    if status < 500 and status not in (408, 425, 429):
                        raise UpstreamError(f"HTTP {status} from {error.request.url.host}") from error
                if attempt == 2:
                    raise UpstreamError(f"Request failed for {httpx.URL(url).host}") from error
                sleep(0.25 * 2**attempt)

    def _tencent_quotes(self, symbols: tuple[str, ...]) -> dict[str, list[str]]:
        response = self._request(TENCENT_QUOTES + ",".join(symbols))
        return _assignments(response.content.decode("gb18030"), "v_", "~")

    @_normalize_errors
    def get_bars(self, symbol: str, days: int, adj: PriceAdjustment = "raw") -> list[DailyBar]:
        code = _exchange(symbol) + symbol
        return self._fetch_tencent_kline(code, symbol, days, _tencent_stock_volume_multiplier(symbol), adj=adj)

    @_normalize_errors
    def get_index_bars(self, index_code: str, days: int) -> list[DailyBar]:
        return self._fetch_tencent_kline(index_code, index_code, days)

    def _fetch_tencent_kline(
        self, code: str, symbol: str, days: int, volume_multiplier: int = 1, adj: PriceAdjustment = "raw",
    ) -> list[DailyBar]:
        rows = {}
        end = ""
        adjustment = "qfq" if adj == "qfq" else ""
        while len(rows) < days:
            count = min(640, days - len(rows))
            response = self._request(
                "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
                {"param": f"{code},day,,{end},{count},{adjustment}"},
            ).json()
            if response["code"] != 0:
                raise UpstreamError("Tencent daily bars request failed")
            entry = response["data"][code]
            page = entry.get("day", [])
            if adj == "qfq":
                page = entry.get("qfqday") or page
            if not page:
                break
            earliest = min(datetime.fromisoformat(row[0]).date() for row in page)
            previous_day = (earliest - timedelta(days=1)).isoformat()
            if end and previous_day >= end:
                raise UpstreamError("Tencent daily bars did not paginate")
            end = previous_day
            for row in page:
                amount = _number(row[8]) if len(row) > 8 else None
                rows[row[0]] = DailyBar(
                    symbol=symbol, trade_date=row[0], open=row[1], close=row[2], high=row[3],
                    low=row[4], volume=int(float(row[5]) * volume_multiplier),
                    amount=amount * 10_000 if amount is not None else None,
                    source="tencent",
                )
            if len(page) < count:
                break
        return [rows[key] for key in sorted(_required(rows, "daily bars"))][-days:]

    @_normalize_errors
    def get_quote(self, symbol: str) -> StockQuote:
        code = _exchange(symbol) + symbol
        row = self._tencent_quotes((code,))[code]
        volume = _field(row, 6, _tencent_stock_volume_multiplier(symbol))
        return StockQuote(
            symbol=symbol, name=row[1], price=row[3], previous_close=_field(row, 4),
            change_pct=_field(row, 32), volume=int(volume) if volume is not None else None,
            open=_field(row, 5), high=_field(row, 33), low=_field(row, 34),
            amount=_field(row, 37, 10_000), turnover_rate=_field(row, 38), pe=_field(row, 39),
            amplitude=_field(row, 43), float_market_cap=_field(row, 44, 100_000_000),
            total_market_cap=_field(row, 45, 100_000_000), pb=_field(row, 46),
            limit_up=_field(row, 47), limit_down=_field(row, 48), volume_ratio=_field(row, 49),
            as_of=datetime.strptime(row[30], "%Y%m%d%H%M%S").replace(tzinfo=CHINA),
            source="tencent",
        )

    @_normalize_errors
    def get_financials(self, symbol: str) -> list[FinancialSummary]:
        rows = []
        # The public data center rejects larger pages for this report.
        for page in range(1, 5):
            response = self._request(
                "https://datacenter-web.eastmoney.com/api/data/v1/get",
                {"reportName": "RPT_F10_FINANCE_MAINFINADATA", "columns": "ALL",
                 "pageSize": 50, "pageNumber": page, "sortColumns": "REPORT_DATE", "sortTypes": -1,
                 "filter": f'(SECUCODE="{symbol}.{_exchange(symbol).upper()}")'},
            ).json()
            result = _required(response["result"], "financial reports")
            rows.extend(result["data"])
            if page >= result["pages"]:
                break
        return _financials(symbol, _required(rows, "financial reports"), "eastmoney")

    def _sector_flows(self) -> tuple[list[SectorFlow], str]:
        try:
            return self._eastmoney_sector_flows(), "eastmoney"
        except UpstreamError as error:
            logger.info("Eastmoney sector flows unavailable: %s", error)
        return self._sina_sector_flows(), "sina"

    def _eastmoney_sector_flows(self, limit: int = 10) -> list[SectorFlow]:
        return self._eastmoney_sector_flows_for_kind("industry", limit) + self._eastmoney_sector_flows_for_kind(
            "concept", limit,
        )

    @_normalize_errors
    def _eastmoney_sector_flows_for_kind(self, kind: SectorKind, limit: int) -> list[SectorFlow]:
        category = 2 if kind == "industry" else 3
        response = self._request(
            EASTMONEY + "/clist/get",
            {"pn": 1, "pz": limit, "po": 1, "np": 1, "fltt": 2, "invt": 2,
             "fid": "f62", "fid0": "f62", "fs": f"m:90 t:{category}", "stat": 1,
             "fields": "f12,f14,f3,f62", "ut": "b2884a393a59ad64002292a3e90d46a5"},
            "https://data.eastmoney.com/",
        ).json()
        rows = response["data"]["diff"]
        if isinstance(rows, Mapping):
            rows = rows.values()
        sector = [
            SectorFlow(
                name=row["f14"], kind=kind, code=row.get("f12"), net_inflow=row["f62"],
                change_pct=_number(row["f3"]),
            )
            for row in rows if _number(row["f62"]) is not None
        ]
        return _required(sector, f"{kind} sector flows")[:limit]

    def _sina_sector_flows(self) -> list[SectorFlow]:
        return self._sina_sector_rows("industry", 10) + self._sina_sector_rows("concept", 10)

    @_normalize_errors
    def _sina_sector_rows(self, kind: SectorKind, limit: int) -> list[SectorFlow]:
        category = "0" if kind == "industry" else "1"
        rows = self._request(
            SINA_MARKET + "/MoneyFlow.ssl_bkzj_bk",
            {"page": 1, "num": limit, "sort": "netamount", "asc": 0, "fenlei": category},
            "https://vip.stock.finance.sina.com.cn/moneyflow/",
        ).json()
        sector = []
        for row in rows:
            net_inflow = _number(row["netamount"])
            if str(row.get("cate_type", category)) != category or net_inflow is None:
                continue
            change = _number(row["avg_changeratio"])
            leader_change = _number(row.get("ts_changeratio"))
            leader_symbol = re.sub(r"^(?:sh|sz|bj)", "", str(row.get("ts_symbol") or ""))
            sector.append(SectorFlow(
                name=row["name"], kind=kind, measure="total", net_inflow=net_inflow,
                change_pct=change * 100 if change is not None else None,
                code=row.get("category"), leader_symbol=leader_symbol or None, leader_name=row.get("ts_name") or None,
                leader_change_pct=leader_change * 100 if leader_change is not None else None,
                turnover=_number(row.get("turnover")),
            ))
        return _required(sector, f"{kind} sector flows")[:limit]

    def get_sectors(self, kind: SectorKind, limit: int = 30) -> list[SectorFlow]:
        try:
            return self._sina_sector_rows(kind, limit)
        except UpstreamError as error:
            logger.info("Sina %s sector flows unavailable: %s", kind, error)
        return self._eastmoney_sector_flows_for_kind(kind, limit)

    @_normalize_errors
    def get_sector_detail(
        self, code: str, kind: SectorKind, name: str = "", limit: int = 30, order: SectorOrder = "desc",
    ) -> SectorDetail:
        if code.upper().startswith("BK"):
            return self._eastmoney_sector_detail(code, kind, name, limit, order)
        response = self._request(
            SINA_MARKET + "/Market_Center.getHQNodeData",
            {"page": 1, "num": limit, "sort": "changepercent", "asc": int(order == "asc"), "node": code},
            "https://finance.sina.com.cn/",
        )
        rows = _required(response.json(), "sector constituents")
        now = datetime.now(CHINA)
        tick_time = rows[0].get("ticktime")
        as_of = datetime.combine(now.date(), time.fromisoformat(tick_time), CHINA) if tick_time else now
        constituents = []
        for row in rows[:limit]:
            volume = _number(row.get("volume"))
            constituents.append(SectorConstituent(
                symbol=str(row["code"]), name=row["name"], price=float(row["trade"]),
                change_pct=_number(row.get("changepercent")), volume=int(volume) if volume is not None else None,
                amount=_number(row.get("amount")), turnover_rate=_number(row.get("turnoverratio")), source="sina",
            ))
        return SectorDetail(
            code=code, name=name.strip() or code, kind=kind, as_of=as_of, constituents=constituents, source="sina",
        )

    def _eastmoney_sector_detail(
        self, code: str, kind: SectorKind, name: str, limit: int, order: SectorOrder,
    ) -> SectorDetail:
        data = self._request(
            EASTMONEY + "/clist/get",
            {"pn": 1, "pz": limit, "po": int(order == "desc"), "np": 1, "fltt": 2, "invt": 2,
             "fid": "f3", "fs": f"b:{code}", "fields": "f12,f14,f2,f3,f5,f6,f8",
             "ut": "b2884a393a59ad64002292a3e90d46a5"},
            "https://data.eastmoney.com/",
        ).json()["data"]
        rows = _required(data, "sector constituents")["diff"] or []
        if isinstance(rows, Mapping):
            rows = rows.values()
        constituents = []
        for row in rows:
            price = _number(row.get("f2"))
            if price is None:
                continue
            volume = _number(row.get("f5"))
            constituents.append(SectorConstituent(
                symbol=str(row["f12"]), name=row["f14"], price=price, change_pct=_number(row.get("f3")),
                volume=int(volume * 100) if volume is not None else None, amount=_number(row.get("f6")),
                turnover_rate=_number(row.get("f8")), source="eastmoney",
            ))
        return SectorDetail(
            code=code, name=name.strip() or code, kind=kind, as_of=datetime.now(CHINA), source="eastmoney",
            constituents=_required(constituents, "sector constituents")[:limit],
        )

    @_normalize_errors
    def _limit_count(self, endpoint: str, sort: str, session_date: str) -> int:
        response = self._request(
            f"https://push2ex.eastmoney.com/{endpoint}",
            {"ut": "7eea3edcaed734bea9cbfc24409ed989", "dpt": "wz.ztzt",
             "Pageindex": 0, "pagesize": 10_000, "sort": sort, "date": session_date},
            "https://quote.eastmoney.com/",
        ).json()
        pool = _required(response["data"], "price-limit pool")
        if str(pool["qdate"]) != session_date:
            raise UpstreamError("Price-limit pool belongs to a different trading session")
        return int(pool["tc"])

    @_normalize_errors
    def get_overview(self) -> MarketOverview:
        indices = []
        quotes = self._tencent_quotes(DOMESTIC_INDICES)
        for code in DOMESTIC_INDICES:
            row = quotes[code]
            turnover = _number(row[37]) if len(row) > 37 else None
            indices.append(MarketInstrument(
                symbol=code, name=row[1], category="index", price=row[3], change_pct=_number(row[32]),
                turnover=turnover * 10_000 if turnover is not None else None,
                as_of=datetime.strptime(row[30], "%Y%m%d%H%M%S").replace(tzinfo=CHINA), source="tencent",
            ))
        rows = self._request(
            SINA_MARKET + "/Market_Center.getHQNodeDataSimple",
            {"page": 1, "num": 10000, "sort": "symbol", "asc": 1, "node": "hs_a"},
            "https://finance.sina.com.cn/",
        ).json()
        traded = {
            row["symbol"]: row for row in rows if _number(row["volume"]) and row["ticktime"]
        }
        changes = [_number(row["changepercent"]) for row in traded.values()]
        known = _required([change for change in changes if change is not None], "A-share breadth")
        breadth = MarketBreadth(
            advancing=sum(change > 0 for change in known), declining=sum(change < 0 for change in known),
            unchanged=known.count(0),
            turnover=sum(float(row["amount"]) for code, row in traded.items() if code.startswith(("sh", "sz"))),
        )
        flows, flow_source = self._sector_flows()
        as_of = max(index.as_of for index in indices if index.as_of is not None)
        for field, endpoint, sort in (
            ("limit_up", "getTopicZTPool", "fbt:asc"),
            ("limit_down", "getTopicDTPool", "fund:asc"),
        ):
            try:
                setattr(breadth, field, self._limit_count(endpoint, sort, as_of.strftime("%Y%m%d")))
            except UpstreamError as error:
                logger.info("Market overview %s unavailable: %s", field, error)
        return MarketOverview(
            as_of=as_of,
            indices=indices, breadth=breadth, sector_flows=flows,
            source="+".join(dict.fromkeys(("tencent", "sina", flow_source))),
        )

    @_normalize_errors
    def get_global(self) -> GlobalMarket:
        response = self._request(SINA_QUOTES + ",".join(GLOBAL_CODES), referer="https://finance.sina.com.cn/")
        rows = _assignments(response.content.decode("gb18030"), "hq_str_", ",")
        instruments = [self._sina_instrument(code, row) for code, row in rows.items() if code in GLOBAL_CODES]
        self._require_global_categories(instruments)
        return GlobalMarket(as_of=datetime.now(UTC), instruments=instruments)

    @staticmethod
    def _sina_instrument(code: str, row: list[str]) -> MarketInstrument:
        symbol = GLOBAL_CODES[code]
        if code.startswith("gb_"):
            name, price, change, timestamp = row[:4]
            category = "index"
        elif code == "hkHSI":
            name, price, change, timestamp = row[1], row[6], row[8], f"{row[17]} {row[18]}"
            category = "index"
        elif code.startswith("fx_"):
            name, price, change, timestamp = row[9], row[8], row[10], f"{row[17]} {row[0]}"
            category = "fx"
        else:
            name, price, timestamp = row[13], row[0], f"{row[12]} {row[6]}"
            previous = _number(row[7])
            change = (float(price) / previous - 1) * 100 if previous else None
            category = "commodity"
        return MarketInstrument(
            symbol=symbol, name=name, category=category, price=price, change_pct=_number(change),
            as_of=_china_time(timestamp), source="sina",
        )

    @staticmethod
    def _require_global_categories(instruments: list[MarketInstrument]) -> None:
        if {item.category for item in instruments} != {"index", "fx", "commodity"}:
            raise UpstreamError("Global feed omitted an instrument category")

    def _eastmoney_news(self, symbol: str, limit: int) -> list[NewsItem]:
        news = []
        for page in range(1, math.ceil(limit / 10) + 1):
            criteria = {
                "uid": "", "keyword": symbol, "type": ["cmsArticleWebOld"],
                "client": "web", "clientType": "web", "clientVersion": "curr",
                "param": {"cmsArticleWebOld": {
                    "searchScope": "default", "sort": "time", "pageIndex": page, "pageSize": 10,
                    "preTag": "", "postTag": "",
                }},
            }
            response = self._request(
                "https://search-api-web.eastmoney.com/search/jsonp",
                {"cb": "marketNews", "param": json.dumps(criteria, ensure_ascii=False)},
                "https://so.eastmoney.com/",
            )
            body = response.text.strip().removesuffix(";").removeprefix("marketNews(").removesuffix(")")
            rows = json.loads(body)["result"]["cmsArticleWebOld"]
            news.extend(
                _news_item(
                    row["title"], row.get("content") or "", _china_time(row["date"]), "eastmoney",
                    publisher=row.get("mediaName"), symbol=symbol,
                    url=f"https://finance.eastmoney.com/a/{row['code']}.html",
                )
                for row in rows
            )
            if len(rows) < 10:
                break
        return _latest_news(news, limit)

    def _cls_news(self, limit: int) -> list[NewsItem]:
        params = {
            "app": "CailianpressWeb", "category": "", "last_time": int(datetime.now(UTC).timestamp()),
            "os": "web", "refresh_type": "1", "rn": str(limit), "sv": "8.4.6",
        }
        # The public CLS endpoint requires a checksum of its query parameters.
        sha1 = hashlib.sha1(urlencode(params).encode(), usedforsecurity=False).hexdigest()
        params["sign"] = hashlib.md5(sha1.encode(), usedforsecurity=False).hexdigest()
        response = self._request("https://www.cls.cn/v1/roll/get_roll_list", params, "https://www.cls.cn/").json()
        return _latest_news([
            _news_item(
                row.get("title") or "", row.get("content") or "",
                datetime.fromtimestamp(row["ctime"], UTC), "cls",
                url=f"https://www.cls.cn/detail/{row['id']}" if row.get("id") else None,
            )
            for row in response["data"]["roll_data"]
        ], limit)

    @_normalize_errors
    def get_news(self, symbol: str | None, limit: int) -> list[NewsItem]:
        return self._eastmoney_news(symbol, limit) if symbol else self._cls_news(limit)


class AkshareMarketDataProvider(PublicHttpMarketDataProvider):
    """Use AKShare where it supplies the required fields and coverage."""

    def __init__(self, client: httpx.Client, akshare):
        super().__init__(client)
        self.akshare = akshare

    @staticmethod
    def _prefer(operation: str, primary: Callable[[], T], fallback: Callable[[], T]) -> T:
        try:
            return primary()
        except Exception as error:
            # AKShare exposes several transport, pandas and parsing exception types.
            logger.info("AKShare %s unavailable (%s); using public HTTP", operation, type(error).__name__)
        return fallback()

    def get_bars(self, symbol: str, days: int, adj: PriceAdjustment = "raw") -> list[DailyBar]:
        def primary():
            since = (datetime.now(CHINA).date() - timedelta(days=days * 3 + 30)).strftime("%Y%m%d")
            frame = self.akshare.stock_zh_a_hist_em(
                symbol=symbol, start_date=since, adjust="qfq" if adj == "qfq" else "",
            )
            bars = [
                DailyBar(
                    symbol=symbol, trade_date=row["日期"], open=row["开盘"], close=row["收盘"],
                    high=row["最高"], low=row["最低"], volume=int(row["成交量"] * 100),
                    amount=_number(row["成交额"]), source="akshare:eastmoney",
                )
                for row in frame.to_dict("records")
            ]
            if len(bars) < days:
                raise UpstreamError("AKShare daily bars did not cover the requested window")
            return sorted(bars, key=lambda item: item.trade_date)[-days:]

        http = super().get_bars
        return self._prefer("bars", primary, lambda: http(symbol, days, adj=adj))

    def get_quote(self, symbol: str) -> StockQuote:
        def primary():
            frame = self.akshare.stock_individual_spot_xq(symbol=(_exchange(symbol) + symbol).upper())
            row = dict(zip(frame["item"], frame["value"]))
            volume = _number(row.get("成交量"))
            return StockQuote(
                symbol=symbol, name=row["名称"], price=row["现价"], previous_close=_number(row.get("昨收")),
                change_pct=_number(row.get("涨幅")), volume=int(volume) if volume is not None else None,
                open=_number(row.get("今开")), high=_number(row.get("最高")), low=_number(row.get("最低")),
                amount=_number(row.get("成交额")), turnover_rate=_number(row.get("周转率")),
                volume_ratio=_number(row.get("量比")), amplitude=_number(row.get("振幅")),
                pe=_number(row.get("市盈率(TTM)")), pb=_number(row.get("市净率")),
                float_market_cap=_number(row.get("流通值")), total_market_cap=_number(row.get("资产净值/总市值")),
                limit_up=_number(row.get("涨停")), limit_down=_number(row.get("跌停")),
                # The AKShare adapter formats the epoch in the local system timezone.
                as_of=datetime.fromisoformat(row["时间"]).astimezone(UTC), source="akshare:xueqiu",
            )

        http = super().get_quote
        return self._prefer("quote", primary, lambda: http(symbol))

    def get_financials(self, symbol: str) -> list[FinancialSummary]:
        def primary():
            code = f"{symbol}.{_exchange(symbol).upper()}"
            frame = self.akshare.stock_financial_analysis_indicator_em(symbol=code, indicator="按报告期")
            return _financials(symbol, _required(frame.to_dict("records"), "financial reports"), "akshare:eastmoney")

        http = super().get_financials
        return self._prefer("financials", primary, lambda: http(symbol))

    def _sector_flows(self) -> tuple[list[SectorFlow], str]:
        def primary():
            flows = []
            for kind, category in (("industry", "行业资金流"), ("concept", "概念资金流")):
                frame = self.akshare.stock_fund_flow_sector_rank_em(indicator="今日", sector_type=category)
                value = "今日主力净流入-净额"
                rows = frame.dropna(subset=[value]).nlargest(10, value).to_dict("records")
                flows.extend(
                    SectorFlow(
                        name=row["名称"], kind=kind, net_inflow=row[value], change_pct=_number(row["今日涨跌幅"]),
                    )
                    for row in _required(rows, f"{kind} sector flows")
                )
            return flows, "akshare:eastmoney"

        return self._prefer("sector flows", primary, super()._sector_flows)

    def get_global(self) -> GlobalMarket:
        def primary():
            frame = self.akshare.index_global_spot_em()
            indices = [
                MarketInstrument(
                    symbol=row["代码"], name=row["名称"], category="index", price=row["最新价"],
                    change_pct=_number(row["涨跌幅"]), as_of=_china_time(row["最新行情时间"]),
                    source="akshare:eastmoney",
                )
                for row in frame.to_dict("records")
                if row["代码"] in {"DJIA", "SPX", "NDX", "HSI"} and _number(row["最新价"])
            ]
            _required(indices, "global indices")
            global_market = http()
            # Preserve indices that only the Sina feed covers, such as the Nasdaq Composite.
            available = {item.symbol for item in indices}
            global_market.instruments = indices + [
                item for item in global_market.instruments if item.symbol not in available
            ]
            return global_market

        http = super().get_global
        return self._prefer("global indices", primary, http)

    def get_news(self, symbol: str | None, limit: int) -> list[NewsItem]:
        http = super().get_news
        if limit > (10 if symbol else 20):
            return http(symbol, limit)

        def primary():
            if symbol:
                frame = self.akshare.stock_news_em(symbol=symbol)
                news = [
                    _news_item(
                        row["新闻标题"], row["新闻内容"], _china_time(row["发布时间"]), "akshare:eastmoney",
                        symbol=symbol, url=row["新闻链接"], publisher=row["文章来源"],
                    )
                    for row in frame.to_dict("records")
                ]
            else:
                frame = self.akshare.stock_news_global_cls()
                news = [
                    _news_item(
                        row["标题"] or "", row["内容"] or "",
                        datetime.combine(row["发布日期"], row["发布时间"], tzinfo=CHINA), "akshare:cls",
                    )
                    for row in frame.to_dict("records")
                ]
            return _required(_latest_news(news, limit), "news")

        return self._prefer("news", primary, lambda: http(symbol, limit))


def build_market_provider(client: httpx.Client) -> MarketDataProvider:
    try:
        import akshare
        from akshare.utils.context import set_timeout
    except (ImportError, OSError, ValueError) as error:
        logger.info("AKShare unavailable (%s); using public HTTP", type(error).__name__)
        return PublicHttpMarketDataProvider(client)
    set_timeout(5)
    return AkshareMarketDataProvider(client, akshare)
