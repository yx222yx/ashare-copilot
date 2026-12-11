# 0001. Guardrails Plus On-Demand AI Instead of Fixed Scoring Pipelines

**Status**: accepted

We chose to keep deterministic system code strictly focused on watchlists, plan locking, objective signals, single-stock price/volume backtesting, ledger accounting, and news/global snapshots, while delegating stock selection, fundamental/theme research, conversational strategy formulation, and review attribution to on-demand AI (primarily external Agents like Antigravity/Codex via MCP/REST, plus DeepSeek in-app).

## Considered Options

- **Hardcoded scoring and daily automated pipelines**: Rejected because A-share market regimes rotate quickly, making rigid multi-factor formulas brittle and tedious to maintain.
- **Pure chat without guardrails**: Rejected because unstructured AI advice does not prevent mid-session emotional buying on falling knives or panic selling at breakeven.

## Consequences

- Contributors should not add hardcoded stock-picking formulas or automated broker-order logic; AI consumes structured `ContextBuilder` facts on demand and manages analyses, plans, watchlists, reviews, and local `Trade Ledger` records through sanctioned MCP/REST guardrails.
