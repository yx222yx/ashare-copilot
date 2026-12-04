# 实施路线图 (ROADMAP) — ashare-copilot

结合“主力在 Antigravity / Codex 中选股、定策略与复盘，Web 端聚焦看图、盯信号、分轨管理与记账”的分工模式，调整为更早跑通外部 Agent 闭环的 4 个里程碑：

---

## M0：工程底座、数据管道与分轨标的池
- **目标**：搭好 FastAPI + SQLite + AKShare 基础环境，跑通市场快照与轨道 A/B 独立标的池管理。
- **核心交付**：
  - `backend/` 工程初始化、数据库建表与配置管理。
  - `MarketDataProvider`（AKShare 封装、请求退避、日线/财务/板块本地缓存）。
  - 分轨标的池 CRUD API（轨道 A 主仓 / 轨道 B 主线龙头隔离）。
  - `ContextBuilder` 初版（能导出标准 JSON/Markdown 个股与市场事实包）。

## M1：策略护栏、单股回测引擎与原生 MCP Server（即可联动 Antigravity / Codex）
- **目标**：第一时间打通系统核心引擎与 MCP 服务，让你在 Web 端还没完成前就可以直接用 Antigravity / Codex 配合系统选股、定策略草案并跑单股历史回测。
- **核心交付**：
  - `StrategyRuleSpec` 与 `SingleStockBacktester`（支持 A 股 T+1、涨跌停校验、佣金印花税、回测指标与逐笔明细）。
  - `trade_plans` 状态机（支持“左侧试错首仓 ≤ 1/3”校验与“两段式止盈：小比例减压仓 + 主仓趋势/退潮条件”）。
  - `SignalSentinel` 信号哨兵与盘中/盘后轮询预警。
  - `mcp_server.py`（暴露事实读取、`run_stock_backtest` 回测、分析保存与策略草案写入工具）。

## M2：交易账本（交割单导入）与 Web 端 DeepSeek 快捷辅助
- **目标**：补齐真实成交闭环与 Web 端即时问询能力，支持按轨道独立统计资金与复盘数据。
- **核心交付**：
  - 手工记账与券商交割单 CSV/Excel 导入解析，分轨核算成本、仓位占用与计划匹配状态。
  - 复盘上下文生成（供 Antigravity / Codex 或 DeepSeek 做偏离归因）。
  - DeepSeek API 服务（Web 端个股速览、持仓核验与策略微调快捷问答）。

## M3：Web 工作台前端与一键启动打包
- **目标**：完成聚焦“看图、盯信号、分轨管理与记账”的本地浏览器工作台。
- **核心交付**：
  - React + TypeScript + Tailwind 工作台：
    - **分轨驾驶舱**：轨道 A 与轨道 B 独立分屏/分标签展示仓位进度、信号预警与持仓执行指导状态灯。
    - **个股看图与回测页**：K 线图叠加策略四线（买入区/止损线/减压位/主仓移动止盈线）及回测买卖点、展示 Antigravity/Codex 回写分析与草案一键锁定、内嵌 DeepSeek 快捷问询栏。
    - **账本与交割单中心**：快速记账、导入交割单与分轨复盘统计。
  - Antigravity / Codex MCP 一键配置指南与 Windows 启动脚本。
