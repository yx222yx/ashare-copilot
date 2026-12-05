# AShare Copilot (`ashare-copilot`)

面向个人 A 股投资者的全流程决策辅助系统：**确定性交易护栏 + 单股历史回测 + AI 协同决策 + 人工最终下单**。

## 设计理念：固定骨架 + AI 协同（外部 Agent 主力 + DeepSeek 快捷辅助）

系统不采用僵化写死的自动选股或自动流水线，而是把**纪律护栏和事实验证固定下来**，把**选股发散、策略共创与深度复盘交给 AI 协同完成**：

1. **固定底座与单股回测（确定性护栏与验证）**
   - **双轨彻底分屏隔离**：轨道 A（基本面+右侧波段主仓）与轨道 B（主线龙头小仓位隔离）独立管理标的池、仓位配额与复盘统计。
   - **策略护栏（防半山腰重仓 & 防刚回本就卖）**：左侧试错强制限制首仓 ≤ 1/3；止盈采用两段式保护（小比例回本减压仓 + 主仓强制绑定趋势/退潮条件）。
   - **单股策略回测引擎**：内置确定性回测（含 A 股 T+1、涨跌停与交易费率约束），针对具体个股快速验证策略胜率、回撤与历史买卖点。
   - **客观信号提示、全局信息聚合与交易账本**：盘中低频轮询、盘后扫描发信号；聚合隔夜全球市场、国内时事与行业领域新闻；手工记账 + 券商交割单导入沉淀真实操作记录。

2. **双模 AI 协同**
   - **主力外部 Agent（Antigravity / Codex）**：通过内置 **MCP Server** 与 **REST API** 直接读取实时事实包与新闻/外盘快照、调用单股回测、保存个股/宏观新闻综合研判并提交《策略草案》，承担日常主力选股、策略对话打磨与深度复盘。
   - **Web 端内置 DeepSeek API**：看盘与盯信号期间提供快捷即时问询、持仓核验、外盘与新闻催化速析及轻量参数微调。

## 文档索引

- [领域术语表 (CONTEXT)](./CONTEXT.md)
- [仓库工程协作与 Vespera UI 规范 (AGENTS)](./AGENTS.md)
- [MCP 接入指南 (Antigravity / Codex)](./docs/MCP_SETUP.md)
- [自主实现与审阅条目 (REVIEW_ITEMS)](./docs/REVIEW_ITEMS.md)
- [产品需求文档 (PRD)](./docs/PRD.md)
- [系统架构与模块设计](./docs/ARCHITECTURE.md)
- [架构与产品决策记录 (ADR)](./docs/adr/)
- [分阶段实施路线图](./docs/ROADMAP.md)
- [GitHub Issues 规格与切片看板](https://github.com/yx222yx/ashare-copilot/issues)

## 快速启动 (Windows)

1. 复制环境模板并填入你的 DeepSeek API Key（不填也能正常运行底座、回测与 MCP）：
   ```powershell
   Copy-Item .env.example .env
   ```
2. 一键启动前后端：
   ```powershell
   .\scripts\start-dev.ps1
   ```
   浏览器访问 `http://127.0.0.1:5173`；Antigravity / Codex 连接 MCP 服务详见 [MCP 接入指南](./docs/MCP_SETUP.md)。

## 隐私与公开仓库安全约定

本仓库为公开代码库，**严禁提交任何个人敏感信息**。以下内容已被 `.gitignore` 默认忽略：
- `.env`（DeepSeek API Key 等密钥）
- `data/`、`*.db`、`*.sqlite*`（本地持仓、交易计划、历史行情缓存与复盘数据库）
- `imports/`、`exports/`、`logs/`（个人券商交割单、导出报告与运行日志）

> **免责声明**：本系统仅作为个人交易纪律管理、公开数据分析与研究记录工具，不构成任何投资建议，也不包含任何自动实盘下单接口。
