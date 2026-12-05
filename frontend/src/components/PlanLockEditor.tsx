import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  Edit3,
  FilePlus2,
  Lock,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";
import { api } from "../lib/api";
import { fmtDateTime, fmtMoney, fmtRatioPct } from "../lib/format";
import type {
  Guidance,
  Holding,
  PlanRead,
  StockQuote,
  StrategyRuleSpec,
  StrategyTemplateRead,
  Track,
  WatchlistRead,
} from "../types/api";
import { LeftTrialBadge, PlanStatusBadge, TrackBadge } from "./GuidanceBadge";
import { ModalDialog } from "./ModalDialog";

interface PlanLockEditorProps {
  symbol: string;
  quote: StockQuote | null;
  watchItem: WatchlistRead | null;
  plans: PlanRead[];
  guidance: Guidance | null;
  openHolding: Holding | null;
  selectedStrategy: StrategyTemplateRead | null;
  appliedRuleSpec: { spec: StrategyRuleSpec; label: string; token: number } | null;
  onPlansChanged: () => Promise<void>;
  onOpenSwitchTrack: () => void;
  onError: (msg: string | null) => void;
}

type EditorTab = "live" | { kind: "draft"; id: number } | "new";

interface DraftFormState {
  name: string;
  track: Track;
  isLeftTrial: boolean;
  plannedPosPct: string;
  firstTranchePct: string;
  entryLow: string;
  entryHigh: string;
  stopLossPrice: string;
  logicStopText: string;
  reliefPrice: string;
  reliefRatioPct: string;
  coreExitText: string;
  trailingPct: string;
  thesis: string;
  ruleSpec: StrategyRuleSpec | null;
}

function pctFromRatio(ratio: number | null | undefined): string {
  if (ratio == null || !Number.isFinite(ratio)) return "";
  return String(Number((ratio * 100).toFixed(2)));
}

function ratioFromPct(pctText: string): number {
  const n = Number(pctText);
  if (!Number.isFinite(n)) return 0;
  return Number((n / 100).toFixed(6));
}

function buildFormFromPlan(p: PlanRead): DraftFormState {
  return {
    name: p.name,
    track: p.track,
    isLeftTrial: p.is_left_trial,
    plannedPosPct: pctFromRatio(p.planned_position_ratio),
    firstTranchePct: pctFromRatio(p.first_tranche_ratio),
    entryLow: p.entry_low != null ? String(p.entry_low) : "",
    entryHigh: p.entry_high != null ? String(p.entry_high) : "",
    stopLossPrice: p.stop_loss_price != null ? String(p.stop_loss_price) : "",
    logicStopText: p.logic_stop_text || "",
    reliefPrice: p.relief_exit_price != null ? String(p.relief_exit_price) : "",
    reliefRatioPct: p.relief_exit_ratio != null ? pctFromRatio(p.relief_exit_ratio) : "",
    coreExitText: p.core_exit_rule_text || "跌破 MA20 或主线板块确认退潮时离场",
    trailingPct: p.trailing_drawdown_pct != null ? String(p.trailing_drawdown_pct) : "10",
    thesis: p.thesis || "",
    ruleSpec: p.rule_spec_json ?? null,
  };
}

function buildBlankForm(
  symbol: string,
  stockName: string,
  watchItem: WatchlistRead | null,
  livePlan: PlanRead | null,
  strategy: StrategyTemplateRead | null
): DraftFormState {
  const track: Track = livePlan?.track ?? watchItem?.track ?? strategy?.track ?? "A";
  const isLeft = watchItem?.is_left_trial ?? strategy?.is_left_trial ?? false;
  const plannedRatio = strategy?.default_planned_position_ratio ?? 0.15;
  const firstRatio = strategy?.default_first_tranche_ratio ?? (isLeft ? plannedRatio / 3 : plannedRatio);
  return {
    name: stockName || symbol,
    track,
    isLeftTrial: isLeft,
    plannedPosPct: pctFromRatio(plannedRatio),
    firstTranchePct: pctFromRatio(firstRatio),
    entryLow: "",
    entryHigh: "",
    stopLossPrice: "",
    logicStopText: "",
    reliefPrice: "",
    reliefRatioPct:
      strategy?.rule_spec.relief_exit?.reduce_ratio != null
        ? pctFromRatio(strategy.rule_spec.relief_exit.reduce_ratio)
        : "",
    coreExitText: strategy?.default_core_exit_rule_text || "跌破 MA20 或主线板块确认退潮时离场",
    trailingPct:
      strategy?.rule_spec.core_exit?.pct != null ? String(strategy.rule_spec.core_exit.pct) : "10",
    thesis: "",
    ruleSpec: strategy?.rule_spec ?? null,
  };
}

export function PlanLockEditor({
  symbol,
  quote,
  watchItem,
  plans,
  guidance,
  openHolding,
  selectedStrategy,
  appliedRuleSpec,
  onPlansChanged,
  onOpenSwitchTrack,
  onError,
}: PlanLockEditorProps) {
  const livePlans = useMemo(
    () =>
      plans
        .filter((p) => p.status === "ACTIVE" || p.status === "LOCKED")
        .sort((a, b) => {
          if (a.status !== b.status) return a.status === "ACTIVE" ? -1 : 1;
          return b.id - a.id;
        }),
    [plans]
  );
  const livePlan = livePlans[0] ?? null;
  const draftPlans = useMemo(
    () => plans.filter((p) => p.status === "DRAFT").sort((a, b) => b.id - a.id),
    [plans]
  );

  const [tab, setTab] = useState<EditorTab>("new");
  const [form, setForm] = useState<DraftFormState>(() =>
    buildBlankForm(symbol, quote?.name ?? watchItem?.name ?? symbol, watchItem, null, selectedStrategy)
  );
  const [isDirty, setIsDirty] = useState(false);
  const [appliedRuleLabel, setAppliedRuleLabel] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Confirmation modals
  const [closeModalOpen, setCloseModalOpen] = useState(false);
  const [forceCloseChecked, setForceCloseChecked] = useState(false);
  const [discardDraftId, setDiscardDraftId] = useState<number | null>(null);
  const [reviseModalOpen, setReviseModalOpen] = useState(false);
  const [reviseReason, setReviseReason] = useState("");
  const [remedyModalOpen, setRemedyModalOpen] = useState(false);
  const [remedyStopPrice, setRemedyStopPrice] = useState("");
  const [remedyLogicStop, setRemedyLogicStop] = useState("");
  const [remedyCoreExit, setRemedyCoreExit] = useState("跌破 MA20 或主线退潮时离场");

  const prevSymbolRef = useRef<string>(symbol);
  const lastRuleTokenRef = useRef<number>(0);

  // Reset editor completely when switching symbols
  useEffect(() => {
    if (prevSymbolRef.current !== symbol) {
      prevSymbolRef.current = symbol;
      setIsDirty(false);
      setAppliedRuleLabel(null);
      setCloseModalOpen(false);
      setForceCloseChecked(false);
      setDiscardDraftId(null);
      setReviseModalOpen(false);
      setReviseReason("");
      setRemedyModalOpen(false);
    }
  }, [symbol]);

  // Synchronize default tab & form when plans load (without clobbering unsaved user edits)
  useEffect(() => {
    if (isDirty) return;
    if (livePlan) {
      if (tab === "live") return;
      if (typeof tab === "object" && draftPlans.some((d) => d.id === tab.id)) {
        const matched = draftPlans.find((d) => d.id === tab.id);
        if (matched) setForm(buildFormFromPlan(matched));
        return;
      }
      setTab("live");
      return;
    }
    if (draftPlans.length > 0) {
      const targetDraft =
        typeof tab === "object"
          ? draftPlans.find((d) => d.id === tab.id) ?? draftPlans[0]
          : draftPlans[0];
      setTab({ kind: "draft", id: targetDraft.id });
      setForm(buildFormFromPlan(targetDraft));
      return;
    }
    setTab("new");
    setForm(
      buildBlankForm(symbol, quote?.name ?? watchItem?.name ?? symbol, watchItem, null, selectedStrategy)
    );
  }, [symbol, livePlan, draftPlans, isDirty, quote?.name, watchItem, selectedStrategy]); // eslint-disable-line react-hooks/exhaustive-deps

  // Explicit rule adoption from BacktestPanel ("应用规则到草案")
  useEffect(() => {
    if (!appliedRuleSpec || appliedRuleSpec.token === lastRuleTokenRef.current) return;
    lastRuleTokenRef.current = appliedRuleSpec.token;
    if (tab === "live") {
      if (draftPlans.length > 0) {
        const target = draftPlans[0];
        setTab({ kind: "draft", id: target.id });
        setForm({ ...buildFormFromPlan(target), ruleSpec: appliedRuleSpec.spec });
      } else if (livePlan) {
        setTab("new");
        setForm({ ...buildFormFromPlan(livePlan), ruleSpec: appliedRuleSpec.spec });
      }
    } else {
      setForm((prev) => ({ ...prev, ruleSpec: appliedRuleSpec.spec }));
    }
    setAppliedRuleLabel(appliedRuleSpec.label);
    setIsDirty(true);
  }, [appliedRuleSpec, tab, draftPlans, livePlan]);

  const activeDraftId = typeof tab === "object" ? tab.id : null;
  const activeDraft = activeDraftId != null ? draftPlans.find((d) => d.id === activeDraftId) ?? null : null;

  const updateField = <K extends keyof DraftFormState>(key: K, value: DraftFormState[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    setIsDirty(true);
  };

  const handleSelectDraftTab = (draft: PlanRead) => {
    setTab({ kind: "draft", id: draft.id });
    setForm(buildFormFromPlan(draft));
    setIsDirty(false);
    setAppliedRuleLabel(null);
  };

  const handleStartNewRevisionDraft = () => {
    setTab("new");
    if (livePlan) {
      setForm(buildFormFromPlan(livePlan));
    } else {
      setForm(
        buildBlankForm(symbol, quote?.name ?? watchItem?.name ?? symbol, watchItem, null, selectedStrategy)
      );
    }
    setIsDirty(true);
    setAppliedRuleLabel(null);
  };

  const buildDraftPayload = () => {
    const plannedRatio = ratioFromPct(form.plannedPosPct);
    const firstRatio = ratioFromPct(form.firstTranchePct);
    const reliefPriceNum = form.reliefPrice.trim() ? Number(form.reliefPrice) : null;
    const reliefRatioNum = form.reliefRatioPct.trim() ? ratioFromPct(form.reliefRatioPct) : null;
    return {
      id: activeDraftId ?? undefined,
      symbol,
      name: form.name.trim() || quote?.name || watchItem?.name || symbol,
      track: livePlan ? livePlan.track : form.track,
      is_left_trial: form.isLeftTrial,
      planned_position_ratio: plannedRatio,
      first_tranche_ratio: firstRatio,
      entry_low: form.entryLow.trim() ? Number(form.entryLow) : null,
      entry_high: form.entryHigh.trim() ? Number(form.entryHigh) : null,
      stop_loss_price: form.stopLossPrice.trim() ? Number(form.stopLossPrice) : null,
      logic_stop_text: form.logicStopText.trim(),
      relief_exit_price: reliefPriceNum,
      relief_exit_ratio: reliefRatioNum,
      core_exit_rule_text: form.coreExitText.trim(),
      trailing_drawdown_pct: form.trailingPct.trim() ? Number(form.trailingPct) : null,
      rule_spec_json: form.ruleSpec,
      thesis: form.thesis.trim(),
      source: "manual" as const,
    };
  };

  const handleSaveDraft = async (andLock = false) => {
    setSaving(true);
    onError(null);
    try {
      const saved = await api.saveDraft(buildDraftPayload());
      // Keep the saved draft ID bound immediately so retries update the same draft instead of duplicating
      setTab({ kind: "draft", id: saved.id });
      if (andLock) {
        await api.lockPlan(saved.id);
        setTab("live");
      }
      setIsDirty(false);
      setAppliedRuleLabel(null);
      await onPlansChanged();
    } catch (err) {
      onError(err instanceof Error ? err.message : "保存/锁定计划失败");
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmRevise = async (e: FormEvent) => {
    e.preventDefault();
    if (!livePlan) return;
    setSaving(true);
    onError(null);
    try {
      const saved = await api.saveDraft(buildDraftPayload());
      setTab({ kind: "draft", id: saved.id });
      await api.revisePlan(livePlan.id, saved.id, reviseReason.trim());
      setReviseModalOpen(false);
      setReviseReason("");
      setIsDirty(false);
      setAppliedRuleLabel(null);
      setTab("live");
      await onPlansChanged();
    } catch (err) {
      onError(err instanceof Error ? err.message : "替换锁定计划失败");
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmClosePlan = async () => {
    if (!livePlan) return;
    setSaving(true);
    onError(null);
    try {
      await api.closePlan(livePlan.id, Boolean(openHolding));
      setCloseModalOpen(false);
      setForceCloseChecked(false);
      setIsDirty(false);
      await onPlansChanged();
    } catch (err) {
      onError(err instanceof Error ? err.message : "结案失败");
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDiscardDraft = async () => {
    if (discardDraftId == null) return;
    setSaving(true);
    onError(null);
    try {
      await api.deleteDraft(discardDraftId);
      setDiscardDraftId(null);
      setIsDirty(false);
      setTab(livePlan ? "live" : "new");
      await onPlansChanged();
    } catch (err) {
      onError(err instanceof Error ? err.message : "丢弃草案失败");
    } finally {
      setSaving(false);
    }
  };

  const handleCreateRemedy = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    onError(null);
    try {
      await api.createRemedyPlan({
        symbol,
        track: openHolding?.track ?? watchItem?.track ?? "A",
        stop_loss_price: remedyStopPrice.trim() ? Number(remedyStopPrice) : null,
        logic_stop_text: remedyLogicStop.trim(),
        core_exit_rule_text: remedyCoreExit.trim(),
      });
      setRemedyModalOpen(false);
      setRemedyStopPrice("");
      setRemedyLogicStop("");
      setIsDirty(false);
      await onPlansChanged();
    } catch (err) {
      onError(err instanceof Error ? err.message : "创建补救计划失败");
    } finally {
      setSaving(false);
    }
  };

  const hasNumericStop = livePlan?.stop_loss_price != null;

  return (
    <section className="v-folio p-4 flex flex-col gap-3">
      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="v-kicker">Plan Lock & Guardrails</div>
          <h2 className="m-0 text-base font-semibold">交易计划锁</h2>
        </div>
        {livePlan && <PlanStatusBadge status={livePlan.status} />}
      </div>

      {/* Remedy Plan Alert when Ledger has uncovered holding */}
      {openHolding?.needs_remedy_plan && (
        <div className="v-callout v-callout--warning text-xs flex-col gap-2">
          <div className="flex items-start gap-2">
            <AlertTriangle size={14} className="shrink-0 mt-0.5" style={{ color: "var(--v-orange-text)" }} />
            <span>
              账本存在 <strong>{openHolding.shares} 股</strong> 未绑定有效止损计划的持仓（均价 ¥
              {fmtMoney(openHolding.avg_cost)}），请尽快补录补救计划以恢复监控。
            </span>
          </div>
          <div>
            <button
              type="button"
              onClick={() => setRemedyModalOpen(true)}
              className="v-btn v-btn--warn text-xs"
              style={{ padding: "5px 10px" }}
            >
              创建补救计划 (Remedy Plan)
            </button>
          </div>
        </div>
      )}

      {/* Duplicate live plans warning if legacy DB rows exist */}
      {livePlans.length > 1 && (
        <div className="v-callout v-callout--alert text-xs">
          <span>
            检测到历史遗留的 {livePlans.length} 条生效计划（当前以 #{livePlan?.id} 为准），建议结案多余旧计划。
          </span>
        </div>
      )}

      {/* Locked / Active Status Banner */}
      {livePlan && (
        <div
          className={`v-callout text-xs flex-col gap-1.5 ${
            livePlan.status === "ACTIVE" ? "v-callout--teal" : "v-callout--insight"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <span className="font-semibold flex items-center gap-1.5">
              <ShieldCheck size={14} />
              {livePlan.status === "ACTIVE"
                ? `计划已锁定 · 持仓生效中 (#${livePlan.id})`
                : `计划已锁定 · 待入场监控 (#${livePlan.id})`}
            </span>
            <span className="v-mono text-[11px]" style={{ color: "var(--v-ink-3)" }}>
              来源 {livePlan.source}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]" style={{ color: "var(--v-ink-2)" }}>
            {livePlan.locked_at && <span>锁定时间：{fmtDateTime(livePlan.locked_at)}</span>}
            {livePlan.is_remedy && <span>类型：补救计划</span>}
            <span>
              监控覆盖：
              {hasNumericStop ? "硬止损数字自动监控" : "仅文字逻辑止损（需人工复核）"}
            </span>
          </div>
          {guidance && (
            <div className="text-[11px]" style={{ color: "var(--v-ink-2)" }}>
              当前信号：{guidance.message}
            </div>
          )}
        </div>
      )}

      {/* Mode / Draft Switcher Tabs */}
      <div className="flex flex-wrap items-center gap-1.5">
        {livePlan && (
          <button
            type="button"
            onClick={() => {
              setTab("live");
              setIsDirty(false);
            }}
            className={`v-btn text-xs ${tab === "live" ? "v-btn--primary" : "v-btn--neutral"}`}
            style={{ padding: "5px 10px" }}
          >
            <Lock size={12} />
            <span>生效计划 #{livePlan.id}</span>
          </button>
        )}

        {draftPlans.map((d) => {
          const selected = typeof tab === "object" && tab.id === d.id;
          return (
            <button
              key={d.id}
              type="button"
              onClick={() => handleSelectDraftTab(d)}
              className={`v-btn text-xs ${selected ? "v-btn--primary" : "v-btn--neutral"}`}
              style={{ padding: "5px 10px" }}
            >
              <span>
                待审草案 #{d.id} ({d.source})
              </span>
            </button>
          );
        })}

        <button
          type="button"
          onClick={handleStartNewRevisionDraft}
          className={`v-btn text-xs ${tab === "new" ? "v-btn--primary" : "v-btn--neutral"}`}
          style={{ padding: "5px 10px" }}
        >
          <FilePlus2 size={12} />
          <span>{livePlan ? "修订/新建草案" : "新建草案"}</span>
        </button>
      </div>

      {/* READ-ONLY LIVE PLAN VIEW */}
      {tab === "live" && livePlan ? (
        <div className="flex flex-col gap-3 text-xs">
          <div className="v-well-md p-3 flex flex-col gap-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-semibold text-sm">{livePlan.name}</div>
              <div className="flex items-center gap-1.5">
                <TrackBadge track={livePlan.track} />
                {livePlan.is_left_trial && <LeftTrialBadge />}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-x-3 gap-y-2 v-mono">
              <div>
                <div className="text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                  计划总仓位 / 首仓上限
                </div>
                <div className="font-semibold mt-0.5">
                  {fmtRatioPct(livePlan.planned_position_ratio)} / {fmtRatioPct(livePlan.first_tranche_ratio)}
                </div>
              </div>
              <div>
                <div className="text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                  计划买区
                </div>
                <div className="font-semibold mt-0.5">
                  {livePlan.entry_low != null || livePlan.entry_high != null
                    ? `¥${livePlan.entry_low != null ? fmtMoney(livePlan.entry_low) : "—"} ~ ¥${
                        livePlan.entry_high != null ? fmtMoney(livePlan.entry_high) : "—"
                      }`
                    : "未限定"}
                </div>
              </div>
              <div>
                <div className="text-[11px]" style={{ color: "var(--v-orange-text)" }}>
                  硬止损价
                </div>
                <div className="font-bold mt-0.5" style={{ color: "var(--v-orange-text)" }}>
                  {livePlan.stop_loss_price != null ? `¥${fmtMoney(livePlan.stop_loss_price)}` : "仅文字条件"}
                </div>
              </div>
              <div>
                <div className="text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                  移动回撤止盈
                </div>
                <div className="font-semibold mt-0.5">
                  {livePlan.trailing_drawdown_pct != null ? `${livePlan.trailing_drawdown_pct}%` : "未设置"}
                </div>
              </div>
              <div className="col-span-2">
                <div className="text-[11px]" style={{ color: "var(--v-teal-text)" }}>
                  两段式减压目标
                </div>
                <div className="font-semibold mt-0.5" style={{ color: "var(--v-teal-text)" }}>
                  {livePlan.relief_exit_price != null
                    ? `¥${fmtMoney(livePlan.relief_exit_price)}（减仓 ${fmtRatioPct(livePlan.relief_exit_ratio ?? 0)}）`
                    : "未启用"}
                </div>
              </div>
            </div>

            {livePlan.logic_stop_text && (
              <div className="pt-2" style={{ borderTop: "1px solid var(--v-rule)" }}>
                <div className="text-[11px] font-medium mb-1" style={{ color: "var(--v-ink-3)" }}>
                  逻辑证伪退出条件
                </div>
                <p className="m-0 whitespace-pre-wrap leading-relaxed" style={{ color: "var(--v-ink)" }}>
                  {livePlan.logic_stop_text}
                </p>
              </div>
            )}

            <div className="pt-2" style={{ borderTop: "1px solid var(--v-rule)" }}>
              <div className="text-[11px] font-medium mb-1" style={{ color: "var(--v-ink-3)" }}>
                主仓趋势/退潮退出规则
              </div>
              <p className="m-0 whitespace-pre-wrap leading-relaxed" style={{ color: "var(--v-ink)" }}>
                {livePlan.core_exit_rule_text || "—"}
              </p>
            </div>

            {livePlan.thesis && (
              <div className="pt-2" style={{ borderTop: "1px solid var(--v-rule)" }}>
                <div className="text-[11px] font-medium mb-1" style={{ color: "var(--v-ink-3)" }}>
                  买入核心预期差
                </div>
                <p className="m-0 whitespace-pre-wrap leading-relaxed" style={{ color: "var(--v-ink-2)" }}>
                  {livePlan.thesis}
                </p>
              </div>
            )}
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={handleStartNewRevisionDraft}
              className="flex-1 v-btn v-btn--primary"
            >
              <Edit3 size={14} />
              <span>修订当前计划</span>
            </button>
            <button type="button" onClick={onOpenSwitchTrack} className="v-btn v-btn--neutral">
              <ArrowLeftRight size={14} />
              <span>改轨</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setForceCloseChecked(false);
                setCloseModalOpen(true);
              }}
              className="v-btn v-btn--neutral"
              style={{ color: "var(--v-orange-text)" }}
            >
              <XCircle size={14} />
              <span>结案</span>
            </button>
          </div>
        </div>
      ) : (
        /* DRAFT EDIT VIEW */
        <div className="flex flex-col gap-2.5 text-xs">
          {activeDraft && (
            <div className="v-callout v-callout--insight text-xs items-center justify-between gap-2">
              <span>
                正在编辑草案 <strong>#{activeDraft.id}</strong>（来源 {activeDraft.source}）
                {isDirty ? " · 有未保存修改" : ""}
              </span>
              <button
                type="button"
                onClick={() => setDiscardDraftId(activeDraft.id)}
                disabled={saving}
                className="v-btn v-btn--neutral text-xs"
                style={{ padding: "3px 8px", color: "var(--v-err)" }}
              >
                <Trash2 size={12} />
                <span>丢弃</span>
              </button>
            </div>
          )}

          {appliedRuleLabel && (
            <div className="v-callout v-callout--teal text-xs items-center justify-between gap-2">
              <span className="flex items-center gap-1.5">
                <CheckCircle2 size={13} />
                已显式载入回测规则：{appliedRuleLabel}
              </span>
            </div>
          )}

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block mb-1 font-medium">计划标题 / 名称</label>
              <input
                value={form.name}
                onChange={(e) => updateField("name", e.target.value)}
                className="v-input"
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">归属轨道</label>
              <select
                value={livePlan ? livePlan.track : form.track}
                onChange={(e) => updateField("track", e.target.value as Track)}
                disabled={Boolean(livePlan)}
                className="v-select"
                title={livePlan ? "已有生效计划时，变更轨道请使用顶部「改轨」功能" : undefined}
              >
                <option value="A">Track A 主仓</option>
                <option value="B">Track B 龙头</option>
              </select>
              {livePlan && (
                <div className="text-[11px] mt-0.5" style={{ color: "var(--v-ink-3)" }}>
                  改轨请用「改轨」按钮
                </div>
              )}
            </div>
          </div>

          <label className="flex items-center gap-2 cursor-pointer py-1">
            <input
              type="checkbox"
              checked={form.isLeftTrial}
              onChange={(e) => {
                const next = e.target.checked;
                const planned = Number(form.plannedPosPct) || 0;
                const first = Number(form.firstTranchePct) || 0;
                const maxLeftPct = Math.floor((planned / 3) * 100) / 100;
                setForm((prev) => ({
                  ...prev,
                  isLeftTrial: next,
                  firstTranchePct: next && first > maxLeftPct ? String(maxLeftPct) : prev.firstTranchePct,
                }));
                setIsDirty(true);
              }}
            />
            <span>左侧试错（首仓不得超计划仓位 1/3）</span>
          </label>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block mb-1 font-medium">计划总仓位 (%)</label>
              <input
                type="number"
                step="0.5"
                min="1"
                max="100"
                value={form.plannedPosPct}
                onChange={(e) => updateField("plannedPosPct", e.target.value)}
                className="v-input v-mono"
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">首仓上限 (%)</label>
              <input
                type="number"
                step="0.5"
                min="0"
                max="100"
                value={form.firstTranchePct}
                onChange={(e) => updateField("firstTranchePct", e.target.value)}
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
                value={form.entryLow}
                onChange={(e) => updateField("entryLow", e.target.value)}
                placeholder="如 10.20"
                className="v-input v-mono"
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">买区上沿</label>
              <input
                type="number"
                step="0.01"
                value={form.entryHigh}
                onChange={(e) => updateField("entryHigh", e.target.value)}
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
                value={form.stopLossPrice}
                onChange={(e) => updateField("stopLossPrice", e.target.value)}
                placeholder="硬止损或逻辑止损必填其一"
                className="v-input v-mono"
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">移动回撤止盈 (%)</label>
              <input
                type="number"
                step="any"
                value={form.trailingPct}
                onChange={(e) => updateField("trailingPct", e.target.value)}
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
                value={form.reliefPrice}
                onChange={(e) => updateField("reliefPrice", e.target.value)}
                placeholder="可选（需与比例成对填写）"
                className="v-input v-mono"
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">减压比例 (≤35%)</label>
              <input
                type="number"
                step="1"
                max="35"
                min="0"
                value={form.reliefRatioPct}
                onChange={(e) => updateField("reliefRatioPct", e.target.value)}
                placeholder="如 25"
                className="v-input v-mono"
              />
            </div>
          </div>

          <div>
            <label className="block mb-1 font-medium">逻辑证伪退出条件</label>
            <textarea
              rows={3}
              value={form.logicStopText}
              onChange={(e) => updateField("logicStopText", e.target.value)}
              placeholder="如：中报业绩低于预期或主线板块领跌"
              className="v-textarea"
            />
          </div>

          <div>
            <label className="block mb-1 font-medium">主仓趋势/退潮退出规则 *</label>
            <textarea
              rows={3}
              value={form.coreExitText}
              onChange={(e) => updateField("coreExitText", e.target.value)}
              className="v-textarea"
            />
          </div>

          <div>
            <label className="block mb-1 font-medium">买入核心预期差</label>
            <textarea
              rows={3}
              value={form.thesis}
              onChange={(e) => updateField("thesis", e.target.value)}
              placeholder="说明核心盈利逻辑与关键催化"
              className="v-textarea"
            />
          </div>

          <div className="flex flex-wrap gap-2 pt-2">
            <button
              type="button"
              onClick={() => handleSaveDraft(false)}
              disabled={saving}
              className="flex-1 v-btn v-btn--neutral"
            >
              {saving ? "处理中…" : activeDraftId ? "更新草案" : "保存草案"}
            </button>
            {livePlan ? (
              <button
                type="button"
                onClick={() => setReviseModalOpen(true)}
                disabled={saving}
                className="flex-1 v-btn v-btn--primary"
              >
                <Lock size={14} />
                <span>审核并替换当前计划</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={() => handleSaveDraft(true)}
                disabled={saving}
                className="flex-1 v-btn v-btn--primary"
              >
                <Lock size={14} />
                <span>保存并锁定计划</span>
              </button>
            )}
          </div>
        </div>
      )}

      {/* Modal: Confirm Close Plan */}
      <ModalDialog
        open={closeModalOpen}
        onClose={() => setCloseModalOpen(false)}
        title={`确认结案关闭计划 #${livePlan?.id ?? ""}`}
        subtitle="结案后该计划将标记为 CLOSED，不再参与止损、减压与移动回撤监控。"
      >
        <div className="flex flex-col gap-3 text-xs">
          {openHolding && (
            <div className="v-callout v-callout--alert">
              <span>
                警告：账本中当前仍持有 <strong>{openHolding.shares} 股</strong>（均价 ¥
                {fmtMoney(openHolding.avg_cost)}）。强制结案后该持仓将失去计划护栏，直至重新创建补救计划。
              </span>
            </div>
          )}
          {openHolding && (
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={forceCloseChecked}
                onChange={(e) => setForceCloseChecked(e.target.checked)}
              />
              <span>我已知晓当前仍有持仓，确认强制结案关闭</span>
            </label>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCloseModalOpen(false)}
              className="v-btn v-btn--neutral"
            >
              取消
            </button>
            <button
              type="button"
              onClick={handleConfirmClosePlan}
              disabled={saving || (Boolean(openHolding) && !forceCloseChecked)}
              className="v-btn v-btn--warn"
            >
              {saving ? "结案中…" : "确认结案"}
            </button>
          </div>
        </div>
      </ModalDialog>

      {/* Modal: Confirm Atomic Revise / Replace Live Plan */}
      <ModalDialog
        open={reviseModalOpen}
        onClose={() => setReviseModalOpen(false)}
        title={`审核并替换生效计划 #${livePlan?.id ?? ""}`}
        subtitle="将在单个事务内关闭旧计划并生效新计划（若原计划处于持仓生效态，将自动承接 ACTIVE 状态与历史峰值）。"
      >
        <form onSubmit={handleConfirmRevise} className="flex flex-col gap-3 text-xs">
          {livePlan && (
            <div className="v-well-md p-3 flex flex-col gap-1.5 v-mono">
              <div className="flex justify-between gap-2">
                <span style={{ color: "var(--v-ink-3)" }}>计划总仓位</span>
                <span>
                  {fmtRatioPct(livePlan.planned_position_ratio)} → {form.plannedPosPct || "0"}%
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span style={{ color: "var(--v-ink-3)" }}>硬止损价</span>
                <span>
                  {livePlan.stop_loss_price != null ? `¥${fmtMoney(livePlan.stop_loss_price)}` : "无"} →{" "}
                  {form.stopLossPrice ? `¥${form.stopLossPrice}` : "无"}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span style={{ color: "var(--v-ink-3)" }}>移动回撤止盈</span>
                <span>
                  {livePlan.trailing_drawdown_pct != null ? `${livePlan.trailing_drawdown_pct}%` : "无"} →{" "}
                  {form.trailingPct ? `${form.trailingPct}%` : "无"}
                </span>
              </div>
              <div className="flex justify-between gap-2">
                <span style={{ color: "var(--v-ink-3)" }}>减压目标</span>
                <span>
                  {livePlan.relief_exit_price != null ? `¥${fmtMoney(livePlan.relief_exit_price)}` : "无"} →{" "}
                  {form.reliefPrice ? `¥${form.reliefPrice}` : "无"}
                </span>
              </div>
            </div>
          )}

          <div>
            <label className="block mb-1 font-medium">修订原因（可选）</label>
            <textarea
              rows={2}
              value={reviseReason}
              onChange={(e) => setReviseReason(e.target.value)}
              placeholder="如：抬高止损位至 MA20 上方 / 调整减压目标价"
              className="v-textarea"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setReviseModalOpen(false)}
              className="v-btn v-btn--neutral"
            >
              取消
            </button>
            <button type="submit" disabled={saving} className="v-btn v-btn--primary">
              <Lock size={14} />
              <span>{saving ? "替换中…" : "确认原子替换并生效"}</span>
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* Modal: Confirm Discard Draft */}
      <ModalDialog
        open={discardDraftId != null}
        onClose={() => setDiscardDraftId(null)}
        title={`确认丢弃草案 #${discardDraftId ?? ""}`}
        subtitle="丢弃后该未锁定草案将被永久删除，不影响当前生效计划。"
      >
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={() => setDiscardDraftId(null)}
            className="v-btn v-btn--neutral"
          >
            取消
          </button>
          <button
            type="button"
            onClick={handleConfirmDiscardDraft}
            disabled={saving}
            className="v-btn v-btn--warn"
          >
            {saving ? "删除中…" : "确认丢弃"}
          </button>
        </div>
      </ModalDialog>

      {/* Modal: Create Remedy Plan */}
      <ModalDialog
        open={remedyModalOpen}
        onClose={() => setRemedyModalOpen(false)}
        title={`为 ${symbol} 创建补救计划 (Remedy Plan)`}
        subtitle="为现有未绑定计划的持仓补充止损与主仓退出护栏。"
      >
        <form onSubmit={handleCreateRemedy} className="flex flex-col gap-3 text-xs">
          <div>
            <label className="block mb-1 font-medium" style={{ color: "var(--v-orange-text)" }}>
              硬止损价
            </label>
            <input
              type="number"
              step="0.01"
              value={remedyStopPrice}
              onChange={(e) => setRemedyStopPrice(e.target.value)}
              placeholder="与逻辑止损至少填写一项"
              className="v-input v-mono"
            />
          </div>
          <div>
            <label className="block mb-1 font-medium">逻辑证伪退出条件</label>
            <textarea
              rows={2}
              value={remedyLogicStop}
              onChange={(e) => setRemedyLogicStop(e.target.value)}
              placeholder="可选"
              className="v-textarea"
            />
          </div>
          <div>
            <label className="block mb-1 font-medium">主仓趋势/退潮退出规则 *</label>
            <textarea
              required
              rows={2}
              value={remedyCoreExit}
              onChange={(e) => setRemedyCoreExit(e.target.value)}
              className="v-textarea"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setRemedyModalOpen(false)}
              className="v-btn v-btn--neutral"
            >
              取消
            </button>
            <button type="submit" disabled={saving} className="v-btn v-btn--primary">
              {saving ? "提交中…" : "创建补救计划"}
            </button>
          </div>
        </form>
      </ModalDialog>
    </section>
  );
}
