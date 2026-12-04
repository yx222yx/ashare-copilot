# 系统架构与模块设计文档 (ARCHITECTURE) — ashare-copilot

## 1. 架构定位：轻量确定性底座 + 双模 AI 枢纽

本系统不做大而全的写死量化回测/自动打分流水线，而是聚焦做好两件事：
1. **确定性底座**：可靠获取并缓存 A 股行情与财务数据、管理双轨标的池、守护策略计划锁与执行指导、监听客观条件并触发信号提示、维护准确账本。
2. **AI 上下文与协作枢纽**：将底座里的多维事实动态组装成高质量上下文，一方面驱动内置 **DeepSeek API** 即时分析，另一方面通过 **MCP Server + REST API** 无缝开放给本机外部 Agent（**Antigravity / Codex**）。

---

## 2. 技术栈

| 组件 | 选型 | 理由 |
| :--- | :--- | :--- |
| **后端与 API** | Python 3.11+ / FastAPI / Pydantic v2 | 兼容 AKShare/pandas 生态，接口结构清晰，自动生成 OpenAPI |
| **本地数据库** | SQLite + SQLAlchemy 2.0 (WAL 模式) | 个人本地零依赖单文件存储；历史日线可存在同库或 Parquet 缓存 |
| **数据源适配** | AKShare（主） + 备用行情接口抽象 | 免费开源，配合本地缓存和限流退避 |
| **信号计算** | pandas / numpy | 计算均线、量比、涨跌幅、最高回撤等客观信号指标 |
| **内置 AI** | DeepSeek API (`openai` Python SDK) | 支持 `deepseek-chat`（快速分析/结构化提取）与 `deepseek-reasoner`（复杂推理/复盘） |
| **外部 Agent 接入** | MCP Python SDK (`mcp`) + REST API | 原生接入 Antigravity / Codex 等支持 MCP 或 HTTP 工具的客户端 |
| **调度器** | APScheduler（轻量内置） | 仅负责盘中持仓/观察池的信号轮询与盘后行情快照更新 |
| **前端工作台** | React 18 + TypeScript + Vite + Tailwind + Lightweight Charts | 重点做好标的池、K 线策略线叠加、信号提醒与 AI 报告面板 |

---

## 3. 系统架构图

```mermaid
flowchart TB
    subgraph ENTRY["双入口交互层"]
        WEB["本地 Web 工作台\n(标的池 / 策略锁 / 信号 / DeepSeek 对话)"]
        EXT["本机外部 Agent\n(Antigravity / Codex)"]
    end

    subgraph BRIDGE["API 与外部 Agent 协作枢纽"]
        REST["FastAPI REST 接口"]
        MCP["MCP Server\n(Read Facts + Write Notes/Drafts)"]
        CTX["Context Builder\n(按需组装大盘/个股/账本事实包)"]
    end

    subgraph CORE["确定性核心底座 (固定骨架)"]
        POOL["标的池管理服务\n(观察/就绪/持仓 + 双轨隔离)"]
        PLAN["策略计划锁与执行指导\n(Draft -> Backtest -> Locked -> Active)"]
        BACKTEST["SingleStockBacktester\n(单股历史回测 / T+1 / 涨跌停校验)"]
        SENTINEL["Signal Sentinel 信号哨兵\n(价位/均线/量能/回撤规则监测)"]
        LEDGER["交易账本与交割单解析"]
    end

    subgraph AI_IN["内置 AI 服务"]
        DS["DeepSeek Client\n(Chat / Reasoner 即时分析)"]
    end

    subgraph DATA["数据与持久化层"]
        MDP["MarketDataProvider\n(AKShare + 缓存 + 限流退避)"]
        DB["SQLite (data/trade_assistant.db)"]
    end

    WEB --> REST
    EXT --> MCP
    EXT --> REST
    REST --> POOL & PLAN & BACKTEST & SENTINEL & LEDGER & CTX & DS
    MCP --> POOL & PLAN & BACKTEST & SENTINEL & LEDGER & CTX
    DS --> CTX
    CTX --> POOL & PLAN & BACKTEST & LEDGER & MDP
    POOL & PLAN & SENTINEL & LEDGER --> DB
    BACKTEST --> MDP & DB
    SENTINEL --> MDP
```

---

## 4. 核心模块详细设计

### 4.1 `MarketDataProvider`（数据适配与本地缓存）
- **职责**：屏蔽上游接口字段变动与网络抖动，为固定信号哨兵和 AI 上下文构建提供稳定数据。
- **采集分层**：
  - **按需即时拉取**：当用户或外部 Agent 请求分析某只股票时，优先检查本地缓存有效期（如盘中 60 秒、日线当日已收盘则直接读库），过期则增量抓取。
  - **盘中低频轮询**：仅轮询 `已锁定计划` 与 `持仓中` 标的的最新价/成交量/板块指数，默认 120 秒一次。
  - **盘后基础快照**：收盘后可手动或定时更新一次全市场情绪指标（两市成交额、涨跌家数、涨停/跌停数、行业/概念板块资金流）及自选池日线。

### 4.2 `Pool & Plan Engine`（标的池、对话草案与计划锁）
- **策略状态机与护栏**：
  - `DRAFT`：由外部 Agent（Antigravity / Codex）通过 MCP 提交或用户在 DeepSeek 对话中生成，包含文本执行说明 + 可机读的 `StrategyRuleSpec`。
  - `LOCKED`：用户经回测或推演确认后锁定（校验必填项：轨道、仓位上限、止损条件、止盈规则）。
    - **左侧试错护栏**：若标的选择“左侧试错”（未满足右侧入场前置信号），系统强制限制首仓比例不超过该股计划总仓位的 `1/3`（可配置上限），剩余仓位须绑定右侧确认条件。
    - **两段式止盈结构**：支持配置可选的“减压减仓位”（默认 `20%~30%` 仓位，用于回本或前高处缓解情绪压力），以及必填的“主仓趋势/退潮移动止盈规则”（剩余 `70%~80%` 主仓必须由该规则触发才能提示卖出）。
  - `ACTIVE`：已有对应买入成交记录关联，进入持仓执行指导阶段。
  - `CLOSED`：仓位清零或手动作废，进入可复盘状态。
- **执行指导输出（确定性）**：
  - 根据现价与计划三线自动计算当前处于哪个执行区间：
    - `WAIT_ENTRY`（未到入场条件）
    - `IN_ENTRY_ZONE`（进入建仓区间，提示按首仓/加仓比例执行；若为左侧试错则醒目提示首仓上限）
    - `HOLD_PLAN_INTACT`（持仓中，未触发减压仓或趋势/止损规则——明确抑制回本就卖）
    - `TRIGGER_RELIEF_REDUCE`（到达预设小比例回本减压位，提示仅减约定比例、主仓继续拿）
    - `TRIGGER_TRAILING_STOP`（触发主仓移动止盈或趋势破位/板块退潮条件）
    - `TRIGGER_STOP_LOSS`（触及止损线，强制高亮警示）

### 4.3 `SingleStockBacktester`（系统内置单股策略回测引擎）
回测严格限定在“单只目标股票的历史验证”上，保持轻量、准确、可解释，不引入复杂的全市场组合回测复杂度：
- **结构化规则描述 (`StrategyRuleSpec`)**：
  - 既支持界面配置，也支持从 DeepSeek / 外部 Agent 对话中直接提取生成 JSON 规则：
    - **入场条件组 (`entry_rules`)**：支持组合常见条件（如 `close > ma(20)`、`ma(5) cross_above ma(10)`、`volume > 1.5 * ma_vol(5)`、`drawdown_from_high(60) >= X`、`price_in_range(low, high)`、`no_new_low(N)` 等）。
    - **出场条件组 (`exit_rules`)**：固定止损（如跌破买入价 `-X%` 或固定价格）、均线破位止损（`close < ma(N)`）、移动止盈（自持仓最高价回撤 `Y%` 触发）、分批止盈（盈利达到 `Z%` 先减半仓）。
- **A 股真实撮合模拟**：
  - **T+1 制度**：当日买入成交后，最快下一个交易日才允许触发卖出。
  - **涨跌停成交校验**：当日一字涨停（`open == close == high` 且涨幅达板）禁止买入成交；一字跌停禁止卖出成交（顺延至下一可成交交易日）。
  - **交易成本**：可配置券商佣金（默认万 2.5，最低 5 元）、卖出印花税（0.05%）与过户费。
- **输出产物**：
  - 汇总指标（策略总收益 vs 标的同期持有收益、年化收益、最大回撤、胜率、盈亏比、平均持仓天数、交易笔数）。
  - 每日净值曲线数据与逐笔交易清单（入场日/价、出场日/价、触发原因、单笔收益率），用于前端 K 线直接绘制买卖点以及喂回 AI 对话做二次优化。

### 4.4 `SignalSentinel`（客观信号哨兵）
信号条件全部显式可配置、可解释，不藏黑盒公式：
- **通用技术/异动信号**（可按标的或轨道开启）：
  - 价格突破/跌破指定 MA（如 MA5 / MA10 / MA20）
  - 放量异动（当日量比 > 阈值，或较 5 日均量放大倍数）
  - 最高价回撤触发（用于移动止盈保护）
- **计划绑定信号**：直接读取 `trade_plans` 中的 `entry_price_range`、`stop_loss_price`、`trailing_stop_rule` 生成预警事件写入 `alert_events`，前端展示红/黄/绿状态提示。

### 4.5 `ContextBuilder`（AI 上下文事实包引擎）
这是连接“固定底座”与“AI 即时分析”的核心胶水层，保证无论用内置 DeepSeek 还是本机 Codex/Antigravity，拿到的数据都同样准确、紧凑：
- `build_market_context()`：最新大盘温度、主流板块涨跌与成交分布、**隔夜全球市场与汇率/大宗商品快照**、当前持仓与双轨仓位使用率。
- `build_news_catalyst_context(sector_or_symbols?)`：近期国内财经政策时事、相关领域/行业新闻、标的池公告与用户/外部 Agent 补充事件，结合持仓与观察池列表打包，供宏观与催化综合分析使用。
- `build_stock_context(symbol)`：
  - 基础信息与所属轨道/池状态
  - 最近 60 日关键量价统计（距 20/60 日高低点幅度、均线偏离度、近 5 日量能变化）
  - 最近 4 个报告期核心财务摘要 + 估值分位
  - 近期重要公告/新闻摘要（如有）
  - 该标的当前《已锁定计划》或历史计划、以及历史上用户在此股上的成交与 AI 分析摘要
- `build_review_context(period / plan_id)`：
  - 对应交易计划原件 + 实际交割单明细 + 期间标的股价走势关键节点，供 AI 直接对比“原计划 vs 实际行为”。

### 4.6 双模 AI 通道（外部 Agent 为主力 + DeepSeek 快捷辅助）

#### 通道 A：主力外部 Agent 协同 (`MCP Server` + `REST API`)
提供标准化的 MCP 工具集（`backend/app/mcp_server.py`），让本机 **Antigravity** 或 **Codex** 直接作为主力选股、策略对话和深度复盘大脑：
- **只读工具**：
  - `list_watchlist(track?, stage?)`：按轨道查看当前标的池与信号状态
  - `get_portfolio_status()`：分轨查看总仓位、轨道 A/B 配额、持仓及执行指导状态
  - `get_stock_context(symbol)`：获取某只股票的完整结构化事实包
  - `get_market_snapshot()`：获取最新大盘与板块热点快照
  - `get_global_and_news_context(hours=48, symbol?)`：获取隔夜外盘/汇率/大宗商品数据及近期政策时事、行业与个股相关新闻流
  - `list_alerts(unread_only=True)`：获取最新触发的信号提示
  - `get_review_context(days=30, track?, symbol?)`：分轨获取待复盘的成交与计划对照数据
- **回测与受控写入工具**（需经过 Pydantic 校验，且不跳过人工确认）：
  - `run_stock_backtest(symbol, rule_spec, start_date, end_date)`：直接调用系统内置单股回测引擎验证外部 Agent 提出的策略，返回客观指标与交易明细，供外部 Agent 与用户继续对话优化
  - `save_ai_analysis(symbol, source, topic, summary, key_points, risks)`：保存外部 Agent（标记如 `codex` / `antigravity`）的分析结论到数据库
  - `save_news_and_macro_brief(source, title, global_drivers, affected_sectors, affected_symbols, summary, risks)`：保存结合新闻、时事、全球市场与相关领域动态生成的综合分析简报，供 Web 端“全球视野与新闻催化”功能区展示
  - `upsert_watchlist_item(symbol, track, stage, reason, tags)`：把外部 Agent 选出的股票加入对应轨道观察池并附上推荐理由
  - `submit_plan_draft(symbol, track, is_left_trial, entry_zone, stop_loss_price, relief_exit_rule, main_trailing_rule, rule_spec, rationale)`：提交策略计划草案（状态强制为 `DRAFT`，需用户在 Web 端核对锁定）

#### 通道 B：Web 端内置 DeepSeek 快捷辅助 (`AIService`)
- 在浏览器看图与盯盘时提供轻量即时问询：支持持仓去留快速核验、个股位置速览、已有策略草案微调、**外盘与新闻时事综合催化速析**与多轮追问。
- 支持一键把结果存入 `ai_analyses` 或 `macro_news_briefs` 表，与 Antigravity / Codex 的分析记录同页展示。

---

## 5. 数据库表结构 (SQLite)

1. `portfolio_settings`：总资金、轨道 A/B 仓位上限、默认轮询间隔。
2. `market_snapshots` & `global_market_snapshots`：按日期存储 A 股大盘环境指标与板块强弱，以及隔夜外盘（美股/中概/汇率/大宗商品）映射快照。
3. `news_events` & `macro_news_briefs`：抓取或手工/外部 Agent 补充的财经时事、行业与个股新闻事件，以及结合全球市场与新闻生成的综合分析简报。
4. `watchlist_items`：股票代码、名称、所属轨道（A/B）、层级（observe/ready/holding）、入池理由、标签、更新时间。
5. `stock_daily_bars` & `stock_financials`：本地缓存的日线行情与财务摘要。
6. `trade_plans`：策略计划（轨道、状态 Draft/Locked/Active/Closed、入场条件与区间、仓位比例、止损价/逻辑止损、分批与移动止盈规则、`rule_spec_json` 结构化策略规格、关联 `conversation_id`、锁定时间）。
7. `backtest_runs`：单股回测记录（股票代码、关联计划/草案 ID、入参 `rule_spec_json`、回测区间、汇总指标、逐笔交易明细 JSON、创建时间）。
8. `trade_executions`：成交账本（代码、方向、价格、数量、手续费、关联 `plan_id`、来源 manual/csv_import、成交时间）。
9. `alert_events`：信号提示流水（标的、信号类型、触发详情、触发时现价、是否已读）。
10. `ai_conversations` & `ai_analyses`：多轮策略共创对话记录，以及沉淀的正式 AI 分析留档（来源 `deepseek` / `antigravity` / `codex`、分析主题、输入事实快照哈希、Markdown 结论与结构化要点 JSON）。

---

## 6. 工程目录结构

```text
trade/
├── .env.example
├── .gitignore
├── README.md
├── docs/
│   ├── PRD.md
│   ├── ARCHITECTURE.md
│   └── ROADMAP.md
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py              # FastAPI 入口 + 轻量定时信号轮询
│   │   ├── config.py
│   │   ├── db/                  # SQLAlchemy Models & Session
│   │   ├── providers/           # MarketDataProvider (AKShare + 缓存)
│   │   ├── core/                # SingleStockBacktester / SignalSentinel / PlanGuide / ContextBuilder
│   │   ├── services/            # 标的池、策略锁、账本/交割单、DeepSeek AI
│   │   ├── api/                 # REST 路由
│   │   └── mcp_server.py        # 供 Codex / Antigravity 连接的 MCP 服务
│   └── tests/
└── frontend/
    ├── package.json
    └── src/                     # React + TS + Vite 本地 Web 工作台
```
