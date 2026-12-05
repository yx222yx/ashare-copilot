import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ArrowLeftRight, Bot, Lock, Play, RefreshCw, Sparkles, XCircle } from "lucide-react";
import { api } from "../lib/api";
import { fmtCompactMoney, fmtDateTime, fmtMoney, fmtPct, fmtRatioPct } from "../lib/format";
import type {
  AnalysisRead,
  BacktestResultResponse,
  CatalystHighlight,
  DailyBar,
  FinancialSummary,
  Guidance,
  PlanRead,
  StockQuote,
  StrategyRuleSpec,
  StrategyTemplateRead,
  Track,
  WatchlistRead,
} from "../types/api";
import { DeepSeekDrawer } from "../components/DeepSeekDrawer";
import { GuidanceBadge, LeftTrialBadge, PlanStatusBadge, TrackBadge } from "../components/GuidanceBadge";
import { ModalDialog } from "../components/ModalDialog";
import { StockKlineChart } from "../components/StockKlineChart";

interface StockDetailPageProps {
  symbol: string;
  theme: "light" | "dark";
  initialStrategyId?: number | null;
  onSwitchSymbol: (symbol: string) => void;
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

export function StockDetailPage({ symbol, theme, initialStrategyId, onSwitchSymbol }: StockDetailPageProps) {
  const [emptyInput, setEmptyInput] = useState("");
  const [quote, setQuote] = useState<StockQuote | null>(null);
  const [bars, setBars] = useState<DailyBar[]>([]);
  const [financials, setFinancials] = useState<FinancialSummary[]>([]);
  const [watchItem, setWatchItem] = useState<WatchlistRead | null>(null);
  const [plans, setPlans] = useState<PlanRead[]>([]);
  const [guidance, setGuidance] = useState<Guidance | null>(null);
  const [analyses, setAnalyses] = useState<AnalysisRead[]>([]);
  const [highlights, setHighlights] = useState<CatalystHighlight[]>([]);
  const [strategies, setStrategies] = useState<StrategyTemplateRead[]>([]);
  const [selectedStrategyId, setSelectedStrategyId] = useState<number | null>(initialStrategyId ?? null);
  const [backtestRuns, setBacktestRuns] = useState<BacktestResultResponse[]>([]);
  const [activeBacktest, setActiveBacktest] = useState<BacktestResultResponse | null>(null);

  const [loading, setLoading] = useState(true);
  const [refreshingMarket, setRefreshingMarket] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Backtest Form State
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

  // Draft / Plan Form State
  const [draftName, setDraftName] = useState("");
  const [draftTrack, setDraftTrack] = useState<Track>("A");
  const [isLeftTrial, setIsLeftTrial] = useState(false);
  const [plannedPos, setPlannedPos] = useState(0.2);
  const [firstTranche, setFirstTranche] = useState(0.1);
  const [entryLow, setEntryLow] = useState("");
  const [entryHigh, setEntryHigh] = useState("");
  const [stopLossPrice, setStopLossPrice] = useState("");
  const [logicStopText, setLogicStopText] = useState("");
  const [reliefPrice, setReliefPrice] = useState("");
  const [reliefRatio, setReliefRatio] = useState("0.25");
  const [coreExitText, setCoreExitText] = useState("跌破 MA20 或主线板块确认退潮时离场");
  const [trailingPct, setTrailingPct] = useState("10");
  const [thesis, setThesis] = useState("");
  const [savingPlan, setSavingPlan] = useState(false);

  // Track Switch Modal
  const [switchOpen, setSwitchOpen] = useState(false);
  const [switchTarget, setSwitchTarget] = useState<Track>("A");
  const [switchReason, setSwitchReason] = useState("");

  const populateDraftForm = useCallback((p: PlanRead | null, stockName: string, w: WatchlistRead | null) => {
    if (p) {
      setDraftName(p.name);
      setDraftTrack(p.track);
      setIsLeftTrial(p.is_left_trial);
      setPlannedPos(p.planned_position_ratio);
      setFirstTranche(p.first_tranche_ratio);
      setEntryLow(p.entry_low != null ? String(p.entry_low) : "");
      setEntryHigh(p.entry_high != null ? String(p.entry_high) : "");
      setStopLossPrice(p.stop_loss_price != null ? String(p.stop_loss_price) : "");
      setLogicStopText(p.logic_stop_text || "");
      setReliefPrice(p.relief_exit_price != null ? String(p.relief_exit_price) : "");
      setReliefRatio(p.relief_exit_ratio != null ? String(p.relief_exit_ratio) : "0.25");
      setCoreExitText(p.core_exit_rule_text || "跌破 MA20 或主线退潮时离场");
      setTrailingPct(p.trailing_drawdown_pct != null ? String(p.trailing_drawdown_pct) : "10");
      setThesis(p.thesis || "");
    } else {
      setDraftName(stockName || symbol);
      setDraftTrack(w?.track ?? "A");
      setIsLeftTrial(w?.is_left_trial ?? false);
      setPlannedPos(0.15);
      setFirstTranche(w?.is_left_trial ? 0.05 : 0.15);
    }
  }, [symbol]);

  const applyTemplateParams = useCallback((tpl: StrategyTemplateRead, syncDraft: boolean) => {
    setSelectedStrategyId(tpl.id);
    if (tpl.rule_spec.stop_loss?.pct != null) setBtStopPct(tpl.rule_spec.stop_loss.pct);
    if (tpl.rule_spec.relief_exit?.target_pct_above_entry != null) {
      setBtReliefPct(tpl.rule_spec.relief_exit.target_pct_above_entry);
    }
    setBtReliefRatio(tpl.rule_spec.relief_exit?.reduce_ratio ?? 0);
    if (tpl.rule_spec.core_exit?.pct != null) setBtTrailingPct(tpl.rule_spec.core_exit.pct);

    if (syncDraft) {
      setDraftTrack(tpl.track);
      setIsLeftTrial(tpl.is_left_trial);
      setPlannedPos(tpl.default_planned_position_ratio);
      setFirstTranche(tpl.default_first_tranche_ratio);
      setCoreExitText(tpl.default_core_exit_rule_text);
      if (tpl.rule_spec.core_exit?.pct != null) setTrailingPct(String(tpl.rule_spec.core_exit.pct));
      if (tpl.rule_spec.relief_exit?.reduce_ratio != null) {
        setReliefRatio(String(tpl.rule_spec.relief_exit.reduce_ratio));
      }
    }
  }, []);

  const loadAll = useCallback(
    async (refreshMarket = false) => {
      if (!symbol) {
        setLoading(false);
        return;
      }
      if (refreshMarket) setRefreshingMarket(true);
      else setLoading(true);
      setError(null);
      try {
        const [watchListAll, symbolPlans, symbolAnalyses, hlMap, runs, stratList] = await Promise.all([
          api.listWatchlist(),
          api.listPlans({ symbol }),
          api.listAnalyses(symbol, 15),
          api.getCatalystHighlights(),
          api.listBacktests(symbol, 10),
          api.listStrategies().catch(() => [] as StrategyTemplateRead[]),
        ]);
        const matchedWatch = watchListAll.find((w) => w.symbol === symbol) ?? null;
        setWatchItem(matchedWatch);
        setPlans(symbolPlans);
        setAnalyses(symbolAnalyses);
        setHighlights(hlMap[symbol] ?? []);
        setBacktestRuns(runs);
        setStrategies(stratList);
        if (runs.length > 0 && !activeBacktest) {
          setActiveBacktest(runs[0]);
        }

        const [qRes, bRes, fRes] = await Promise.allSettled([
          api.getQuote(symbol, refreshMarket),
          api.getBars(symbol, 365, refreshMarket),
          api.getFinancials(symbol, refreshMarket),
        ]);
        const qVal = qRes.status === "fulfilled" ? qRes.value : null;
        setQuote(qVal);
        setBars(bRes.status === "fulfilled" ? bRes.value : []);
        setFinancials(fRes.status === "fulfilled" ? fRes.value : []);

        const liveOrDraft =
          symbolPlans.find((p) => p.status === "ACTIVE" || p.status === "LOCKED") ??
          symbolPlans.find((p) => p.status === "DRAFT") ??
          null;
        populateDraftForm(liveOrDraft, qVal?.name ?? matchedWatch?.name ?? symbol, matchedWatch);

        if (stratList.length > 0) {
          const picked =
            stratList.find((s) => s.id === (initialStrategyId ?? selectedStrategyId)) ?? stratList[0];
          applyTemplateParams(picked, !liveOrDraft);
        }

        try {
          const g = await api.getGuidance(symbol);
          setGuidance(g);
        } catch {
          setGuidance(null);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "加载个股详情失败");
      } finally {
        setLoading(false);
        setRefreshingMarket(false);
      }
    },
    [symbol, activeBacktest, populateDraftForm, initialStrategyId, selectedStrategyId, applyTemplateParams]
  );

  useEffect(() => {
    setActiveBacktest(null);
    loadAll(false);
  }, [symbol, initialStrategyId]); // eslint-disable-line react-hooks/exhaustive-deps

  const livePlan = plans.find((p) => p.status === "ACTIVE" || p.status === "LOCKED") ?? null;
  const draftPlan = plans.find((p) => p.status === "DRAFT") ?? null;
  const selectedStrategy = strategies.find((s) => s.id === selectedStrategyId) ?? strategies[0] ?? null;

  const handleRunBacktest = async (e: FormEvent) => {
    e.preventDefault();
    setBtRunning(true);
    setError(null);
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
      setActiveBacktest(res);
      setBacktestRuns((prev) => [res, ...prev]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "回测执行失败");
    } finally {
      setBtRunning(false);
    }
  };

  const handleSaveDraft = async (andLock = false) => {
    setSavingPlan(true);
    setError(null);
    try {
      const saved = await api.saveDraft({
        id: draftPlan?.id,
        symbol,
        name: draftName.trim() || quote?.name || symbol,
        track: draftTrack,
        is_left_trial: isLeftTrial,
        planned_position_ratio: plannedPos,
        first_tranche_ratio: firstTranche,
        entry_low: entryLow ? Number(entryLow) : null,
        entry_high: entryHigh ? Number(entryHigh) : null,
        stop_loss_price: stopLossPrice ? Number(stopLossPrice) : null,
        logic_stop_text: logicStopText,
        relief_exit_price: reliefPrice ? Number(reliefPrice) : null,
        relief_exit_ratio: reliefRatio ? Number(reliefRatio) : null,
        core_exit_rule_text: coreExitText,
        trailing_drawdown_pct: trailingPct ? Number(trailingPct) : null,
        rule_spec_json: activeBacktest?.rule_spec ?? selectedStrategy?.rule_spec ?? FALLBACK_SPEC,
        thesis,
        source: "manual",
      });
      if (andLock) {
        await api.lockPlan(saved.id);
      }
      await loadAll(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存/锁定计划失败");
    } finally {
      setSavingPlan(false);
    }
  };

  const handleLockExistingDraft = async (id: number) => {
    setSavingPlan(true);
    setError(null);
    try {
      await api.lockPlan(id);
      await loadAll(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "锁定草案失败");
    } finally {
      setSavingPlan(false);
    }
  };

  const handleClosePlan = async (id: number) => {
    setSavingPlan(true);
    setError(null);
    try {
      await api.closePlan(id);
      await loadAll(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "结案失败");
    } finally {
      setSavingPlan(false);
    }
  };

  const handleSwitchTrack = async (e: FormEvent) => {
    e.preventDefault();
    setSavingPlan(true);
    setError(null);
    try {
      await api.switchTrack(symbol, switchTarget, switchReason.trim());
      setSwitchOpen(false);
      setSwitchReason("");
      await loadAll(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "改轨失败");
    } finally {
      setSavingPlan(false);
    }
  };

  if (!symbol) {
    return (
      <div className="v-folio p-6 flex flex-col gap-3 max-w-xl">
        <div className="v-kicker">Stock Plan & Backtest</div>
        <h1 className="m-0 text-xl font-bold">尚未选定标的</h1>
        <p className="m-0 text-sm" style={{ color: "var(--v-ink-2)" }}>
          当前账本无持仓且标的池为空。请输入 6 位 A 股代码打开个股详情与计划页，或从「大盘板块」/「标的池」点击任意标的进入。
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const cleaned = emptyInput.trim();
            if (/^(?:[03468][0-9]{5}|92[0-9]{4})$/.test(cleaned)) {
              onSwitchSymbol(cleaned);
            }
          }}
          className="flex items-center gap-2 mt-1"
        >
          <input
            value={emptyInput}
            onChange={(e) => setEmptyInput(e.target.value)}
            placeholder="输入6位A股代码"
            className="v-input v-mono"
            style={{ maxWidth: "180px" }}
          />
          <button type="submit" className="v-btn v-btn--primary">
            打开个股
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      {/* Stock Header */}
      <div className="v-folio p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="m-0 text-xl sm:text-2xl font-bold">
              {quote?.name ?? watchItem?.name ?? symbol}
            </h1>
            <span className="v-mono text-sm" style={{ color: "var(--v-ink-3)" }}>
              {symbol}
            </span>
            {watchItem && <TrackBadge track={watchItem.track} />}
            {livePlan && <PlanStatusBadge status={livePlan.status} />}
            {guidance && <GuidanceBadge state={guidance.guidance_state} />}
            {(livePlan?.is_left_trial || watchItem?.is_left_trial) && <LeftTrialBadge />}
          </div>
          <div className="mt-1.5 flex flex-wrap items-baseline gap-4 v-mono text-sm">
            <span className="text-lg font-bold">
              {quote ? `¥${fmtMoney(quote.price)}` : "价格待刷新"}
            </span>
            {quote?.change_pct != null && (
              <span
                className="font-semibold"
                style={{
                  color: quote.change_pct >= 0 ? "var(--v-err)" : "var(--v-teal-text)",
                }}
              >
                {fmtPct(quote.change_pct)}
              </span>
            )}
            {guidance && (
              <span className="text-xs" style={{ color: "var(--v-ink-2)" }}>
                MA5 {fmtMoney(guidance.ma5)} · MA10 {fmtMoney(guidance.ma10)} · MA20 {fmtMoney(guidance.ma20)}
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => loadAll(true)}
            disabled={refreshingMarket}
            className="v-btn v-btn--neutral"
          >
            <RefreshCw size={14} className={refreshingMarket ? "animate-spin" : ""} />
            <span>{refreshingMarket ? "刷新中…" : "刷新行情"}</span>
          </button>
          <button
            type="button"
            onClick={() => {
              const cur = watchItem?.track ?? livePlan?.track ?? "A";
              setSwitchTarget(cur === "A" ? "B" : "A");
              setSwitchOpen(true);
            }}
            className="v-btn v-btn--neutral"
          >
            <ArrowLeftRight size={14} />
            <span>改轨</span>
          </button>
          <button type="button" onClick={() => setDrawerOpen(true)} className="v-btn v-btn--primary">
            <Bot size={15} />
            <span>DeepSeek 快捷问询</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="v-callout v-callout--alert text-sm">
          <span>{error}</span>
        </div>
      )}

      {highlights.length > 0 && (
        <div className="v-callout v-callout--insight text-xs items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <Sparkles size={14} style={{ color: "var(--v-accent)" }} />
            <span>
              关联催化简报（仅供复核，不自动改写计划）：{highlights.map((h) => h.title).join(" ｜ ")}
            </span>
          </div>
        </div>
      )}

      {loading ? (
        <div className="v-folio p-8 text-center text-sm" style={{ color: "var(--v-ink-3)" }}>
          正在加载 K 线、财务与策略记录…
        </div>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
          {/* Left 8 Cols: K-Line + Backtest + Financials */}
          <div className="xl:col-span-8 flex flex-col gap-5">
            <section className="v-folio p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                <h2 className="m-0 text-base font-semibold">日线走势 · 策略线叠加与回测买卖点</h2>
                <span className="text-xs" style={{ color: "var(--v-ink-3)" }}>
                  红涨青跌（Vespera 语义） · 蓝紫买区 · 暖橙止损
                </span>
              </div>
              <StockKlineChart
                bars={bars}
                activePlan={livePlan ?? draftPlan}
                backtestTrades={activeBacktest?.trades ?? []}
                theme={theme}
              />
            </section>

            {/* Built-in Single-Stock Backtester */}
            <section className="v-folio p-4 sm:p-5 flex flex-col gap-4">
              <div>
                <div className="v-kicker">Deterministic Price/Volume Simulation</div>
                <h2 className="m-0 text-base font-semibold">系统内置单股历史回测（T+1 / 一字涨跌停 / 费率）</h2>
              </div>

              <form onSubmit={handleRunBacktest} className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 v-well-md p-3.5">
                <div className="sm:col-span-2 lg:col-span-3">
                  <label className="block text-xs font-medium mb-1">策略规则模板（来自策略工坊 · 含 Agent 同步策略）</label>
                  <select
                    value={selectedStrategy?.id ?? ""}
                    onChange={(e) => {
                      const found = strategies.find((s) => s.id === Number(e.target.value));
                      if (found) applyTemplateParams(found, !livePlan);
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
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">起始日期</label>
                  <input type="date" value={btStart} onChange={(e) => setBtStart(e.target.value)} className="v-input v-mono" />
                </div>
                <div>
                  <label className="block text-xs font-medium mb-1">结束日期</label>
                  <input type="date" value={btEnd} onChange={(e) => setBtEnd(e.target.value)} className="v-input v-mono" />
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
                  <label className="block text-xs font-medium mb-1">主仓移动回撤 (%)</label>
                  <input
                    type="number"
                    step="any"
                    min="1"
                    max="40"
                    value={btTrailingPct}
                    onChange={(e) => setBtTrailingPct(Number(e.target.value))}
                    className="v-input v-mono"
                  />
                </div>
                <div className="sm:col-span-2 lg:col-span-3 flex items-center justify-between gap-2 pt-1">
                  {backtestRuns.length > 0 && (
                    <select
                      aria-label="切换历史回测记录"
                      value={activeBacktest?.id ?? ""}
                      onChange={(e) => {
                        const found = backtestRuns.find((r) => r.id === Number(e.target.value));
                        if (found) setActiveBacktest(found);
                      }}
                      className="v-select"
                      style={{ maxWidth: "280px", fontSize: "12.5px" }}
                    >
                      {backtestRuns.map((r) => (
                        <option key={r.id} value={r.id}>
                          #{r.id} {r.strategy_name} ({fmtPct(r.metrics.total_return_pct)})
                        </option>
                      ))}
                    </select>
                  )}
                  <button type="submit" disabled={btRunning} className="v-btn v-btn--primary ml-auto">
                    <Play size={14} />
                    <span>{btRunning ? "回测计算中…" : "运行单股回测"}</span>
                  </button>
                </div>
              </form>

              {activeBacktest && (
                <div className="flex flex-col gap-3">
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
            </section>

            {/* Financial Summaries */}
            <section className="v-folio p-4">
              <h2 className="m-0 text-base font-semibold mb-2.5">近期财务快照</h2>
              {financials.length === 0 ? (
                <p className="m-0 text-xs" style={{ color: "var(--v-ink-3)" }}>
                  暂无财务摘要数据。
                </p>
              ) : (
                <div className="v-table-wrap" tabIndex={0} role="region" aria-label="财务摘要">
                  <table className="v-table-dense">
                    <thead>
                      <tr>
                        <th>报告期</th>
                        <th className="num">营业收入</th>
                        <th className="num">归母净利润</th>
                        <th className="num">EPS</th>
                        <th className="num">ROE</th>
                      </tr>
                    </thead>
                    <tbody>
                      {financials.slice(0, 4).map((f) => (
                        <tr key={f.report_date}>
                          <td className="v-mono text-xs">{f.report_date}</td>
                          <td className="num">{fmtCompactMoney(f.revenue)}</td>
                          <td className="num">{fmtCompactMoney(f.net_profit)}</td>
                          <td className="num">{f.eps != null ? f.eps.toFixed(2) : "—"}</td>
                          <td className="num">{f.roe_pct != null ? `${f.roe_pct.toFixed(2)}%` : "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>

          {/* Right 4 Cols: Synced External Agent Notes & Strategy Draft / Plan Lock */}
          <div className="xl:col-span-4 flex flex-col gap-5">
            {/* Synced AI / External Agent Analyses */}
            <section className="v-folio p-4 flex flex-col gap-3">
              <div className="flex items-center justify-between">
                <h2 className="m-0 text-base font-semibold">AI 研判存档 ({analyses.length})</h2>
                <span className="text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                  Antigravity / Codex / DeepSeek
                </span>
              </div>
              {analyses.length === 0 ? (
                <div className="v-well-md p-3 text-xs" style={{ color: "var(--v-ink-3)" }}>
                  暂无存档研判。可通过右侧 DeepSeek 问询或本机 Antigravity / Codex MCP 写入。
                </div>
              ) : (
                <div className="flex flex-col gap-2.5 max-h-80 overflow-y-auto">
                  {analyses.map((a) => (
                    <article key={a.id} className="v-well-md p-3 text-xs flex flex-col gap-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className="v-pill v-mono"
                          style={{ backgroundColor: "var(--v-accent-soft)", color: "var(--v-accent)" }}
                        >
                          {a.source}
                        </span>
                        <span style={{ color: "var(--v-ink-3)" }}>{fmtDateTime(a.created_at)}</span>
                      </div>
                      <div className="font-semibold text-sm">{a.topic}</div>
                      <p className="m-0" style={{ color: "var(--v-ink-2)" }}>
                        {a.summary}
                      </p>
                      {a.risks_json.length > 0 && (
                        <div style={{ color: "var(--v-orange-text)" }}>
                          风险：{a.risks_json.join("；")}
                        </div>
                      )}
                    </article>
                  ))}
                </div>
              )}
            </section>

            {/* Strategy Draft & Locked Plan Editor */}
            <section className="v-folio p-4 flex flex-col gap-3">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="v-kicker">Plan Lock & Guardrails</div>
                  <h2 className="m-0 text-base font-semibold">交易计划锁编辑器</h2>
                </div>
                {livePlan && (
                  <button
                    type="button"
                    onClick={() => handleClosePlan(livePlan.id)}
                    disabled={savingPlan}
                    className="v-btn v-btn--neutral text-xs"
                    style={{ padding: "5px 9px" }}
                  >
                    <XCircle size={13} />
                    <span>结案</span>
                  </button>
                )}
              </div>

              {draftPlan && !livePlan && (
                <div className="v-callout v-callout--insight text-xs items-center justify-between gap-2">
                  <span>存在待确认策略草案（来自 {draftPlan.source}）</span>
                  <button
                    type="button"
                    onClick={() => handleLockExistingDraft(draftPlan.id)}
                    disabled={savingPlan}
                    className="v-btn v-btn--primary text-xs"
                    style={{ padding: "4px 10px" }}
                  >
                    直接锁定草案
                  </button>
                </div>
              )}

              <div className="flex flex-col gap-2.5 text-xs">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block mb-1 font-medium">股票名称</label>
                    <input value={draftName} onChange={(e) => setDraftName(e.target.value)} className="v-input" />
                  </div>
                  <div>
                    <label className="block mb-1 font-medium">归属轨道</label>
                    <select
                      value={draftTrack}
                      onChange={(e) => setDraftTrack(e.target.value as Track)}
                      className="v-select"
                    >
                      <option value="A">Track A 主仓</option>
                      <option value="B">Track B 龙头</option>
                    </select>
                  </div>
                </div>

                <label className="flex items-center gap-2 cursor-pointer py-1">
                  <input
                    type="checkbox"
                    checked={isLeftTrial}
                    onChange={(e) => {
                      const next = e.target.checked;
                      setIsLeftTrial(next);
                      if (next && firstTranche > plannedPos / 3) {
                        setFirstTranche(Number((plannedPos / 3).toFixed(3)));
                      }
                    }}
                  />
                  <span>左侧试错（首仓不得超计划仓位 1/3）</span>
                </label>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block mb-1 font-medium">计划总仓位 (0~1)</label>
                    <input
                      type="number"
                      step="any"
                      min="0.01"
                      max="1"
                      value={plannedPos}
                      onChange={(e) => setPlannedPos(Number(e.target.value))}
                      className="v-input v-mono"
                    />
                  </div>
                  <div>
                    <label className="block mb-1 font-medium">
                      首仓上限 ({fmtRatioPct(firstTranche)})
                    </label>
                    <input
                      type="number"
                      step="any"
                      min="0"
                      max="1"
                      value={firstTranche}
                      onChange={(e) => setFirstTranche(Number(e.target.value))}
                      className="v-input v-mono"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block mb-1 font-medium">买区下沿</label>
                    <input
                      type="number"
                      step="0.01"
                      value={entryLow}
                      onChange={(e) => setEntryLow(e.target.value)}
                      placeholder="如 10.20"
                      className="v-input v-mono"
                    />
                  </div>
                  <div>
                    <label className="block mb-1 font-medium">买区上沿</label>
                    <input
                      type="number"
                      step="0.01"
                      value={entryHigh}
                      onChange={(e) => setEntryHigh(e.target.value)}
                      placeholder="如 10.60"
                      className="v-input v-mono"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block mb-1 font-medium" style={{ color: "var(--v-orange-text)" }}>
                      硬止损价 *
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={stopLossPrice}
                      onChange={(e) => setStopLossPrice(e.target.value)}
                      placeholder="必填其一"
                      className="v-input v-mono"
                    />
                  </div>
                  <div>
                    <label className="block mb-1 font-medium">移动回撤止盈 (%)</label>
                    <input
                      type="number"
                      step="any"
                      value={trailingPct}
                      onChange={(e) => setTrailingPct(e.target.value)}
                      className="v-input v-mono"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block mb-1 font-medium" style={{ color: "var(--v-teal-text)" }}>
                      两段式：减压目标价
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={reliefPrice}
                      onChange={(e) => setReliefPrice(e.target.value)}
                      placeholder="可选"
                      className="v-input v-mono"
                    />
                  </div>
                  <div>
                    <label className="block mb-1 font-medium">减压比例 (≤0.35)</label>
                    <input
                      type="number"
                      step="any"
                      max="0.35"
                      min="0"
                      value={reliefRatio}
                      onChange={(e) => setReliefRatio(e.target.value)}
                      className="v-input v-mono"
                    />
                  </div>
                </div>

                <div>
                  <label className="block mb-1 font-medium">逻辑证伪退出条件</label>
                  <input
                    value={logicStopText}
                    onChange={(e) => setLogicStopText(e.target.value)}
                    placeholder="如：中报业绩低于预期或主线板块领跌"
                    className="v-input"
                  />
                </div>

                <div>
                  <label className="block mb-1 font-medium">主仓趋势/退潮退出规则 *</label>
                  <input
                    value={coreExitText}
                    onChange={(e) => setCoreExitText(e.target.value)}
                    className="v-input"
                  />
                </div>

                <div>
                  <label className="block mb-1 font-medium">买入核心预期差</label>
                  <textarea
                    rows={2}
                    value={thesis}
                    onChange={(e) => setThesis(e.target.value)}
                    placeholder="一句话说明核心盈利逻辑"
                    className="v-textarea"
                  />
                </div>

                <div className="flex flex-wrap gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => handleSaveDraft(false)}
                    disabled={savingPlan}
                    className="flex-1 v-btn v-btn--neutral"
                  >
                    保存草案
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSaveDraft(true)}
                    disabled={savingPlan}
                    className="flex-1 v-btn v-btn--primary"
                  >
                    <Lock size={14} />
                    <span>保存并锁定计划</span>
                  </button>
                </div>
              </div>
            </section>
          </div>
        </div>
      )}

      <DeepSeekDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        symbol={symbol}
        draftId={draftPlan?.id}
        hasLiveHolding={livePlan?.status === "ACTIVE"}
        onSavedAnalysis={() => loadAll(false)}
      />

      <ModalDialog
        open={switchOpen}
        onClose={() => setSwitchOpen(false)}
        title={`变更 ${symbol} 策略轨道`}
        subtitle="注意：若当前已有持仓或锁定计划，改轨操作会生成一条不可篡改的 Plan Deviation 记录计入复盘统计。"
      >
        <form onSubmit={handleSwitchTrack} className="flex flex-col gap-3">
          <div>
            <label className="block text-xs font-medium mb-1">目标轨道</label>
            <select
              value={switchTarget}
              onChange={(e) => setSwitchTarget(e.target.value as Track)}
              className="v-select"
            >
              <option value="A">Track A · 基本面波段主仓</option>
              <option value="B">Track B · 主线龙头小仓</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">改轨理由（必填）</label>
            <textarea
              required
              rows={3}
              value={switchReason}
              onChange={(e) => setSwitchReason(e.target.value)}
              placeholder="请明确说明为什么修改轨道（该记录将永久保留在复盘日志中）"
              className="v-textarea"
              autoFocus
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setSwitchOpen(false)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={savingPlan} className="v-btn v-btn--warn">
              确认改轨并记录偏离
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
