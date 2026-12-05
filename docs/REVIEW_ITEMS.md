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

## T04 — ContextBuilder & Local MCP Server (#5)
1. **MCP SDK 1.x Pin (`mcp<2`)**: Pinned `mcp>=1.0,<2.0` in `backend/pyproject.toml` because MCP Python SDK 2.x renamed/removed `mcp.server.fastmcp.FastMCP`.
2. **Router Mounting & Graceful Outage**: `/api/context/*` routes are mounted onto the FastAPI app (via `app.api.market` router aggregation) and return explicit `UNAVAILABLE` markers for upstream market sections when offline while keeping local DB facts readable.

## Backend Code Review Dispositions (Post-T04)
- **Fixed immediately**:
  - Single open-position track resolution in `TradeLedger` (drafts no longer pull an existing holding into a second track; deleting a `WatchlistItem` while holding/active is blocked).
  - Unplanned holding coverage requires an `ACTIVE` plan (`LOCKED` entry plans no longer hide `needs_remedy_plan` or block `Remedy Plan` stop-loss attachment).
  - Plan matching checks `executed_at >= plan.locked_at` so backfilled historical fills cannot falsely activate future plans.
  - `Remedy Plan` activation checks aggregate track quota and records `OVER_ALLOCATED` when over cap while preserving stop-loss protection.
  - Split relief sales compare cumulative sold quantity against initial position relief allowance and log `PlanDeviation` on excess or explicit override.
  - Broker import upload capped at 5 MB; `.gitignore` ignores all SQLite WAL/SHM/journal sidecars.
- **Deferred / Conscious Trade-offs for Human Review**:
  - **Local REST Confirmation Boundary**: Local FastAPI `/lock` and `/remedy-plan` routes assume trusted localhost single-user access (no bearer token required), while MCP exposes only `submit_plan_draft`.
  - **ST & Partial Backtest Window Handling**: `BacktestRequest` remains manual/explicit on `is_st` (`False` default) and evaluates available cached bars; automatic historical ST status lookup and unfinished-session filtering can be added in a future refinement if needed.

## T07–T09 — Vespera Web UI & Windows Path Workaround (#8, #9, #10)
1. **Windows `&` Path Workaround**: Because the local workspace path contains `&` (`d:\codex&gemini\trade`), Windows `cmd.exe` `.bin/*.cmd` shims break when invoked by `npm`. `frontend/package.json` scripts and `scripts/start-dev.ps1` invoke `node ./node_modules/typescript/bin/tsc` and `node ./node_modules/vite/bin/vite.js` directly.
2. **Vespera A-Share Chart Mapping**: Applied Vespera v1.1.4 tokens strictly (brick-red `#9C3D42`/`#E4858A` up candles, teal `#25837A`/`#68D4CA` down candles, Blue Hour `#292994`/`#9797F2` buy zones/primary actions, Signal Orange `#B7561A`/`#EF9862` stop-loss/deviations/warnings), with Antigravity-crafted dialog/drawer/card transitions honoring `prefers-reduced-motion`.

## Backlog Sprint — #11, #12, #13, #14 (Ledger Corrections, Market Explorer, Review Archive, Strategy Studio)
1. **Immutable Deviation Log + Controlled Execution Correction (#11)**: Preserved the SQLite immutability triggers (`BEFORE UPDATE`/`DELETE`) on `plan_deviations`; corrections/rebinds/deletions write an audit record to `plan_deviation_corrections` rather than mutating historical deviations. Deleted executions use a soft-delete `deleted_at` column (idempotently migrated in `init_db.py`) so SQLite never reuses execution IDs. Legacy holding initialization (`legacy_holding=true`) auto-creates/attaches an `ACTIVE` plan (with `needs_remedy_plan=true` until a hard stop-loss is configured), and execution PATCH/DELETE replays position state to reconcile `TradePlan.status` (`ACTIVE`/`CLOSED`/`LOCKED`) and `WatchlistItem.stage`, rejecting cross-track splits with HTTP 409.
2. **A-Share Market & Sector Explorer (#12)**: Expanded domestic overview to 6 broad indices (`上证指数`/`深证成指`/`创业板指`/`科创50`/`沪深300`/`中证1000`) with Tencent turnover and index daily K-lines, plus Sina/Eastmoney industry & concept sector rankings and constituent drill-down (`order=desc|asc` with separate cache keys). `SectorFlow.measure` (`total` vs `main_fund`) remains explicitly labeled in API and UI.
3. **Date-Indexed AI Trade Review Archive (#13)**: Added `trade_reviews` storage, `/api/reviews/*` CRUD + DeepSeek `/generate` (rejecting future `review_date` with HTTP 422 and anchoring historical `review_date` replays strictly to `review_date`), and MCP `list_trade_reviews` / `save_trade_review` tools.
4. **Strategy Studio & Agent Sync (#14)**: Replaced hardcoded frontend `BACKTEST_PRESETS` with versioned `strategy_templates` seeded once via a `strategy_meta` marker (so deleted presets are not resurrected on restart), exposed `/api/strategies/*` + MCP `list_strategy_templates` / `upsert_strategy_template`, and wired one-click template handoff from `StrategyStudioPage` to `StockDetailPage`.


