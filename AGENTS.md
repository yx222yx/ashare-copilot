# Repository Engineering Rules (`ashare-copilot`)

## Core Boundaries

- **Domain Language**: Always read `CONTEXT.md` and relevant ADRs under `docs/adr/` before implementing or modifying features. Use canonical glossary terms and avoid terms listed under `_Avoid_`.
- **Public Repo Privacy**: Never commit `.env`, API keys, SQLite databases (`data/`), broker statements (`imports/`), exported reports (`exports/`), or logs (`logs/`).
- **No Live Broker Auto-Trading**: This system never integrates with live broker auto-trading APIs; real-world broker orders are always placed manually by the user. Agents may directly manage local records via MCP/REST (`Strategy Draft`, `Locked Plan`, plan revision/closure, `Watchlist Pool`, `Trade Ledger` executions, analyses, briefs, and reviews) when requested by the user.

## Role Split (Antigravity + Codex)

- **Antigravity (Gemini)**: Owns planning, specs/tickets, API/MCP contracts, all `frontend/` UI design and implementation, visual verification, and all Git/GitHub operations (`git commit`, `git push`, issue state updates).
- **Codex CLI Subagent**: Handles scoped `backend/` implementation (data pipeline, single-stock backtesting, guardrail engine, MCP server, ledger) and code review. Codex must preserve uncommitted edits from other agents and must never run `git commit`, `git push`, `git checkout`, or `git reset`.

## Frontend Aesthetic (Vespera)

- Reference **Vespera v1.1.4** (`C:\Users\Jason_Qiu\.agents\skills\vespera\rules\README.md` & `tokens.json`) as the visual design baseline for all `frontend/` work.
- Core defaults: Warm Swiss Micro-Dot Paper (`#F8F7F3` light / `#15141A` dark), Borderless Soft Pebble (`16px`/`10px`/`6px` radius, `staticBorders: none`, `staticShadows: none`), Typography (`IBM Plex Sans` + `MiSans` + `CommitMono` with tabular numeric alignment), Semantic Blue Hour Triad (`#292994`/`#9797F2` primary, `#25837A`/`#68D4CA` teal, `#B7561A`/`#EF9862` signal orange strictly for warnings/stop-loss/deviations, `#9C3D42`/`#E4858A` alert brick-red harmonized with teal for A-share up/down K-lines), `screenDense` tables (no vertical rules), `A_TonalDepthMicroLift` (`cubic-bezier(0.22, 1, 0.36, 1)`), `prefers-reduced-motion`, and `390px` narrow-screen verification.
- Motion, chart micro-interactions, drawers, and any styling not specified by Vespera are designed directly by Antigravity.

## Agent skills

### Issue tracker

Issues and specs are tracked in GitHub Issues on `yx222yx/ashare-copilot` via `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Canonical five-role triage vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (`CONTEXT.md` + `docs/adr/` at repo root). See `docs/agents/domain.md`.

### Volume-price & pattern learning

Mandatory daily K-line structure, stock-specific volume-price baseline, and cross-market context analysis before judging trades, plus an iterative review-to-backtest-to-template learning loop. See `docs/agents/volume-price-learning.md`.
