import { useCallback, useEffect, useState, type ChangeEvent, type FormEvent } from "react";
import { AlertTriangle, FileSpreadsheet, Pencil, Plus, ShieldCheck, Trash2, Upload } from "lucide-react";
import { api } from "../lib/api";
import {
  DEVIATION_LABEL,
  fmtCompactMoney,
  fmtDateTime,
  fmtMoney,
  fmtPct,
  fmtRatioPct,
} from "../lib/format";
import { computeHoldingValuation, computePortfolioTotals } from "../lib/portfolio";
import type {
  DeviationRead,
  ExecutionRead,
  ImportBatch,
  ImportResult,
  LedgerSummary,
  PlanRead,
  SettingsRead,
  StockQuote,
  Track,
} from "../types/api";
import { TrackBadge } from "../components/GuidanceBadge";
import { ModalDialog } from "../components/ModalDialog";
import { PortfolioCapitalBar } from "../components/PortfolioCapitalBar";
import { ReviewJournalPanel } from "../components/ReviewJournalPanel";

export function LedgerPage({
  onOpenStock,
}: {
  onOpenStock: (symbol: string) => void;
  onOpenStrategyStudio?: () => void;
}) {
  const [activeTab, setActiveTab] = useState<"ledger" | "reviews">("ledger");
  const [summary, setSummary] = useState<LedgerSummary | null>(null);
  const [settings, setSettings] = useState<SettingsRead | null>(null);
  const [quotes, setQuotes] = useState<Record<string, StockQuote>>({});
  const [refreshingQuotes, setRefreshingQuotes] = useState(false);
  const [executions, setExecutions] = useState<ExecutionRead[]>([]);
  const [deviations, setDeviations] = useState<DeviationRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Manual Execution Form + Legacy Holding Mode + Pre-entry Check
  const [symbol, setSymbol] = useState("");
  const [name, setName] = useState("");
  const [track, setTrack] = useState<Track>("A");
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [price, setPrice] = useState("");
  const [quantity, setQuantity] = useState("100");
  const [fee, setFee] = useState("5");
  const [tax, setTax] = useState("0");
  const [exitReason, setExitReason] = useState<"" | "RELIEF" | "STOP_LOSS" | "CORE_EXIT" | "OVERRIDE">("");
  const [notes, setNotes] = useState("");
  const [legacyHolding, setLegacyHolding] = useState(false);
  const [initStopPrice, setInitStopPrice] = useState("");
  const [initLogicStop, setInitLogicStop] = useState("");
  const [initCoreRule, setInitCoreRule] = useState("跌破 20 日均线或主线退潮时全部离场");
  const [symbolPlans, setSymbolPlans] = useState<PlanRead[]>([]);
  const [checkingPlan, setCheckingPlan] = useState(false);
  const [recording, setRecording] = useState(false);

  // Execution Edit / Delete Modals
  const [editExecTarget, setEditExecTarget] = useState<ExecutionRead | null>(null);
  const [editExecName, setEditExecName] = useState("");
  const [editExecTrack, setEditExecTrack] = useState<Track>("A");
  const [editExecPrice, setEditExecPrice] = useState("");
  const [editExecQty, setEditExecQty] = useState("");
  const [editExecFee, setEditExecFee] = useState("");
  const [editExecTax, setEditExecTax] = useState("");
  const [editExecNotes, setEditExecNotes] = useState("");
  const [editExecPlanId, setEditExecPlanId] = useState("");
  const [editConvertPlanned, setEditConvertPlanned] = useState(false);
  const [editReason, setEditReason] = useState("");
  const [editCandidatePlans, setEditCandidatePlans] = useState<PlanRead[]>([]);
  const [savingExecEdit, setSavingExecEdit] = useState(false);

  const [deleteExecTarget, setDeleteExecTarget] = useState<ExecutionRead | null>(null);
  const [deleteReason, setDeleteReason] = useState("误录成交撤销");
  const [deletingExec, setDeletingExec] = useState(false);

  // Broker Import State
  const [previewBatch, setPreviewBatch] = useState<ImportBatch | null>(null);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [importing, setImporting] = useState(false);

  // Remedy Plan Modal
  const [remedyTarget, setRemedyTarget] = useState<{ symbol: string; track: Track } | null>(null);
  const [remedyStopPrice, setRemedyStopPrice] = useState("");
  const [remedyLogicStop, setRemedyLogicStop] = useState("");
  const [remedyCoreRule, setRemedyCoreRule] = useState("跌破 20 日均线或板块退潮时全部离场");
  const [savingRemedy, setSavingRemedy] = useState(false);

  const fetchHoldingQuotes = useCallback(async (ledgerData: LedgerSummary, forceRefresh = false) => {
    const heldSymbols = Array.from(
      new Set([
        ...ledgerData.tracks.A.holdings.map((h) => h.symbol),
        ...ledgerData.tracks.B.holdings.map((h) => h.symbol),
      ])
    );
    if (heldSymbols.length === 0) {
      setQuotes({});
      return;
    }
    if (forceRefresh) setRefreshingQuotes(true);
    try {
      const results = await Promise.all(
        heldSymbols.map(async (sym) => {
          try {
            const q = await api.getQuote(sym, forceRefresh);
            return [sym, q] as const;
          } catch {
            return null;
          }
        })
      );
      const qMap: Record<string, StockQuote> = {};
      for (const item of results) {
        if (item) qMap[item[0]] = item[1];
      }
      setQuotes(qMap);
    } finally {
      setRefreshingQuotes(false);
    }
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, cfg, ex, dv] = await Promise.all([
        api.getLedgerSummary(),
        api.getSettings(),
        api.listExecutions(undefined, undefined, 100),
        api.listDeviations(),
      ]);
      setSummary(s);
      setSettings(cfg);
      setExecutions(ex);
      setDeviations(dv);
      fetchHoldingQuotes(s, false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载交易账本失败");
    } finally {
      setLoading(false);
    }
  }, [fetchHoldingQuotes]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // Pre-entry plan check when entering a 6-digit symbol in Quick Manual Entry
  useEffect(() => {
    const cleaned = symbol.trim();
    if (!/^(?:[03468][0-9]{5}|92[0-9]{4})$/.test(cleaned)) {
      setSymbolPlans([]);
      return;
    }
    let cancelled = false;
    setCheckingPlan(true);
    api
      .listPlans({ symbol: cleaned })
      .then((plans) => {
        if (!cancelled) {
          setSymbolPlans(plans.filter((p) => p.status === "LOCKED" || p.status === "ACTIVE"));
        }
      })
      .catch(() => {
        if (!cancelled) setSymbolPlans([]);
      })
      .finally(() => {
        if (!cancelled) setCheckingPlan(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol]);

  const handleRecord = async (e: FormEvent) => {
    e.preventDefault();
    setRecording(true);
    setError(null);
    try {
      await api.recordExecution({
        symbol: symbol.trim(),
        name: name.trim(),
        track,
        side,
        price: Number(price),
        quantity: Number(quantity),
        fee: Number(fee || 0),
        tax: Number(tax || 0),
        notes: notes.trim(),
        exit_reason: side === "SELL" && exitReason ? exitReason : null,
        legacy_holding: side === "BUY" ? legacyHolding : false,
        init_stop_loss_price: side === "BUY" && legacyHolding && initStopPrice ? Number(initStopPrice) : null,
        init_logic_stop_text: side === "BUY" && legacyHolding ? initLogicStop.trim() : "",
        init_core_exit_rule_text: side === "BUY" && legacyHolding ? initCoreRule.trim() : "",
      });
      setSymbol("");
      setName("");
      setPrice("");
      setNotes("");
      setLegacyHolding(false);
      setInitStopPrice("");
      setInitLogicStop("");
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "记录成交失败");
    } finally {
      setRecording(false);
    }
  };

  const openExecEditor = async (ex: ExecutionRead) => {
    setEditExecTarget(ex);
    setEditExecName(ex.name);
    setEditExecTrack(ex.track ?? "A");
    setEditExecPrice(String(ex.price));
    setEditExecQty(String(ex.quantity));
    setEditExecFee(String(ex.fee));
    setEditExecTax(String(ex.tax));
    setEditExecNotes(ex.notes || "");
    setEditExecPlanId(ex.plan_id != null ? String(ex.plan_id) : "");
    setEditConvertPlanned(ex.side === "BUY" && ex.plan_id == null);
    setEditReason("修正手工记账记录");
    try {
      const plans = await api.listPlans({ symbol: ex.symbol });
      setEditCandidatePlans(plans.filter((p) => p.status !== "DRAFT"));
    } catch {
      setEditCandidatePlans([]);
    }
  };

  const handleSaveExecEdit = async (e: FormEvent) => {
    e.preventDefault();
    if (!editExecTarget) return;
    setSavingExecEdit(true);
    setError(null);
    try {
      await api.updateExecution(editExecTarget.id, {
        name: editExecName.trim(),
        track: editExecTrack,
        price: Number(editExecPrice),
        quantity: Number(editExecQty),
        fee: Number(editExecFee || 0),
        tax: Number(editExecTax || 0),
        notes: editExecNotes.trim(),
        plan_id: editExecPlanId ? Number(editExecPlanId) : undefined,
        convert_to_planned: !editExecPlanId && editConvertPlanned,
        correction_reason: editReason.trim(),
      });
      setEditExecTarget(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "修正成交记录失败");
    } finally {
      setSavingExecEdit(false);
    }
  };

  const handleConfirmDeleteExec = async (e: FormEvent) => {
    e.preventDefault();
    if (!deleteExecTarget) return;
    setDeletingExec(true);
    setError(null);
    try {
      await api.deleteExecution(deleteExecTarget.id, deleteReason.trim() || "误录成交撤销");
      setDeleteExecTarget(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "撤销成交记录失败");
    } finally {
      setDeletingExec(false);
    }
  };

  const handleFileSelect = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImporting(true);
    setError(null);
    setImportResult(null);
    try {
      const preview = await api.previewBrokerImport(file);
      setPreviewBatch(preview);
    } catch (err) {
      setError(err instanceof Error ? err.message : "解析交割单失败");
    } finally {
      setImporting(false);
      e.target.value = "";
    }
  };

  const handleCommitImport = async () => {
    if (!previewBatch) return;
    setImporting(true);
    setError(null);
    try {
      const res = await api.commitBrokerImport(previewBatch);
      setImportResult(res);
      setPreviewBatch(null);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "导入交割单失败");
    } finally {
      setImporting(false);
    }
  };

  const handleCreateRemedy = async (e: FormEvent) => {
    e.preventDefault();
    if (!remedyTarget) return;
    setSavingRemedy(true);
    setError(null);
    try {
      await api.createRemedyPlan({
        symbol: remedyTarget.symbol,
        track: remedyTarget.track,
        stop_loss_price: remedyStopPrice ? Number(remedyStopPrice) : null,
        logic_stop_text: remedyLogicStop.trim(),
        core_exit_rule_text: remedyCoreRule.trim(),
      });
      setRemedyTarget(null);
      setRemedyStopPrice("");
      setRemedyLogicStop("");
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建补救跟踪计划失败");
    } finally {
      setSavingRemedy(false);
    }
  };

  const renderTrackSummaryCard = (t: Track) => {
    const ts = summary?.tracks[t];
    if (!ts) return null;
    const totals = summary ? computePortfolioTotals(summary, quotes) : null;
    const tv = totals?.tracks[t];
    const devList = Object.entries(ts.deviation_counts).filter(([, c]) => (c ?? 0) > 0);
    return (
      <section className="v-folio p-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <TrackBadge track={t} />
          <div className="v-mono text-xs" style={{ color: "var(--v-ink-2)" }}>
            市值 ¥{fmtCompactMoney(tv?.marketValue ?? ts.cost_value)} ({fmtRatioPct(ts.exposure_ratio)}) · 浮盈{" "}
            <strong
              style={{
                color:
                  (tv?.unrealizedPnl ?? 0) > 0
                    ? "var(--v-err)"
                    : (tv?.unrealizedPnl ?? 0) < 0
                      ? "var(--v-teal-text)"
                      : "var(--v-ink)",
              }}
            >
              {tv?.unrealizedPnl != null ? `${tv.unrealizedPnl > 0 ? "+" : ""}¥${fmtMoney(tv.unrealizedPnl)}` : "—"}
            </strong>{" "}
            · 已实现{" "}
            <strong
              style={{
                color:
                  ts.realized_pnl > 0
                    ? "var(--v-err)"
                    : ts.realized_pnl < 0
                      ? "var(--v-teal-text)"
                      : "var(--v-ink)",
              }}
            >
              {fmtMoney(ts.realized_pnl)}
            </strong>
          </div>
        </div>

        {devList.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {devList.map(([k, count]) => (
              <span
                key={k}
                className="v-pill text-[11px]"
                style={{ backgroundColor: "var(--v-orange-soft)", color: "var(--v-orange-text)" }}
              >
                {DEVIATION_LABEL[k as keyof typeof DEVIATION_LABEL]} ×{count}
              </span>
            ))}
          </div>
        )}

        {ts.holdings.length === 0 ? (
          <div className="v-well-md p-3 text-xs" style={{ color: "var(--v-ink-3)" }}>
            当前无持仓。
          </div>
        ) : (
          <div className="v-table-wrap" tabIndex={0} role="region" aria-label={`Track ${t} 持仓明细`}>
            <table className="v-table-dense">
              <thead>
                <tr>
                  <th>标的</th>
                  <th className="num">股数</th>
                  <th className="num">现价 / 当日</th>
                  <th className="num">成本均价</th>
                  <th className="num">持仓市值</th>
                  <th className="num">浮盈亏</th>
                  <th className="num">占比</th>
                  <th>护栏状态</th>
                </tr>
              </thead>
              <tbody>
                {ts.holdings.map((h) => {
                  const val = computeHoldingValuation(h, quotes[h.symbol]);
                  const pnlColor =
                    val.unrealizedPnl == null
                      ? "var(--v-ink-3)"
                      : val.unrealizedPnl > 0
                        ? "var(--v-err)"
                        : val.unrealizedPnl < 0
                          ? "var(--v-teal-text)"
                          : "var(--v-ink)";
                  const dayColor =
                    val.changePct == null
                      ? "var(--v-ink-3)"
                      : val.changePct >= 0
                        ? "var(--v-err)"
                        : "var(--v-teal-text)";
                  return (
                    <tr key={h.symbol}>
                      <td>
                        <button
                          type="button"
                          onClick={() => onOpenStock(h.symbol)}
                          className="bg-transparent border-0 p-0 text-left cursor-pointer"
                          style={{ color: "var(--v-accent)" }}
                        >
                          <div className="font-semibold">{h.name}</div>
                          <div className="v-mono text-[11px]">{h.symbol}</div>
                        </button>
                      </td>
                      <td className="num">{h.shares}</td>
                      <td className="num">
                        {val.price != null ? (
                          <div>
                            <div>{fmtMoney(val.price)}</div>
                            <div className="text-[11px]" style={{ color: dayColor }}>
                              {fmtPct(val.changePct)}
                            </div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="num">{fmtMoney(h.avg_cost)}</td>
                      <td className="num font-semibold">¥{fmtMoney(val.marketValue)}</td>
                      <td className="num" style={{ color: pnlColor }}>
                        {val.unrealizedPnl != null ? (
                          <div>
                            <div>
                              {val.unrealizedPnl > 0 ? "+" : ""}
                              {fmtMoney(val.unrealizedPnl)}
                            </div>
                            <div className="text-[11px]">{fmtPct(val.unrealizedPnlPct)}</div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="num">{fmtRatioPct(h.exposure_ratio)}</td>
                      <td>
                        {h.needs_remedy_plan ? (
                          <button
                            type="button"
                            onClick={() => setRemedyTarget({ symbol: h.symbol, track: h.track })}
                            className="v-btn v-btn--warn text-xs"
                            style={{ padding: "4px 9px" }}
                          >
                            <AlertTriangle size={12} />
                            <span>补签补救计划</span>
                          </button>
                        ) : (
                          <span
                            className="v-pill text-[11px]"
                            style={{ backgroundColor: "var(--v-teal-soft)", color: "var(--v-teal-text)" }}
                          >
                            <ShieldCheck size={12} />
                            <span>计划 #{h.plan_id}</span>
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    );
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="v-folio p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="v-kicker">Trade Ledger, Broker Import & AI Review Journal</div>
          <h1 className="m-0 text-xl font-bold">交易账本、交割单与 AI 复盘</h1>
          <p className="m-0 mt-1 text-xs" style={{ color: "var(--v-ink-2)" }}>
            支持计划内买入、历史存量持仓初始化、误录成交修正/撤销，以及按日期归档查看 Antigravity / Codex / DeepSeek 复盘全文。
          </p>
        </div>

        {activeTab === "ledger" && (
          <label className="v-btn v-btn--primary cursor-pointer">
            <Upload size={14} />
            <span>{importing ? "解析中…" : "导入券商交割单 (CSV/XLSX)"}</span>
            <input type="file" accept=".csv,.xlsx" onChange={handleFileSelect} className="hidden" />
          </label>
        )}
      </div>

      {/* Two-Tab Navigation between Ledger and AI Review Archive */}
      <div role="tablist" aria-label="账本与复盘视图切换" className="v-tablist">
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "ledger"}
          onClick={() => setActiveTab("ledger")}
          className="v-tab"
        >
          账本与成交流水
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeTab === "reviews"}
          onClick={() => setActiveTab("reviews")}
          className="v-tab"
        >
          AI 复盘档案（按日期）
        </button>
      </div>

      {activeTab === "reviews" ? (
        <ReviewJournalPanel onOpenStock={onOpenStock} />
      ) : (
        <>

      {error && (
        <div className="v-callout v-callout--alert text-sm">
          <span>{error}</span>
        </div>
      )}

      {importResult && (
        <div className="v-callout v-callout--teal text-xs">
          <span>
            导入完成：新增 {importResult.imported_count} 笔，去重跳过 {importResult.duplicate_count} 笔，非交易行跳过{" "}
            {importResult.skipped_count} 笔。
            {importResult.needs_remedy_plan.length > 0 &&
              ` 待补签补救计划：${importResult.needs_remedy_plan.join(", ")}。`}
          </span>
        </div>
      )}

      {/* Broker Import Preview Panel */}
      {previewBatch && (
        <section className="v-folio p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <FileSpreadsheet size={16} style={{ color: "var(--v-accent)" }} />
              <h2 className="m-0 text-base font-semibold">
                交割单导入预览（可导入 {previewBatch.rows.filter((r) => !r.duplicate).length} 笔，重复{" "}
                {previewBatch.rows.filter((r) => r.duplicate).length} 笔，跳过 {previewBatch.skipped_count} 行）
              </h2>
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={() => setPreviewBatch(null)} className="v-btn v-btn--neutral text-xs">
                取消
              </button>
              <button type="button" onClick={handleCommitImport} disabled={importing} className="v-btn v-btn--primary text-xs">
                确认写入账本
              </button>
            </div>
          </div>

          <div className="v-table-wrap max-h-64" tabIndex={0}>
            <table className="v-table-dense">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>代码 / 名称</th>
                  <th>方向</th>
                  <th className="num">价格</th>
                  <th className="num">数量</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                {previewBatch.rows.map((r, i) => (
                  <tr key={i}>
                    <td className="v-mono text-xs">{fmtDateTime(r.executed_at)}</td>
                    <td>
                      {r.name} <span className="v-mono text-xs">{r.symbol}</span>
                    </td>
                    <td>{r.side}</td>
                    <td className="num">{fmtMoney(r.price)}</td>
                    <td className="num">{r.quantity}</td>
                    <td>
                      {r.duplicate ? (
                        <span className="v-pill text-[11px]" style={{ backgroundColor: "var(--v-well)" }}>
                          已存在(跳过)
                        </span>
                      ) : (
                        <span className="v-pill text-[11px]" style={{ backgroundColor: "var(--v-teal-soft)", color: "var(--v-teal-text)" }}>
                          待写入
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Track A & Track B Separated Holdings & Stats */}
      {loading ? (
        <div className="v-folio p-6 text-center text-sm" style={{ color: "var(--v-ink-3)" }}>
          加载中…
        </div>
      ) : (
        <>
          <PortfolioCapitalBar
            summary={summary}
            settings={settings}
            quotes={quotes}
            refreshingQuotes={refreshingQuotes}
            onRefreshQuotes={() => summary && fetchHoldingQuotes(summary, true)}
            onSettingsUpdated={loadAll}
          />
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            {renderTrackSummaryCard("A")}
            {renderTrackSummaryCard("B")}
          </div>
        </>
      )}

      {/* Manual Trade Entry + Execution History + Deviation Log */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <section className="lg:col-span-4 v-folio p-4">
          <h2 className="m-0 text-base font-semibold mb-3 flex items-center gap-1.5">
            <Plus size={16} />
            <span>快速手工记账</span>
          </h2>
          <form onSubmit={handleRecord} className="flex flex-col gap-2.5 text-xs">
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block mb-1 font-medium">A 股代码 *</label>
                <input required value={symbol} onChange={(e) => setSymbol(e.target.value)} placeholder="600519" className="v-input v-mono" />
              </div>
              <div>
                <label className="block mb-1 font-medium">股票名称</label>
                <input value={name} onChange={(e) => setName(e.target.value)} placeholder="贵州茅台" className="v-input" />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block mb-1 font-medium">方向</label>
                <select value={side} onChange={(e) => setSide(e.target.value as "BUY" | "SELL")} className="v-select">
                  <option value="BUY">BUY · 买入</option>
                  <option value="SELL">SELL · 卖出</option>
                </select>
              </div>
              <div>
                <label className="block mb-1 font-medium">参考轨道（新仓）</label>
                <select value={track} onChange={(e) => setTrack(e.target.value as Track)} className="v-select">
                  <option value="A">Track A 主仓</option>
                  <option value="B">Track B 龙头</option>
                </select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block mb-1 font-medium">成交均价 *</label>
                <input required type="number" step="0.01" value={price} onChange={(e) => setPrice(e.target.value)} className="v-input v-mono" />
              </div>
              <div>
                <label className="block mb-1 font-medium">成交股数 *</label>
                <input required type="number" step="1" min="1" value={quantity} onChange={(e) => setQuantity(e.target.value)} className="v-input v-mono" />
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block mb-1 font-medium">佣金</label>
                <input type="number" step="0.01" value={fee} onChange={(e) => setFee(e.target.value)} className="v-input v-mono" />
              </div>
              <div>
                <label className="block mb-1 font-medium">印花税</label>
                <input type="number" step="0.01" value={tax} onChange={(e) => setTax(e.target.value)} className="v-input v-mono" />
              </div>
            </div>
            {side === "SELL" && (
              <div>
                <label className="block mb-1 font-medium">卖出依据（可选）</label>
                <select
                  value={exitReason}
                  onChange={(e) =>
                    setExitReason(e.target.value as "" | "RELIEF" | "STOP_LOSS" | "CORE_EXIT" | "OVERRIDE")
                  }
                  className="v-select"
                >
                  <option value="">自动识别</option>
                  <option value="RELIEF">两段式减压减仓</option>
                  <option value="CORE_EXIT">主仓趋势/退潮退出</option>
                  <option value="STOP_LOSS">触发硬止损</option>
                  <option value="OVERRIDE">主观破例卖出（记入偏离）</option>
                </select>
              </div>
            )}
            <div>
              <label className="block mb-1 font-medium">备注</label>
              <input value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="如：盘中按买区低吸" className="v-input" />
            </div>

            {side === "BUY" && (
              <div className="v-well-md p-2.5 flex flex-col gap-2">
                {/^(?:[03468][0-9]{5}|92[0-9]{4})$/.test(symbol.trim()) && (
                  <div className="text-[11px]">
                    {checkingPlan ? (
                      <span style={{ color: "var(--v-ink-3)" }}>检查前置交易计划…</span>
                    ) : symbolPlans.length > 0 ? (
                      <span style={{ color: "var(--v-teal-text)" }}>
                        ✓ 检测到已锁定/持仓计划 #{symbolPlans[0].id}（Track {symbolPlans[0].track}），将按计划内买入记录。
                      </span>
                    ) : (
                      <div className="flex flex-wrap items-center justify-between gap-1.5" style={{ color: "var(--v-orange-text)" }}>
                        <span>当前无前置已锁定计划，普通买入将记为计划外买入。</span>
                        <button
                          type="button"
                          onClick={() => onOpenStock(symbol.trim())}
                          className="v-btn v-btn--neutral text-[11px]"
                          style={{ padding: "2px 7px" }}
                        >
                          先去个股页锁计划
                        </button>
                      </div>
                    )}
                  </div>
                )}

                <label className="flex items-center gap-2 cursor-pointer font-medium">
                  <input
                    type="checkbox"
                    checked={legacyHolding}
                    onChange={(e) => setLegacyHolding(e.target.checked)}
                  />
                  <span>历史存量老持仓初始化（建仓并自动生成正常计划）</span>
                </label>

                {legacyHolding && (
                  <div className="flex flex-col gap-2 pt-1">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="block mb-0.5 text-[11px]">初始硬止损价</label>
                        <input
                          type="number"
                          step="0.01"
                          value={initStopPrice}
                          onChange={(e) => setInitStopPrice(e.target.value)}
                          placeholder="建议填写"
                          className="v-input v-mono"
                        />
                      </div>
                      <div>
                        <label className="block mb-0.5 text-[11px]">逻辑止损条件</label>
                        <input
                          value={initLogicStop}
                          onChange={(e) => setInitLogicStop(e.target.value)}
                          placeholder="如：跌破前低清仓"
                          className="v-input"
                        />
                      </div>
                    </div>
                    <div>
                      <label className="block mb-0.5 text-[11px]">主仓退出规则</label>
                      <input
                        value={initCoreRule}
                        onChange={(e) => setInitCoreRule(e.target.value)}
                        className="v-input"
                      />
                    </div>
                  </div>
                )}
              </div>
            )}

            <button type="submit" disabled={recording} className="v-btn v-btn--primary mt-1">
              {recording ? "写入中…" : "记录真实成交"}
            </button>
          </form>
        </section>

        <section className="lg:col-span-8 v-folio p-4 flex flex-col gap-4">
          <div>
            <h2 className="m-0 text-base font-semibold mb-2">成交流水 ({executions.length})</h2>
            <div className="v-table-wrap max-h-60" tabIndex={0}>
              <table className="v-table-dense">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>标的</th>
                    <th>轨道</th>
                    <th>方向</th>
                    <th className="num">价格</th>
                    <th className="num">数量</th>
                    <th>计划绑定</th>
                    <th>来源</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {executions.map((ex) => (
                    <tr key={ex.id}>
                      <td className="v-mono text-xs">{fmtDateTime(ex.executed_at)}</td>
                      <td>
                        <button
                          type="button"
                          onClick={() => onOpenStock(ex.symbol)}
                          className="bg-transparent border-0 p-0 cursor-pointer text-left"
                          style={{ color: "var(--v-accent)" }}
                        >
                          {ex.name} <span className="v-mono text-xs">{ex.symbol}</span>
                        </button>
                      </td>
                      <td>{ex.track ? `Track ${ex.track}` : "—"}</td>
                      <td>
                        <span
                          className="v-pill text-[11px]"
                          style={{
                            backgroundColor: ex.side === "BUY" ? "var(--v-err-soft)" : "var(--v-teal-soft)",
                            color: ex.side === "BUY" ? "var(--v-err)" : "var(--v-teal-text)",
                          }}
                        >
                          {ex.side}
                        </span>
                      </td>
                      <td className="num">{fmtMoney(ex.price)}</td>
                      <td className="num">{ex.quantity}</td>
                      <td>
                        {ex.plan_id != null ? (
                          <span
                            className="v-pill v-mono text-[11px]"
                            style={{ backgroundColor: "var(--v-teal-soft)", color: "var(--v-teal-text)" }}
                          >
                            计划 #{ex.plan_id}
                          </span>
                        ) : (
                          <span
                            className="v-pill text-[11px]"
                            style={{ backgroundColor: "var(--v-orange-soft)", color: "var(--v-orange-text)" }}
                          >
                            未绑定
                          </span>
                        )}
                      </td>
                      <td className="text-xs" style={{ color: "var(--v-ink-3)" }}>
                        {ex.source}
                      </td>
                      <td>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => openExecEditor(ex)}
                            className="v-btn v-btn--neutral text-[11px]"
                            style={{ padding: "2px 6px" }}
                            title="修正成交参数或关联/转为计划内"
                          >
                            <Pencil size={11} />
                            <span>修正</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setDeleteExecTarget(ex);
                              setDeleteReason("误录成交撤销");
                            }}
                            className="v-btn v-btn--warn text-[11px]"
                            style={{ padding: "2px 6px" }}
                            title="撤销此误录成交"
                          >
                            <Trash2 size={11} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <h2 className="m-0 text-base font-semibold mb-2">计划偏离审计日志 ({deviations.length})</h2>
            {deviations.length === 0 ? (
              <div className="v-well-md p-3 text-xs" style={{ color: "var(--v-ink-3)" }}>
                暂无计划偏离记录，继续保持纪律。
              </div>
            ) : (
              <div className="v-table-wrap max-h-52" tabIndex={0}>
                <table className="v-table-dense">
                  <thead>
                    <tr>
                      <th>时间</th>
                      <th>代码</th>
                      <th>偏离类型</th>
                      <th>说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    {deviations.map((d) => (
                      <tr key={d.id}>
                        <td className="v-mono text-xs">{fmtDateTime(d.occurred_at)}</td>
                        <td className="v-mono text-xs">{d.symbol}</td>
                        <td>
                          <span
                            className="v-pill text-[11px]"
                            style={{ backgroundColor: "var(--v-orange-soft)", color: "var(--v-orange-text)" }}
                          >
                            {DEVIATION_LABEL[d.deviation_type]}
                          </span>
                        </td>
                        <td className="text-xs" style={{ color: "var(--v-ink-2)" }}>
                          {d.reason}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      </div>

      <ModalDialog
        open={Boolean(remedyTarget)}
        onClose={() => setRemedyTarget(null)}
        title={`补签补救跟踪计划 (${remedyTarget?.symbol ?? ""})`}
        subtitle="计划外买入已纳入持仓保护。请立即补齐止损线和核心离场规则，避免持仓处于裸奔状态。"
      >
        <form onSubmit={handleCreateRemedy} className="flex flex-col gap-3">
          <div>
            <label className="block text-xs font-medium mb-1">硬止损价格（或填写下方逻辑止损）</label>
            <input
              type="number"
              step="0.01"
              value={remedyStopPrice}
              onChange={(e) => setRemedyStopPrice(e.target.value)}
              placeholder="如 9.50"
              className="v-input v-mono"
              autoFocus
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">逻辑止损条件</label>
            <input
              value={remedyLogicStop}
              onChange={(e) => setRemedyLogicStop(e.target.value)}
              placeholder="如：跌破前低或放量长阴直接清仓"
              className="v-input"
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">主仓离场规则 *</label>
            <input
              required
              value={remedyCoreRule}
              onChange={(e) => setRemedyCoreRule(e.target.value)}
              className="v-input"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setRemedyTarget(null)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={savingRemedy} className="v-btn v-btn--primary">
              {savingRemedy ? "生效中…" : "确认生效补救计划"}
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* Edit / Rebind Execution Modal */}
      <ModalDialog
        open={Boolean(editExecTarget)}
        onClose={() => setEditExecTarget(null)}
        title={`修正成交流水 (${editExecTarget?.symbol ?? ""})`}
        subtitle="支持更正均价、股数、备注，以及关联已有计划或一键转为计划内建仓并归档纠正原偏离。"
      >
        <form onSubmit={handleSaveExecEdit} className="flex flex-col gap-2.5 text-xs">
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block mb-1 font-medium">股票名称</label>
              <input value={editExecName} onChange={(e) => setEditExecName(e.target.value)} className="v-input" />
            </div>
            <div>
              <label className="block mb-1 font-medium">轨道</label>
              <select value={editExecTrack} onChange={(e) => setEditExecTrack(e.target.value as Track)} className="v-select">
                <option value="A">Track A 主仓</option>
                <option value="B">Track B 龙头</option>
              </select>
            </div>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <div>
              <label className="block mb-1 font-medium">成交均价 *</label>
              <input required type="number" step="0.01" value={editExecPrice} onChange={(e) => setEditExecPrice(e.target.value)} className="v-input v-mono" />
            </div>
            <div>
              <label className="block mb-1 font-medium">成交股数 *</label>
              <input required type="number" step="1" min="1" value={editExecQty} onChange={(e) => setEditExecQty(e.target.value)} className="v-input v-mono" />
            </div>
            <div>
              <label className="block mb-1 font-medium">佣金</label>
              <input type="number" step="0.01" value={editExecFee} onChange={(e) => setEditExecFee(e.target.value)} className="v-input v-mono" />
            </div>
            <div>
              <label className="block mb-1 font-medium">印花税</label>
              <input type="number" step="0.01" value={editExecTax} onChange={(e) => setEditExecTax(e.target.value)} className="v-input v-mono" />
            </div>
          </div>
          <div>
            <label className="block mb-1 font-medium">关联已有计划（可选）</label>
            <select value={editExecPlanId} onChange={(e) => setEditExecPlanId(e.target.value)} className="v-select">
              <option value="">不指定现有计划</option>
              {editCandidatePlans.map((p) => (
                <option key={p.id} value={p.id}>
                  #{p.id} · {p.status} · Track {p.track} · 止损 {p.stop_loss_price ?? p.logic_stop_text ?? "无"}
                </option>
              ))}
            </select>
          </div>
          {editExecTarget?.side === "BUY" && !editExecPlanId && (
            <label className="flex items-center gap-2 cursor-pointer py-1">
              <input
                type="checkbox"
                checked={editConvertPlanned}
                onChange={(e) => setEditConvertPlanned(e.target.checked)}
              />
              <span>若未选择已有计划，自动创建并转为计划内持仓（纠正原 UNPLANNED_BUY）</span>
            </label>
          )}
          <div>
            <label className="block mb-1 font-medium">备注</label>
            <input value={editExecNotes} onChange={(e) => setEditExecNotes(e.target.value)} className="v-input" />
          </div>
          <div>
            <label className="block mb-1 font-medium">修正说明</label>
            <input value={editReason} onChange={(e) => setEditReason(e.target.value)} className="v-input" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setEditExecTarget(null)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={savingExecEdit} className="v-btn v-btn--primary">
              {savingExecEdit ? "保存中…" : "保存修正"}
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* Delete Execution Confirm Modal */}
      <ModalDialog
        open={Boolean(deleteExecTarget)}
        onClose={() => setDeleteExecTarget(null)}
        title={`撤销误录成交 (${deleteExecTarget?.symbol ?? ""})`}
        subtitle="撤销后将保留单号防复用，同步修正其关联的计划外偏离标记，并重算当前持仓与计划状态。"
      >
        <form onSubmit={handleConfirmDeleteExec} className="flex flex-col gap-3 text-xs">
          <div className="v-well-md p-3">
            即将撤销：{deleteExecTarget?.name} ({deleteExecTarget?.symbol}) · {deleteExecTarget?.side} {deleteExecTarget?.quantity} 股 @ ¥{fmtMoney(deleteExecTarget?.price)}
          </div>
          <div>
            <label className="block mb-1 font-medium">撤销原因 *</label>
            <input required value={deleteReason} onChange={(e) => setDeleteReason(e.target.value)} className="v-input" />
          </div>
          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={() => setDeleteExecTarget(null)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={deletingExec} className="v-btn v-btn--warn">
              {deletingExec ? "撤销中…" : "确认撤销"}
            </button>
          </div>
        </form>
      </ModalDialog>
        </>
      )}
    </div>
  );
}
