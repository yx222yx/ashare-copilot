import { useMemo, useState, type FormEvent } from "react";
import {
  ArrowUpRight,
  Eraser,
  Eye,
  Pin,
  PinOff,
  Play,
  RotateCcw,
  StickyNote,
  Trash2,
} from "lucide-react";
import { api } from "../lib/api";
import { fmtDateTime, fmtMoney, fmtPct } from "../lib/format";
import type {
  BacktestPruneResponse,
  BacktestResultResponse,
  EntryCondition,
  PlanRead,
  StrategyRuleSpec,
  StrategyTemplateRead,
} from "../types/api";
import { ModalDialog } from "./ModalDialog";

interface BacktestPanelProps {
  symbol: string;
  strategies: StrategyTemplateRead[];
  selectedStrategyId: number | null;
  onSelectStrategy: (tpl: StrategyTemplateRead) => void;
  livePlan: PlanRead | null;
  draftPlan: PlanRead | null;
  backtestRuns: BacktestResultResponse[];
  activeBacktest: BacktestResultResponse | null;
  onSelectActiveBacktest: (run: BacktestResultResponse | null) => void;
  onRunsChanged: (runs: BacktestResultResponse[]) => void;
  onApplyRulesToDraft: (spec: StrategyRuleSpec, label: string) => void;
  onError: (msg: string | null) => void;
}

const FALLBACK_SPEC: StrategyRuleSpec = {
  entry_rules: [
    { type: "close_gt_ma", period: 20 },
    { type: "volume_gt_ma_vol", period: 5, multiplier: 1.2 },
  ],
  stop_loss: { type: "pct_below_entry", pct: 8 },
  relief_exit: { target_pct_above_entry: 8, reduce_ratio: 0.25 },
  core_exit: { type: "trailing_drawdown_pct", pct: 10 },
};

function describeEntryCondition(c: EntryCondition): string {
  switch (c.type) {
    case "close_gt_ma":
      return `收盘 > MA${c.period ?? 20}`;
    case "close_lt_ma":
      return `收盘 < MA${c.period ?? 20}`;
    case "ma_cross_above":
      return `MA${c.fast_period ?? 5} 上穿 MA${c.slow_period ?? 20}`;
    case "volume_gt_ma_vol":
      return `量 > ${c.multiplier ?? 1.2}×${c.period ?? 5}日均量`;
    case "price_in_range":
      return `价格区间 [${c.min_price ?? "—"}, ${c.max_price ?? "—"}]`;
    case "no_new_low":
      return `${c.period ?? 5}日不创新低`;
    case "drawdown_from_high":
      return `距${c.period ?? 20}日高点回撤 ≥ ${c.pct ?? 0}%`;
    default:
      return c.type;
  }
}

function sortRunsPinnedFirst(runs: BacktestResultResponse[]): BacktestResultResponse[] {
  return [...runs].sort((a, b) => {
    const pinDiff = Number(Boolean(b.is_pinned)) - Number(Boolean(a.is_pinned));
    if (pinDiff !== 0) return pinDiff;
    const timeDiff = b.created_at.localeCompare(a.created_at);
    if (timeDiff !== 0) return timeDiff;
    return b.id - a.id;
  });
}

export function BacktestPanel({
  symbol,
  strategies,
  selectedStrategyId,
  onSelectStrategy,
  livePlan,
  draftPlan,
  backtestRuns,
  activeBacktest,
  onSelectActiveBacktest,
  onRunsChanged,
  onApplyRulesToDraft,
  onError,
}: BacktestPanelProps) {
  const selectedStrategy =
    strategies.find((s) => s.id === selectedStrategyId) ?? strategies[0] ?? null;

  const [btStart, setBtStart] = useState(() => {
    const d = new Date();
    d.setFullYear(d.getFullYear() - 1);
    return d.toISOString().slice(0, 10);
  });
  const [btEnd, setBtEnd] = useState(() => new Date().toISOString().slice(0, 10));
  const [btCapital, setBtCapital] = useState(500000);
  const [btStopPct, setBtStopPct] = useState(8);
  const [btReliefPct, setBtReliefPct] = useState(8);
  const [btReliefRatio, setBtReliefRatio] = useState(0.25);
  const [btTrailingPct, setBtTrailingPct] = useState(10);
  const [btRunning, setBtRunning] = useState(false);

  // History selection, note, prune & delete modals
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [confirmDeleteRun, setConfirmDeleteRun] = useState<BacktestResultResponse | null>(null);
  const [confirmBatchOpen, setConfirmBatchOpen] = useState(false);
  const [noteRun, setNoteRun] = useState<BacktestResultResponse | null>(null);
  const [noteDraft, setNoteDraft] = useState("");
  const [pruneOpen, setPruneOpen] = useState(false);
  const [pruneKeepLatest, setPruneKeepLatest] = useState(5);
  const [prunePreview, setPrunePreview] = useState<BacktestPruneResponse | null>(null);
  const [busy, setBusy] = useState(false);

  const isMaCoreExit = selectedStrategy?.rule_spec.core_exit?.type === "close_lt_ma";
  const effectiveEntryRules = selectedStrategy?.rule_spec.entry_rules ?? FALLBACK_SPEC.entry_rules;

  const syncFormFromTemplate = (tpl: StrategyTemplateRead) => {
    onSelectStrategy(tpl);
    if (tpl.rule_spec.stop_loss?.pct != null) setBtStopPct(tpl.rule_spec.stop_loss.pct);
    if (tpl.rule_spec.relief_exit?.target_pct_above_entry != null) {
      setBtReliefPct(tpl.rule_spec.relief_exit.target_pct_above_entry);
    }
    setBtReliefRatio(tpl.rule_spec.relief_exit?.reduce_ratio ?? 0);
    if (tpl.rule_spec.core_exit?.pct != null) setBtTrailingPct(tpl.rule_spec.core_exit.pct);
  };

  const handleLoadRunParams = (run: BacktestResultResponse) => {
    setBtStart(run.start_date);
    setBtEnd(run.end_date);
    setBtCapital(run.initial_capital);
    if (run.rule_spec.stop_loss?.pct != null) setBtStopPct(run.rule_spec.stop_loss.pct);
    if (run.rule_spec.relief_exit?.target_pct_above_entry != null) {
      setBtReliefPct(run.rule_spec.relief_exit.target_pct_above_entry);
    }
    setBtReliefRatio(run.rule_spec.relief_exit?.reduce_ratio ?? 0);
    if (run.rule_spec.core_exit?.pct != null) setBtTrailingPct(run.rule_spec.core_exit.pct);
    const matchedTpl = strategies.find((s) => s.name === run.strategy_name);
    if (matchedTpl) onSelectStrategy(matchedTpl);
  };

  const handleRunBacktest = async (e: FormEvent) => {
    e.preventDefault();
    setBtRunning(true);
    onError(null);
    try {
      const baseSpec = selectedStrategy?.rule_spec ?? FALLBACK_SPEC;
      const spec: StrategyRuleSpec = {
        entry_rules: baseSpec.entry_rules,
        stop_loss: { type: "pct_below_entry", pct: btStopPct },
        relief_exit:
          btReliefRatio > 0
            ? { target_pct_above_entry: btReliefPct, reduce_ratio: btReliefRatio }
            : null,
        core_exit:
          baseSpec.core_exit?.type === "close_lt_ma"
            ? baseSpec.core_exit
            : { type: "trailing_drawdown_pct", pct: btTrailingPct },
      };
      const res = await api.runBacktest({
        symbol,
        start_date: btStart,
        end_date: btEnd,
        initial_capital: btCapital,
        plan_id: livePlan?.id ?? draftPlan?.id ?? null,
        strategy_name: selectedStrategy?.name ?? "自定义策略",
        rule_spec: spec,
      });
      onSelectActiveBacktest(res);
      onRunsChanged(sortRunsPinnedFirst([res, ...backtestRuns]));
    } catch (err) {
      onError(err instanceof Error ? err.message : "回测执行失败");
    } finally {
      setBtRunning(false);
    }
  };

  const handleTogglePin = async (run: BacktestResultResponse) => {
    setBusy(true);
    onError(null);
    try {
      const updated = await api.updateBacktest(run.id, { is_pinned: !run.is_pinned });
      const nextRuns = sortRunsPinnedFirst(
        backtestRuns.map((r) => (r.id === run.id ? updated : r))
      );
      onRunsChanged(nextRuns);
      if (activeBacktest?.id === run.id) onSelectActiveBacktest(updated);
    } catch (err) {
      onError(err instanceof Error ? err.message : "更新置顶状态失败");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveNote = async (e: FormEvent) => {
    e.preventDefault();
    if (!noteRun) return;
    setBusy(true);
    onError(null);
    try {
      const updated = await api.updateBacktest(noteRun.id, { note: noteDraft.trim() });
      const nextRuns = backtestRuns.map((r) => (r.id === noteRun.id ? updated : r));
      onRunsChanged(nextRuns);
      if (activeBacktest?.id === noteRun.id) onSelectActiveBacktest(updated);
      setNoteRun(null);
    } catch (err) {
      onError(err instanceof Error ? err.message : "保存备注失败");
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewPrune = async (keepLatestVal: number) => {
    setBusy(true);
    onError(null);
    try {
      const res = await api.pruneBacktests(symbol, keepLatestVal, true);
      setPrunePreview(res);
    } catch (err) {
      onError(err instanceof Error ? err.message : "预览清理失败");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmPrune = async () => {
    setBusy(true);
    onError(null);
    try {
      const res = await api.pruneBacktests(symbol, pruneKeepLatest, false);
      const removed = new Set(res.candidate_ids);
      const nextRuns = backtestRuns.filter((r) => !removed.has(r.id));
      onRunsChanged(nextRuns);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        for (const id of removed) next.delete(id);
        return next;
      });
      if (activeBacktest && removed.has(activeBacktest.id)) {
        onSelectActiveBacktest(nextRuns[0] ?? null);
      }
      setPruneOpen(false);
      setPrunePreview(null);
    } catch (err) {
      onError(err instanceof Error ? err.message : "执行清理失败");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmSingleDelete = async () => {
    if (!confirmDeleteRun) return;
    setBusy(true);
    onError(null);
    try {
      const deletedId = confirmDeleteRun.id;
      await api.deleteBacktest(deletedId);
      const nextRuns = backtestRuns.filter((r) => r.id !== deletedId);
      onRunsChanged(nextRuns);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        next.delete(deletedId);
        return next;
      });
      if (activeBacktest?.id === deletedId) {
        onSelectActiveBacktest(nextRuns[0] ?? null);
      }
      setConfirmDeleteRun(null);
    } catch (err) {
      onError(err instanceof Error ? err.message : "删除回测记录失败");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmBatchDelete = async () => {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    setBusy(true);
    onError(null);
    try {
      await api.batchDeleteBacktests(symbol, ids);
      const idSet = new Set(ids);
      const nextRuns = backtestRuns.filter((r) => !idSet.has(r.id));
      onRunsChanged(nextRuns);
      setSelectedIds(new Set());
      if (activeBacktest && idSet.has(activeBacktest.id)) {
        onSelectActiveBacktest(nextRuns[0] ?? null);
      }
      setConfirmBatchOpen(false);
    } catch (err) {
      onError(err instanceof Error ? err.message : "批量删除回测记录失败");
    } finally {
      setBusy(false);
    }
  };

  const allSelected = useMemo(
    () => backtestRuns.length > 0 && backtestRuns.every((r) => selectedIds.has(r.id)),
    [backtestRuns, selectedIds]
  );

  const toggleSelectAll = () => {
    if (allSelected) setSelectedIds(new Set());
    else setSelectedIds(new Set(backtestRuns.map((r) => r.id)));
  };

  const toggleSelectOne = (id: number) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  return (
    <section className="v-folio p-4 sm:p-5 flex flex-col gap-4">
      <div>
        <div className="v-kicker">Deterministic Price/Volume Simulation</div>
        <h2 className="m-0 text-base font-semibold">系统内置单股历史回测（T+1 / 一字涨跌停 / 费率）</h2>
      </div>

      {/* Backtest Runner Form */}
      <form
        onSubmit={handleRunBacktest}
        className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 v-well-md p-3.5"
      >
        <div className="sm:col-span-2 lg:col-span-3 flex flex-col gap-1.5">
          <label className="block text-xs font-medium">
            策略规则模板（来自策略工坊 · 含 Agent 同步策略）
          </label>
          <select
            value={selectedStrategy?.id ?? ""}
            onChange={(e) => {
              const found = strategies.find((s) => s.id === Number(e.target.value));
              if (found) syncFormFromTemplate(found);
            }}
            className="v-select"
          >
            {strategies.length === 0 ? (
              <option value="">默认趋势波段规则（策略库暂无模板）</option>
            ) : (
              strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  [{s.track}] {s.name} (v{s.version} · {s.source})
                </option>
              ))
            )}
          </select>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]" style={{ color: "var(--v-ink-2)" }}>
            <span style={{ color: "var(--v-ink-3)" }}>生效入场条件：</span>
            {effectiveEntryRules.map((cond, idx) => (
              <span
                key={idx}
                className="v-pill v-mono"
                style={{ backgroundColor: "var(--v-folio)", color: "var(--v-ink)" }}
              >
                {describeEntryCondition(cond)}
              </span>
            ))}
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium mb-1">起始日期</label>
          <input
            type="date"
            value={btStart}
            onChange={(e) => setBtStart(e.target.value)}
            className="v-input v-mono"
          />
        </div>
        <div>
          <label className="block text-xs font-medium mb-1">结束日期</label>
          <input
            type="date"
            value={btEnd}
            onChange={(e) => setBtEnd(e.target.value)}
            className="v-input v-mono"
          />
        </div>
        <div>
          <label className="block text-xs font-medium mb-1">初始资金 (¥)</label>
          <input
            type="number"
            step="0.01"
            min="0.01"
            value={btCapital}
            onChange={(e) => setBtCapital(Number(e.target.value))}
            className="v-input v-mono"
          />
        </div>
        <div>
          <label className="block text-xs font-medium mb-1">硬止损跌幅 (%)</label>
          <input
            type="number"
            step="any"
            min="1"
            max="40"
            value={btStopPct}
            onChange={(e) => setBtStopPct(Number(e.target.value))}
            className="v-input v-mono"
          />
        </div>
        <div>
          <label className="block text-xs font-medium mb-1">减压目标涨幅 (%)</label>
          <input
            type="number"
            step="any"
            min="0"
            max="50"
            value={btReliefPct}
            onChange={(e) => setBtReliefPct(Number(e.target.value))}
            className="v-input v-mono"
          />
        </div>
        <div>
          <label className="block text-xs font-medium mb-1">减压比例 (0~0.35)</label>
          <input
            type="number"
            step="any"
            min="0"
            max="0.35"
            value={btReliefRatio}
            onChange={(e) => setBtReliefRatio(Number(e.target.value))}
            className="v-input v-mono"
          />
        </div>
        <div>
          <label className="block text-xs font-medium mb-1">
            主仓移动回撤 (%)
            {isMaCoreExit && (
              <span className="ml-1 font-normal" style={{ color: "var(--v-ink-3)" }}>
                (模板使用跌破 MA{selectedStrategy?.rule_spec.core_exit?.period ?? 20} 退出)
              </span>
            )}
          </label>
          <input
            type="number"
            step="any"
            min="1"
            max="40"
            value={btTrailingPct}
            disabled={isMaCoreExit}
            onChange={(e) => setBtTrailingPct(Number(e.target.value))}
            className="v-input v-mono"
          />
        </div>
        <div className="sm:col-span-2 flex items-end justify-end pt-1">
          <button type="submit" disabled={btRunning} className="v-btn v-btn--primary">
            <Play size={14} />
            <span>{btRunning ? "回测计算中…" : "运行单股回测"}</span>
          </button>
        </div>
      </form>

      {/* Visual Backtest History Manager */}
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="m-0 text-sm font-semibold">历史回测记录 ({backtestRuns.length})</h3>
            {activeBacktest && (
              <span className="text-xs v-mono" style={{ color: "var(--v-ink-3)" }}>
                当前图上叠加：#{activeBacktest.id} {activeBacktest.strategy_name}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {activeBacktest && (
              <button
                type="button"
                onClick={() => onSelectActiveBacktest(null)}
                className="v-btn v-btn--neutral text-xs"
                style={{ padding: "4px 9px" }}
              >
                清除图上买卖点
              </button>
            )}
            {backtestRuns.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setPruneOpen(true);
                  handlePreviewPrune(pruneKeepLatest);
                }}
                className="v-btn v-btn--neutral text-xs"
                style={{ padding: "4px 9px" }}
              >
                <Eraser size={13} />
                <span>清理旧记录</span>
              </button>
            )}
            {selectedIds.size > 0 && (
              <button
                type="button"
                onClick={() => setConfirmBatchOpen(true)}
                className="v-btn v-btn--warn text-xs"
                style={{ padding: "4px 10px" }}
              >
                <Trash2 size={13} />
                <span>批量删除 ({selectedIds.size})</span>
              </button>
            )}
          </div>
        </div>

        {backtestRuns.length === 0 ? (
          <div className="v-well-md p-3 text-xs" style={{ color: "var(--v-ink-3)" }}>
            暂无该标的的历史回测记录，可在上方点击“运行单股回测”生成。
          </div>
        ) : (
          <div className="v-table-wrap max-h-64" tabIndex={0} role="region" aria-label="历史回测记录列表">
            <table className="v-table-dense">
              <thead>
                <tr>
                  <th style={{ width: "32px" }}>
                    <input
                      type="checkbox"
                      aria-label="全选历史回测"
                      checked={allSelected}
                      onChange={toggleSelectAll}
                    />
                  </th>
                  <th>ID / 策略名 / 备注</th>
                  <th>回测区间</th>
                  <th className="num">总收益</th>
                  <th className="num">最大回撤</th>
                  <th className="num">胜率</th>
                  <th className="num">笔数</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {backtestRuns.map((run) => {
                  const isActive = activeBacktest?.id === run.id;
                  const pinned = Boolean(run.is_pinned);
                  return (
                    <tr
                      key={run.id}
                      style={{
                        backgroundColor: isActive ? "var(--v-accent-soft)" : undefined,
                      }}
                    >
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`选择回测 #${run.id}`}
                          checked={selectedIds.has(run.id)}
                          onChange={() => toggleSelectOne(run.id)}
                        />
                      </td>
                      <td>
                        <div className="font-medium text-xs flex items-center gap-1">
                          {pinned && (
                            <Pin
                              size={11}
                              style={{ color: "var(--v-accent)" }}
                              aria-label="已置顶"
                            />
                          )}
                          <span className="v-mono" style={{ color: "var(--v-ink-3)" }}>
                            #{run.id}
                          </span>
                          <span>{run.strategy_name}</span>
                        </div>
                        <div className="text-[11px] v-mono" style={{ color: "var(--v-ink-3)" }}>
                          {fmtDateTime(run.created_at)}
                          {run.note ? ` · ${run.note}` : ""}
                        </div>
                      </td>
                      <td className="v-mono text-xs whitespace-nowrap">
                        {run.start_date} ~ {run.end_date}
                      </td>
                      <td
                        className="num font-semibold"
                        style={{
                          color:
                            run.metrics.total_return_pct >= 0
                              ? "var(--v-err)"
                              : "var(--v-teal-text)",
                        }}
                      >
                        {fmtPct(run.metrics.total_return_pct)}
                      </td>
                      <td className="num" style={{ color: "var(--v-orange-text)" }}>
                        {run.metrics.max_drawdown_pct.toFixed(2)}%
                      </td>
                      <td className="num">{run.metrics.win_rate_pct.toFixed(1)}%</td>
                      <td className="num">{run.metrics.trade_count}</td>
                      <td>
                        <div className="flex items-center gap-1 whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => onSelectActiveBacktest(run)}
                            className={`v-btn text-[11px] ${isActive ? "v-btn--primary" : "v-btn--neutral"}`}
                            style={{ padding: "3px 7px" }}
                            title="在 K 线图上查看并展开详情"
                          >
                            <Eye size={12} />
                            <span>{isActive ? "查看中" : "查看"}</span>
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleTogglePin(run)}
                            className="v-btn v-btn--neutral text-[11px]"
                            style={{
                              padding: "3px 6px",
                              color: pinned ? "var(--v-accent)" : undefined,
                            }}
                            title={pinned ? "取消置顶" : "置顶此记录（清理旧记录时自动保留）"}
                            aria-label={pinned ? `取消置顶 #${run.id}` : `置顶 #${run.id}`}
                          >
                            {pinned ? <PinOff size={12} /> : <Pin size={12} />}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setNoteRun(run);
                              setNoteDraft(run.note ?? "");
                            }}
                            className="v-btn v-btn--neutral text-[11px]"
                            style={{ padding: "3px 6px" }}
                            title="编辑备注"
                            aria-label={`备注 #${run.id}`}
                          >
                            <StickyNote size={12} />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleLoadRunParams(run)}
                            className="v-btn v-btn--neutral text-[11px]"
                            style={{ padding: "3px 7px" }}
                            title="将该次回测参数回填至上方表单"
                          >
                            <RotateCcw size={12} />
                            <span>回填</span>
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              onApplyRulesToDraft(run.rule_spec, `#${run.id} ${run.strategy_name}`)
                            }
                            className="v-btn v-btn--neutral text-[11px]"
                            style={{ padding: "3px 7px" }}
                            title="显式将此次回测规则载入右侧计划草案"
                          >
                            <ArrowUpRight size={12} />
                            <span>应用到草案</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteRun(run)}
                            className="v-btn v-btn--neutral text-[11px]"
                            style={{ padding: "3px 6px", color: "var(--v-err)" }}
                            title="删除此回测记录"
                            aria-label={`删除回测 #${run.id}`}
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Selected Backtest Detail KPIs & Trades */}
      {activeBacktest && (
        <div className="flex flex-col gap-3 pt-1" style={{ borderTop: "1px solid var(--v-rule)" }}>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
            {[
              {
                label: "策略总收益",
                val: fmtPct(activeBacktest.metrics.total_return_pct),
                color:
                  activeBacktest.metrics.total_return_pct >= 0
                    ? "var(--v-err)"
                    : "var(--v-teal-text)",
              },
              {
                label: "买入持有基准",
                val: fmtPct(activeBacktest.metrics.benchmark_return_pct),
                color: "var(--v-ink)",
              },
              {
                label: "最大回撤",
                val: `${activeBacktest.metrics.max_drawdown_pct.toFixed(2)}%`,
                color: "var(--v-orange-text)",
              },
              {
                label: "胜率",
                val: `${activeBacktest.metrics.win_rate_pct.toFixed(1)}%`,
                color: "var(--v-accent)",
              },
              {
                label: "盈亏比",
                val:
                  activeBacktest.metrics.profit_factor != null
                    ? activeBacktest.metrics.profit_factor.toFixed(2)
                    : "—",
                color: "var(--v-ink)",
              },
              {
                label: "卖出笔数/费",
                val: `${activeBacktest.metrics.trade_count} / ¥${activeBacktest.metrics.total_fees.toFixed(0)}`,
                color: "var(--v-ink-2)",
              },
            ].map((kpi) => (
              <div key={kpi.label} className="v-well-md p-2.5">
                <div className="text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                  {kpi.label}
                </div>
                <div className="v-mono text-sm font-bold mt-0.5" style={{ color: kpi.color }}>
                  {kpi.val}
                </div>
              </div>
            ))}
          </div>

          {activeBacktest.trades.length === 0 ? (
            <div className="v-well-md p-3 text-xs" style={{ color: "var(--v-ink-2)" }}>
              当前区间未触发符合条件的买卖成交（若为高价股，请确认回测初始资金是否足够买入至少 1 手 100 股）。
            </div>
          ) : (
            <div className="v-table-wrap max-h-60" tabIndex={0} role="region" aria-label="回测逐笔交易">
              <table className="v-table-dense">
                <thead>
                  <tr>
                    <th>日期</th>
                    <th>方向</th>
                    <th>触发原因</th>
                    <th className="num">价格</th>
                    <th className="num">股数</th>
                    <th className="num">单笔收益</th>
                  </tr>
                </thead>
                <tbody>
                  {activeBacktest.trades.map((t, idx) => (
                    <tr key={idx}>
                      <td className="v-mono text-xs">{t.trade_date}</td>
                      <td>
                        <span
                          className="v-pill text-[11px]"
                          style={{
                            backgroundColor:
                              t.side === "BUY" ? "var(--v-err-soft)" : "var(--v-teal-soft)",
                            color: t.side === "BUY" ? "var(--v-err)" : "var(--v-teal-text)",
                          }}
                        >
                          {t.side}
                        </span>
                      </td>
                      <td className="text-xs">{t.reason}</td>
                      <td className="num">{fmtMoney(t.price)}</td>
                      <td className="num">{t.shares}</td>
                      <td
                        className="num"
                        style={{
                          color:
                            t.return_pct == null
                              ? "var(--v-ink-3)"
                              : t.return_pct >= 0
                                ? "var(--v-err)"
                                : "var(--v-teal-text)",
                        }}
                      >
                        {t.return_pct != null ? fmtPct(t.return_pct) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Modal: Edit Note */}
      <ModalDialog
        open={noteRun != null}
        onClose={() => setNoteRun(null)}
        title={`编辑回测 #${noteRun?.id ?? ""} 备注`}
        subtitle={noteRun?.strategy_name ?? ""}
      >
        <form onSubmit={handleSaveNote} className="flex flex-col gap-3 text-xs">
          <div>
            <label className="block mb-1 font-medium">备注内容（最多 200 字）</label>
            <textarea
              rows={3}
              maxLength={200}
              value={noteDraft}
              onChange={(e) => setNoteDraft(e.target.value)}
              placeholder="如：MA5/30 胜率高但回撤偏大，仅作基线参考"
              className="v-textarea"
              autoFocus
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setNoteRun(null)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={busy} className="v-btn v-btn--primary">
              {busy ? "保存中…" : "保存备注"}
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* Modal: Previewable Prune Old Runs */}
      <ModalDialog
        open={pruneOpen}
        onClose={() => {
          setPruneOpen(false);
          setPrunePreview(null);
        }}
        title={`预览式清理 ${symbol} 旧回测记录`}
        subtitle="已置顶的回测记录会自动跳过保护，仅清理较早的未置顶记录。"
      >
        <div className="flex flex-col gap-3 text-xs">
          <div className="flex items-end gap-2">
            <div className="flex-1">
              <label className="block mb-1 font-medium">保留最新未置顶条数</label>
              <input
                type="number"
                min={0}
                max={100}
                value={pruneKeepLatest}
                onChange={(e) => setPruneKeepLatest(Math.max(0, Number(e.target.value)))}
                className="v-input v-mono"
              />
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => handlePreviewPrune(pruneKeepLatest)}
              className="v-btn v-btn--neutral"
            >
              刷新预览
            </button>
          </div>

          {prunePreview && (
            <div className="v-well-md p-3 flex flex-col gap-1 v-mono">
              <div>
                预计清理：<strong>{prunePreview.candidate_count}</strong> 条旧记录
              </div>
              <div style={{ color: "var(--v-ink-2)" }}>
                已自动保护置顶记录：{prunePreview.skipped_pinned_count} 条
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => {
                setPruneOpen(false);
                setPrunePreview(null);
              }}
              className="v-btn v-btn--neutral"
            >
              取消
            </button>
            <button
              type="button"
              disabled={busy || !prunePreview || prunePreview.candidate_count === 0}
              onClick={handleConfirmPrune}
              className="v-btn v-btn--warn"
            >
              {busy
                ? "清理中…"
                : `确认清理 ${prunePreview?.candidate_count ?? 0} 条`}
            </button>
          </div>
        </div>
      </ModalDialog>

      {/* Modal: Confirm Single Delete */}
      <ModalDialog
        open={confirmDeleteRun != null}
        onClose={() => setConfirmDeleteRun(null)}
        title={`删除回测记录 #${confirmDeleteRun?.id ?? ""}`}
        subtitle={`确认永久删除「${confirmDeleteRun?.strategy_name ?? ""}」（${confirmDeleteRun?.start_date ?? ""} ~ ${confirmDeleteRun?.end_date ?? ""}）吗？`}
      >
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={() => setConfirmDeleteRun(null)}
            className="v-btn v-btn--neutral"
          >
            取消
          </button>
          <button
            type="button"
            onClick={handleConfirmSingleDelete}
            disabled={busy}
            className="v-btn v-btn--warn"
          >
            {busy ? "删除中…" : "确认删除"}
          </button>
        </div>
      </ModalDialog>

      {/* Modal: Confirm Batch Delete */}
      <ModalDialog
        open={confirmBatchOpen}
        onClose={() => setConfirmBatchOpen(false)}
        title={`批量删除 ${selectedIds.size} 条回测记录`}
        subtitle="删除后不可恢复，若包含当前图上叠加的回测记录，将同步清理买卖点标记。"
      >
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={() => setConfirmBatchOpen(false)}
            className="v-btn v-btn--neutral"
          >
            取消
          </button>
          <button
            type="button"
            onClick={handleConfirmBatchDelete}
            disabled={busy}
            className="v-btn v-btn--warn"
          >
            {busy ? "批量删除中…" : `确认删除 ${selectedIds.size} 条`}
          </button>
        </div>
      </ModalDialog>
    </section>
  );
}
