import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { ArrowLeftRight, Bot, RefreshCw, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { fmtCompactMoney, fmtDateTime, fmtMoney, fmtPct } from "../lib/format";
import type {
  AnalysisRead,
  BacktestResultResponse,
  CatalystHighlight,
  DailyBar,
  FinancialSummary,
  Guidance,
  Holding,
  PlanRead,
  PriceAdjustment,
  StockQuote,
  StrategyRuleSpec,
  StrategyTemplateRead,
  Track,
  WatchlistRead,
} from "../types/api";
import { BacktestPanel } from "../components/BacktestPanel";
import { DeepSeekDrawer } from "../components/DeepSeekDrawer";
import { GuidanceBadge, LeftTrialBadge, PlanStatusBadge, TrackBadge } from "../components/GuidanceBadge";
import { ModalDialog } from "../components/ModalDialog";
import { PlanLockEditor } from "../components/PlanLockEditor";
import { StockKlineChart } from "../components/StockKlineChart";
import { StockQuoteStrip } from "../components/StockQuoteStrip";

interface StockDetailPageProps {
  symbol: string;
  theme: "light" | "dark";
  initialStrategyId?: number | null;
  onSwitchSymbol: (symbol: string) => void;
}

const EMPTY_TRADES: BacktestResultResponse["trades"] = [];

export function StockDetailPage({ symbol, theme, initialStrategyId, onSwitchSymbol }: StockDetailPageProps) {
  const [emptyInput, setEmptyInput] = useState("");
  const [quote, setQuote] = useState<StockQuote | null>(null);
  const [quoteCacheStatus, setQuoteCacheStatus] = useState<string | null>(null);
  const [bars, setBars] = useState<DailyBar[]>([]);
  const [barsCacheStatus, setBarsCacheStatus] = useState<string | null>(null);
  const [adj, setAdj] = useState<PriceAdjustment>("raw");
  const [adjLoading, setAdjLoading] = useState(false);
  const [financials, setFinancials] = useState<FinancialSummary[]>([]);
  const [watchItem, setWatchItem] = useState<WatchlistRead | null>(null);
  const [plans, setPlans] = useState<PlanRead[]>([]);
  const [openHolding, setOpenHolding] = useState<Holding | null>(null);
  const [guidance, setGuidance] = useState<Guidance | null>(null);
  const [analyses, setAnalyses] = useState<AnalysisRead[]>([]);
  const [highlights, setHighlights] = useState<CatalystHighlight[]>([]);
  const [strategies, setStrategies] = useState<StrategyTemplateRead[]>([]);
  const [selectedStrategyId, setSelectedStrategyId] = useState<number | null>(initialStrategyId ?? null);
  const [backtestRuns, setBacktestRuns] = useState<BacktestResultResponse[]>([]);
  const [activeBacktest, setActiveBacktest] = useState<BacktestResultResponse | null>(null);
  const [appliedRuleSpec, setAppliedRuleSpec] = useState<{
    spec: StrategyRuleSpec;
    label: string;
    token: number;
  } | null>(null);

  const [loading, setLoading] = useState(true);
  const [refreshingMarket, setRefreshingMarket] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Track Switch Modal
  const [switchOpen, setSwitchOpen] = useState(false);
  const [switchTarget, setSwitchTarget] = useState<Track>("A");
  const [switchReason, setSwitchReason] = useState("");
  const [switchingTrack, setSwitchingTrack] = useState(false);

  // Monotonic request sequence to prevent cross-symbol race conditions
  const requestSeqRef = useRef(0);

  const findOpenHolding = (summary: Awaited<ReturnType<typeof api.getLedgerSummary>> | null, sym: string): Holding | null => {
    if (!summary) return null;
    const all = [...summary.tracks.A.holdings, ...summary.tracks.B.holdings];
    return all.find((h) => h.symbol === sym && h.shares > 0) ?? null;
  };

  const loadAll = useCallback(
    async (refreshMarket = false) => {
      if (!symbol) {
        setLoading(false);
        return;
      }
      const seq = ++requestSeqRef.current;
      if (refreshMarket) setRefreshingMarket(true);
      else setLoading(true);
      setError(null);

      try {
        const [
          watchRes,
          plansRes,
          analysesRes,
          hlRes,
          runsRes,
          stratRes,
          ledgerRes,
          qRes,
          bRes,
          fRes,
          gRes,
        ] = await Promise.allSettled([
          api.listWatchlist(),
          api.listPlans({ symbol }),
          api.listAnalyses(symbol, 15),
          api.getCatalystHighlights(),
          api.listBacktests(symbol, 50),
          api.listStrategies(),
          api.getLedgerSummary(),
          api.getQuoteWithMeta(symbol, refreshMarket),
          api.getBarsWithMeta(symbol, 365, refreshMarket, adj),
          api.getFinancials(symbol, refreshMarket),
          api.getGuidance(symbol),
        ]);

        // Drop stale response if symbol switched or newer load started
        if (requestSeqRef.current !== seq) return;

        if (watchRes.status === "fulfilled") {
          setWatchItem(watchRes.value.find((w) => w.symbol === symbol) ?? null);
        }
        if (plansRes.status === "fulfilled") {
          setPlans(plansRes.value);
        }
        if (analysesRes.status === "fulfilled") {
          setAnalyses(analysesRes.value);
        }
        if (hlRes.status === "fulfilled") {
          setHighlights(hlRes.value[symbol] ?? []);
        }
        if (runsRes.status === "fulfilled") {
          setBacktestRuns(runsRes.value);
          setActiveBacktest((prev) => {
            if (prev && prev.symbol === symbol) {
              return runsRes.value.find((r) => r.id === prev.id) ?? runsRes.value[0] ?? null;
            }
            return runsRes.value[0] ?? null;
          });
        }
        if (stratRes.status === "fulfilled") {
          setStrategies(stratRes.value);
          if (stratRes.value.length > 0) {
            setSelectedStrategyId((prev) => {
              const target = initialStrategyId ?? prev;
              return stratRes.value.some((s) => s.id === target) ? target : stratRes.value[0].id;
            });
          }
        }
        if (ledgerRes.status === "fulfilled") {
          setOpenHolding(findOpenHolding(ledgerRes.value, symbol));
        }
        if (qRes.status === "fulfilled") {
          setQuote(qRes.value.data);
          setQuoteCacheStatus(qRes.value.cacheStatus);
        } else {
          setQuote(null);
          setQuoteCacheStatus(null);
        }
        if (bRes.status === "fulfilled") {
          setBars(bRes.value.data);
          setBarsCacheStatus(bRes.value.cacheStatus);
        } else {
          setBars([]);
          setBarsCacheStatus(null);
        }
        if (fRes.status === "fulfilled") {
          setFinancials(fRes.value);
        } else {
          setFinancials([]);
        }
        if (gRes.status === "fulfilled") {
          setGuidance(gRes.value);
        } else {
          setGuidance(null);
        }

        if (plansRes.status === "rejected") {
          setError(plansRes.reason instanceof Error ? plansRes.reason.message : "加载交易计划失败");
        }
      } catch (err) {
        if (requestSeqRef.current !== seq) return;
        setError(err instanceof Error ? err.message : "加载个股详情失败");
      } finally {
        if (requestSeqRef.current === seq) {
          setLoading(false);
          setRefreshingMarket(false);
        }
      }
    },
    [symbol, initialStrategyId]
  );

  const refreshMarketOnly = useCallback(async () => {
    if (!symbol) return;
    const seq = ++requestSeqRef.current;
    setRefreshingMarket(true);
    setError(null);
    try {
      const [qRes, bRes, fRes, gRes] = await Promise.allSettled([
        api.getQuoteWithMeta(symbol, true),
        api.getBarsWithMeta(symbol, 365, true, adj),
        api.getFinancials(symbol, true),
        api.getGuidance(symbol),
      ]);
      if (requestSeqRef.current !== seq) return;
      if (qRes.status === "fulfilled") {
        setQuote(qRes.value.data);
        setQuoteCacheStatus(qRes.value.cacheStatus);
      }
      if (bRes.status === "fulfilled") {
        setBars(bRes.value.data);
        setBarsCacheStatus(bRes.value.cacheStatus);
      }
      if (fRes.status === "fulfilled") setFinancials(fRes.value);
      if (gRes.status === "fulfilled") setGuidance(gRes.value);
    } catch (err) {
      if (requestSeqRef.current === seq) {
        setError(err instanceof Error ? err.message : "刷新行情失败");
      }
    } finally {
      if (requestSeqRef.current === seq) setRefreshingMarket(false);
    }
  }, [symbol, adj]);

  const handleChangeAdj = useCallback(
    async (nextAdj: PriceAdjustment) => {
      if (!symbol || nextAdj === adj) return;
      setAdj(nextAdj);
      setAdjLoading(true);
      setError(null);
      try {
        const res = await api.getBarsWithMeta(symbol, 365, false, nextAdj);
        setBars(res.data);
        setBarsCacheStatus(res.cacheStatus);
      } catch (err) {
        setError(err instanceof Error ? err.message : "切换复权口径失败");
      } finally {
        setAdjLoading(false);
      }
    },
    [symbol, adj]
  );

  const refreshPlansAndHolding = useCallback(async () => {
    if (!symbol) return;
    const [watchRes, plansRes, ledgerRes, gRes] = await Promise.allSettled([
      api.listWatchlist(),
      api.listPlans({ symbol }),
      api.getLedgerSummary(),
      api.getGuidance(symbol),
    ]);
    if (watchRes.status === "fulfilled") {
      setWatchItem(watchRes.value.find((w) => w.symbol === symbol) ?? null);
    }
    if (plansRes.status === "fulfilled") setPlans(plansRes.value);
    if (ledgerRes.status === "fulfilled") setOpenHolding(findOpenHolding(ledgerRes.value, symbol));
    if (gRes.status === "fulfilled") setGuidance(gRes.value);
    else setGuidance(null);
  }, [symbol]);

  const refreshAnalysesOnly = useCallback(async () => {
    if (!symbol) return;
    try {
      const next = await api.listAnalyses(symbol, 15);
      setAnalyses(next);
    } catch {
      // non-fatal
    }
  }, [symbol]);

  useEffect(() => {
    // Immediately clear symbol-specific state when switching stocks
    setActiveBacktest(null);
    setAppliedRuleSpec(null);
    setQuote(null);
    setQuoteCacheStatus(null);
    setBars([]);
    setBarsCacheStatus(null);
    setGuidance(null);
    setOpenHolding(null);
    setPlans([]);
    loadAll(false);
  }, [symbol, initialStrategyId, loadAll]);

  const livePlan = useMemo(
    () =>
      plans
        .filter((p) => p.status === "ACTIVE" || p.status === "LOCKED")
        .sort((a, b) => (a.status !== b.status ? (a.status === "ACTIVE" ? -1 : 1) : b.id - a.id))[0] ??
      null,
    [plans]
  );
  const draftPlan = useMemo(
    () => plans.filter((p) => p.status === "DRAFT").sort((a, b) => b.id - a.id)[0] ?? null,
    [plans]
  );
  const selectedStrategy = useMemo(
    () => strategies.find((s) => s.id === selectedStrategyId) ?? strategies[0] ?? null,
    [strategies, selectedStrategyId]
  );
  const latestBar = useMemo(() => {
    if (bars.length === 0) return null;
    return bars.reduce((latest, cur) => (cur.trade_date > latest.trade_date ? cur : latest), bars[0]);
  }, [bars]);

  const handleSwitchTrack = async (e: FormEvent) => {
    e.preventDefault();
    setSwitchingTrack(true);
    setError(null);
    try {
      await api.switchTrack(symbol, switchTarget, switchReason.trim());
      setSwitchOpen(false);
      setSwitchReason("");
      await refreshPlansAndHolding();
    } catch (err) {
      setError(err instanceof Error ? err.message : "改轨失败");
    } finally {
      setSwitchingTrack(false);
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
      {/* Stock Header + Tonghuashun-style Quote Strip */}
      <div className="v-folio p-4 sm:p-5 flex flex-col gap-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="m-0 text-xl sm:text-2xl font-bold">
                {quote?.name ?? watchItem?.name ?? symbol}
              </h1>
              <span className="v-mono text-sm" style={{ color: "var(--v-ink-3)" }}>
                {symbol}
              </span>
              {(watchItem || livePlan) && <TrackBadge track={(watchItem?.track ?? livePlan?.track)!} />}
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
              {quote?.previous_close != null && quote.price != null && (
                <span
                  className="text-xs"
                  style={{
                    color:
                      quote.price >= quote.previous_close ? "var(--v-err)" : "var(--v-teal-text)",
                  }}
                >
                  {quote.price >= quote.previous_close ? "+" : ""}
                  {(quote.price - quote.previous_close).toFixed(2)}
                </span>
              )}
              {openHolding && (
                <span className="text-xs" style={{ color: "var(--v-ink-2)" }}>
                  当前持仓 {openHolding.shares} 股 · 均价 ¥{fmtMoney(openHolding.avg_cost)}
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={refreshMarketOnly}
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

        <StockQuoteStrip
          quote={quote}
          latestBar={latestBar}
          quoteCacheStatus={quoteCacheStatus}
          barsCacheStatus={barsCacheStatus}
          adj={adj}
        />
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
          <div className="xl:col-span-8 min-w-0 flex flex-col gap-5">
            <section className="v-folio p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
                <h2 className="m-0 text-base font-semibold">日线走势 · MA/BOLL、MACD/KDJ/RSI 指标与回测买卖点</h2>
                <span className="text-xs" style={{ color: "var(--v-ink-3)" }}>
                  红涨青跌（Vespera 语义） · 蓝紫买区 · 暖橙止损
                </span>
              </div>
              <StockKlineChart
                symbol={symbol}
                bars={bars}
                activePlan={livePlan ?? draftPlan}
                guidance={guidance}
                backtestTrades={activeBacktest?.trades ?? EMPTY_TRADES}
                theme={theme}
                adj={adj}
                onChangeAdj={handleChangeAdj}
                adjLoading={adjLoading}
              />
            </section>

            {/* Built-in Single-Stock Backtester & Visual History Manager */}
            <BacktestPanel
              symbol={symbol}
              strategies={strategies}
              selectedStrategyId={selectedStrategyId}
              onSelectStrategy={(tpl) => setSelectedStrategyId(tpl.id)}
              livePlan={livePlan}
              draftPlan={draftPlan}
              backtestRuns={backtestRuns}
              activeBacktest={activeBacktest}
              onSelectActiveBacktest={setActiveBacktest}
              onRunsChanged={setBacktestRuns}
              onApplyRulesToDraft={(spec, label) =>
                setAppliedRuleSpec({ spec, label, token: Date.now() })
              }
              onError={setError}
            />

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

          {/* Right 4 Cols: Synced External Agent Notes & Plan Lock Editor */}
          <div className="xl:col-span-4 min-w-0 flex flex-col gap-5">
            {/* Strategy Draft & Locked Plan Editor */}
            <PlanLockEditor
              symbol={symbol}
              quote={quote}
              watchItem={watchItem}
              plans={plans}
              guidance={guidance}
              openHolding={openHolding}
              selectedStrategy={selectedStrategy}
              appliedRuleSpec={appliedRuleSpec}
              onPlansChanged={refreshPlansAndHolding}
              onOpenSwitchTrack={() => {
                const cur = watchItem?.track ?? livePlan?.track ?? "A";
                setSwitchTarget(cur === "A" ? "B" : "A");
                setSwitchOpen(true);
              }}
              onError={setError}
            />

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
                  暂无存档研判。可通过顶部 DeepSeek 问询或本机 Antigravity / Codex MCP 写入。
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
          </div>
        </div>
      )}

      <DeepSeekDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        symbol={symbol}
        draftId={draftPlan?.id}
        hasLiveHolding={livePlan?.status === "ACTIVE"}
        onSavedAnalysis={refreshAnalysesOnly}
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
            <button type="submit" disabled={switchingTrack} className="v-btn v-btn--warn">
              确认改轨并记录偏离
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
