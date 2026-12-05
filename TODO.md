# TODO — ashare-copilot 初版待迭代清单

记录初版上线后收集到的改进与新增需求，与 GitHub Issues (`yx222yx/ashare-copilot`) 同步维护，暂未排期实施。

---

## 待办事项

- [x] **账本支持存量老持仓初始化、误录成交修正及锁计划前提示**（[#11](https://github.com/yx222yx/ashare-copilot/issues/11)）
  - **历史老持仓初始化**：手工记账 / 交割单导入时支持勾选「存量老持仓建仓」并同步创建或关联 `ACTIVE` 计划，避免被误记为 `UNPLANNED_BUY`（计划外买入）。
  - **误录成交修正 / 重绑计划**：支持对误录成交进行受控更正、撤销或重新绑定 `plan_id`，同步处理误生成的偏离记录；**重点覆盖“旧计划结案后锁定新计划时，持仓成交记录仍绑在已结案 `plan_id` 且新计划停留在 `LOCKED` 无法激活为 `ACTIVE`”的迁移接管场景**。
  - **录单前置提示**：在「快速手工记账」输入标的代码后实时提示当前是否已有 `LOCKED` / `ACTIVE` 计划，无前置计划时提示并支持一键跳转锁计划。

- [x] **新增 A 股大盘详情与行业/概念板块详情页面**（[#12](https://github.com/yx222yx/ashare-copilot/issues/12)）
  - **A 股大盘详情**：展示上证、深证、创业板、科创 50、沪深 300、中证 1000 等宽基指数实时表现与走势，以及两市成交额、涨跌家数分布、涨跌停数量等市场广度指标。
  - **行业/概念板块详情**：展示板块涨跌幅与资金净流入排行（严格保留 `SectorFlow.measure` 主力/全市场口径区分），支持展开查看板块领涨/领跌成分股，并一键跳转个股详情或加入 Track A / B 自选池。
  - **导航与接口**：扩展后端市场/板块详情缓存接口与前端 Vespera 导航入口（兼容 `390px` 窄屏与暗色/亮色主题）。

- [x] **新增按日期记录与查看的 AI 复盘文本档案模块**（[#13](https://github.com/yx222yx/ashare-copilot/issues/13)）
  - **复盘档案存储**：新增按复盘日期（`review_date` / 周期类型）保存复盘摘要、核心偏离归因与完整 Markdown 正文的持久化模型和 CRUD API，兼容 Antigravity / Codex / DeepSeek 与人工批注。
  - **MCP 工具回写**：在 `mcp_server.py` 新增复盘保存/查询工具（如 `save_trade_review`、`list_trade_reviews`），外部 Agent 读取 `get_review_context` 分析完后可直接存档当日/周期复盘。
  - **按日期浏览界面**：在页面按日期分组/日历检索与渲染复盘全文，支持筛选来源及触发 DeepSeek 生成复盘草稿。

- [x] **新增可视化与 Agent 协同的策略设计与管理模块**（[#14](https://github.com/yx222yx/ashare-copilot/issues/14)）
  - **策略库与版本化模型**：将当前前端硬编码的 `BACKTEST_PRESETS` 升级为持久化的跨标的策略定义库（适用轨道、核心思路、结构化 `StrategyRuleSpec`、来源与变更说明）。
  - **页面可视化策略设计**：提供独立的策略设计与管理页，可在页面上新建/复制/编辑策略规则节点与四线风控参数，并一键套用到单股回测或个股交易计划草案。
  - **外部 Agent 双向同步**：暴露 MCP 策略读写工具（如 `list_strategy_templates`、`upsert_strategy_template`），通过外部 Agent 调整好策略参数后可在 Web 页面直接查看与验证。

- [ ] **修复已有持仓计划时 UI 隐藏待确认 `Strategy Draft` 及锁定按钮的问题**（[#15](https://github.com/yx222yx/ashare-copilot/issues/15)）
  - **解除前端隐藏限制**：`StockDetailPage.tsx` 移除 `draftPlan && !livePlan` 中的 `!livePlan` 条件，当已有 `ACTIVE` / `LOCKED` 计划时仍展示待确认草案列表（支持多草案切换、加载到编辑器、丢弃或确认）。
  - **支持持仓计划替换锁定**：后端 `lock_plan` 支持替换同标的现有生效计划（配额校验扣除被替换计划额度，并承接或平滑迁移原持仓关联），避免因重复计提额度导致无法锁定。
