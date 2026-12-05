# Autonomous Implementation Review Items (`ashare-copilot`)

Records autonomous architectural, data-source, and UX decisions made during T01–T09 execution for final human review.

---
## T01 — Backend Foundation & Market Data Pipeline (#2)
1. **AKShare + Public HTTP Fallback**: `akshare 1.20.74` and `pandas 3.1.2` installed cleanly on Python 3.14.6. Because Eastmoney `push2` sector-flow/quote endpoints intermittently time out/rate-limit on Windows, `AkshareMarketDataProvider` automatically falls back to public `httpx` endpoints (`tencent`, `sina`, `cls`, `eastmoney`).
2. **Sector Fund Flow Measure Distinction**: Sina's sector-flow fallback reports total net inflow (`measure="total"`) whereas Eastmoney reports main-fund inflow (`measure="main_fund"`). Both are preserved explicitly in `SectorFlow` so downstream AI/UI never conflates the two metrics.
3. **Cache Policy & Stale Serving**: SQLite WAL stores complete dataset snapshots with per-feed TTLs (quotes 120s, overview 2m, global/news 5m, daily bars 4h, financials 24h) and serves cached data with `X-Market-Cache: STALE` if all upstream sources fail.
4. **Daily Bar Adjustments**: `DailyBar` currently fetches unadjusted (`qfq` off / raw) daily OHLCV bars from the provider layer; confirm later if you prefer forward-adjusted (`qfq`) prices as the default for long-horizon backtesting.

## T02 — Single-Stock Backtest Engine (#3)
1. **Execution Fill Timing**: Signals evaluate on completed daily bars and fill at the next trading day's open (avoiding look-ahead bias on close-based rules).
2. **A-Share Constraints**: Entry conditions compose via logical `AND`; percentage parameters use percentage points (e.g. `5` = `5%`), while `reduce_ratio` uses a fraction (`0.25` = `25%`). Relief reduction rounds down to 100-share board lots, and REST backtests default `is_st=False` (direct service/engine callers can override `is_st=True`).

## T03 — Dual-Track Watchlist, Plan Guardrails & Signal Sentinel (#4)
1. **Sentinel Technicals & Cooldown**: `SignalSentinel` computes `ma5`/`ma10`/`ma20` strictly from completed prior daily bars (`trade_date < quote_date`) and applies a 5-minute cooldown keyed by `(symbol, signal_type, signal_date)` in `Asia/Shanghai` trading date.
2. **Immutable Deviation Log**: `plan_deviations` enforces SQLite `BEFORE UPDATE/DELETE` triggers so recorded `Plan Deviation` events (including mid-hold `Track B -> Track A` switches) cannot be silently erased or edited.
3. **Relief Reduction Cap**: Optional `Two-Stage Exit` relief reduction is bounded to `(0, 0.35]` at plan lock time so at least 65%–80% core position stays governed by trend/trailing/sector-ebb exit rules.

## T05 — Global Markets, News Catalyst Briefs & DeepSeek Quick-Assist (#6)
1. **7-Day Highlight Window**: `/api/catalysts/highlights` matches exact symbol mentions across `CatalystBrief` and `ManualCatalystEvent` within a 7-day lookback window and surfaces read-only badges on matching `Watchlist Pool` / `LOCKED` / `ACTIVE` plans without modifying any plan field.
2. **Graceful Unconfigured DeepSeek**: When `DEEPSEEK_API_KEY` is blank or the `.env.example` placeholder, DeepSeek endpoints make zero network calls and return a structured `unconfigured` status guiding the user either to fill `.env` or use Antigravity/Codex over MCP.

## T06 — Trade Ledger, Broker Statement Import & Remedy Plans (#7)
1. **Moving-Average Cost & Unmatched Sells**: Position cost basis uses moving-average acquisition cost including buy charges; any historical sell whose prior buys were not imported is still accepted and flagged as `unmatched_sell_shares` rather than rejected.
2. **Automatic Early-Exit Detection & Track Switch Basis**: Automatic early breakeven exit detection flags full liquidations occurring within a 1% band around average cost or relief price when `Two-Stage Exit` rules were active. Mid-hold track switches carry open cost basis forward to the target track while preserving prior realized PnL in the original track.

