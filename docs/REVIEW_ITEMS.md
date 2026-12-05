# Autonomous Implementation Review Items (`ashare-copilot`)

Records autonomous architectural, data-source, and UX decisions made during T01–T09 execution for final human review.

---
## T01 — Backend Foundation & Market Data Pipeline (#2)
1. **AKShare + Public HTTP Fallback**: `akshare 1.20.74` and `pandas 3.1.2` installed cleanly on Python 3.14.6. Because Eastmoney `push2` sector-flow/quote endpoints intermittently time out/rate-limit on Windows, `AkshareMarketDataProvider` automatically falls back to public `httpx` endpoints (`tencent`, `sina`, `cls`, `eastmoney`).
2. **Sector Fund Flow Measure Distinction**: Sina's sector-flow fallback reports total net inflow (`measure="total"`) whereas Eastmoney reports main-fund inflow (`measure="main_fund"`). Both are preserved explicitly in `SectorFlow` so downstream AI/UI never conflates the two metrics.
3. **Cache Policy & Stale Serving**: SQLite WAL stores complete dataset snapshots with per-feed TTLs (quotes 120s, overview 2m, global/news 5m, daily bars 4h, financials 24h) and serves cached data with `X-Market-Cache: STALE` if all upstream sources fail.
4. **Daily Bar Adjustments**: `DailyBar` currently fetches unadjusted (`qfq` off / raw) daily OHLCV bars from the provider layer; confirm later if you prefer forward-adjusted (`qfq`) prices as the default for long-horizon backtesting.

