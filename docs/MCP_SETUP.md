# Local MCP setup on Windows

Use the repository root as the working directory so the MCP server and web backend can share the root `.env` and the default SQLite database at `data/trade_assistant.db`. If your web backend uses a different database, point both processes at the same `DATABASE_URL`.

## Install and launch

From PowerShell, install the backend dependencies into the existing virtual environment. The project selects the MCP Python SDK 1.x series for `FastMCP`.

```powershell
Set-Location -LiteralPath 'd:\codex&gemini\trade'
& '.\backend\.venv\Scripts\python.exe' -m pip install -e '.\backend'
$env:PYTHONPATH = 'd:\codex&gemini\trade\backend'
& 'd:\codex&gemini\trade\backend\.venv\Scripts\python.exe' -m app.mcp_server
```

The server waits for an MCP client over stdio. Stop the manual launch with Ctrl+C before starting it from your client.

## Antigravity or another MCP JSON client

In Antigravity IDE, open **MCP Servers → Manage MCP Servers → View raw config** and merge this entry into `mcpServers`. Reload the MCP configuration and check that `ashare-copilot` is connected. [Antigravity MCP configuration](https://antigravity.google/docs/mcp)

```json
{
  "mcpServers": {
    "ashare-copilot": {
      "command": "d:\\codex&gemini\\trade\\backend\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp_server"],
      "cwd": "d:\\codex&gemini\\trade",
      "env": {
        "PYTHONPATH": "d:\\codex&gemini\\trade\\backend"
      }
    }
  }
}
```

## Codex

Add the following to `~/.codex/config.toml`, restart Codex, then check the connection with `/mcp`. [Codex MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli#configure-with-configtoml)

```toml
[mcp_servers.ashare-copilot]
command = 'd:\codex&gemini\trade\backend\.venv\Scripts\python.exe'
args = ["-m", "app.mcp_server"]
cwd = 'd:\codex&gemini\trade'

[mcp_servers.ashare-copilot.env]
PYTHONPATH = 'd:\codex&gemini\trade\backend'
```

## Tools and first check

| Purpose | Tools |
| --- | --- |
| Read the Watchlist Pool, plans, executions, Track A/B status, and Signals | `list_watchlist`, `list_plans`, `list_executions`, `get_portfolio_status`, `list_alerts` |
| Read facts for research and review | `get_stock_context`, `get_market_snapshot`, `get_global_and_news_context`, `get_review_context` |
| Run and save a price-and-volume Single-Stock Backtest | `run_stock_backtest` |
| Manage date-indexed trade review archive | `list_trade_reviews`, `save_trade_review` |
| Manage reusable Strategy Studio templates | `list_strategy_templates`, `upsert_strategy_template` |
| Manage analyses, briefs, drafts, plans, and Trade Ledger records | `save_ai_analysis`, `save_news_and_macro_brief`, `upsert_watchlist_item`, `submit_plan_draft`, `delete_draft`, `lock_plan`, `revise_plan`, `close_plan`, `record_execution`, `update_execution`, `delete_execution` |

Call `list_watchlist` first to verify database access. An empty Watchlist Pool is valid. Use `get_portfolio_status` to check that holdings and quotas appear under their own tracks.

`submit_plan_draft` saves a `Strategy Draft` (`DRAFT` status); `lock_plan`, `revise_plan`, `close_plan`, and `delete_draft` manage plan lifecycle under the same guardrail validations as the Web UI, and `record_execution` / `update_execution` / `delete_execution` manage local `Trade Ledger` records. Real-world broker orders remain manual outside the app. A Single-Stock Backtest saves simulated results.

The web backend exposes the same fact bundles under `/api/context/market`, `/api/context/stock/{symbol}`, `/api/context/global-news` and `/api/context/review`. Add `format=markdown` for Markdown. Market datasets use `UNAVAILABLE` when an upstream request fails, including when the cache can only supply stale data. Local records remain available. Stock technicals use completed daily bars before the quote’s Shanghai date. High and low distances use the quote price, and the five-day volume ratio compares quote volume with the previous five completed bars. The recent alert count covers 24 hours. News windows filter the latest 30 provider items and can therefore return less history than requested.
