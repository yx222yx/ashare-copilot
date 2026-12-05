import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Copy, Plus, RefreshCw, Save, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { fmtDateTime, fmtRatioPct } from "../lib/format";
import type {
  CoreExitRule,
  EntryCondition,
  ReliefExitRule,
  StopLossRule,
  StrategyRuleSpec,
  StrategyTemplateRead,
  Track,
} from "../types/api";
import { LeftTrialBadge, TrackBadge } from "../components/GuidanceBadge";

interface StrategyStudioPageProps {
  defaultSymbol: string;
  onApplyToStock: (symbol: string, strategyId: number) => void;
}

const ENTRY_TYPE_LABELS: Record<EntryCondition["type"], string> = {
  close_gt_ma: "收盘站上 N 日均线",
  close_lt_ma: "收盘跌破 N 日均线",
  ma_cross_above: "短均线上穿长均线（金叉）",
  volume_gt_ma_vol: "成交量高于 N 日均量倍数",
  price_in_range: "价格落在指定买区区间",
  no_new_low: "N 日内未创新低（企稳）",
  drawdown_from_high: "距 N 日高点回撤至少 X%",
};

function defaultCondition(type: EntryCondition["type"]): EntryCondition {
  switch (type) {
    case "close_gt_ma":
    case "close_lt_ma":
    case "no_new_low":
      return { type, period: 20 };
    case "ma_cross_above":
      return { type, fast_period: 5, slow_period: 20 };
    case "volume_gt_ma_vol":
      return { type, period: 5, multiplier: 1.5 };
    case "price_in_range":
      return { type, min_price: 10, max_price: 12 };
    case "drawdown_from_high":
      return { type, period: 60, pct: 15 };
  }
}

export function StrategyStudioPage({ defaultSymbol, onApplyToStock }: StrategyStudioPageProps) {
  const [strategies, setStrategies] = useState<StrategyTemplateRead[]>([]);
  const [trackFilter, setTrackFilter] = useState<"ALL" | Track>("ALL");
  const [includeArchived, setIncludeArchived] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  // Editor state
  const [isNew, setIsNew] = useState(false);
  const [name, setName] = useState("");
  const [track, setTrack] = useState<Track>("A");
  const [description, setDescription] = useState("");
  const [isLeftTrial, setIsLeftTrial] = useState(false);
  const [plannedRatio, setPlannedRatio] = useState(0.2);
  const [firstTrancheRatio, setFirstTrancheRatio] = useState(0.1);
  const [coreRuleText, setCoreRuleText] = useState("跌破 20 日均线或主线退潮时全部离场");
  const [changelog, setChangelog] = useState("");
  const [entryRules, setEntryRules] = useState<EntryCondition[]>([defaultCondition("close_gt_ma")]);
  const [stopLossMode, setStopLossMode] = useState<"none" | StopLossRule["type"]>("pct_below_entry");
  const [stopValue, setStopValue] = useState(7);
  const [reliefEnabled, setReliefEnabled] = useState(true);
  const [reliefTargetPct, setReliefTargetPct] = useState(8);
  const [reliefReduceRatio, setReliefReduceRatio] = useState(0.25);
  const [coreExitMode, setCoreExitMode] = useState<"none" | CoreExitRule["type"]>("trailing_drawdown_pct");
  const [coreExitVal, setCoreExitVal] = useState(10);

  const [applySymbol, setApplySymbol] = useState(defaultSymbol);
  const applyTouchedRef = useRef(false);
  useEffect(() => {
    if (!applyTouchedRef.current && defaultSymbol) {
      setApplySymbol(defaultSymbol);
    }
  }, [defaultSymbol]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const populateEditor = useCallback((st: StrategyTemplateRead) => {
    setIsNew(false);
    setSelectedId(st.id);
    setName(st.name);
    setTrack(st.track);
    setDescription(st.description || "");
    setIsLeftTrial(st.is_left_trial);
    setPlannedRatio(st.default_planned_position_ratio);
    setFirstTrancheRatio(st.default_first_tranche_ratio);
    setCoreRuleText(st.default_core_exit_rule_text);
    setChangelog(st.changelog || "");
    setEntryRules(st.rule_spec.entry_rules.length > 0 ? st.rule_spec.entry_rules : [defaultCondition("close_gt_ma")]);

    const sl = st.rule_spec.stop_loss;
    if (!sl) {
      setStopLossMode("none");
    } else {
      setStopLossMode(sl.type);
      setStopValue(sl.pct ?? sl.period ?? sl.price ?? 7);
    }

    const re = st.rule_spec.relief_exit;
    if (!re) {
      setReliefEnabled(false);
    } else {
      setReliefEnabled(true);
      setReliefTargetPct(re.target_pct_above_entry ?? 8);
      setReliefReduceRatio(re.reduce_ratio);
    }

    const ce = st.rule_spec.core_exit;
    if (!ce) {
      setCoreExitMode("none");
    } else {
      setCoreExitMode(ce.type);
      setCoreExitVal(ce.pct ?? ce.period ?? 10);
    }
  }, []);

  const loadStrategies = useCallback(
    async (preferId?: number | null) => {
      setLoading(true);
      setError(null);
      try {
        const list = await api.listStrategies(
          trackFilter === "ALL" ? undefined : trackFilter,
          includeArchived
        );
        setStrategies(list);
        if (list.length > 0) {
          const target =
            list.find((s) => s.id === (preferId ?? selectedId)) ?? list[0];
          populateEditor(target);
        } else {
          setSelectedId(null);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "加载策略模板失败");
      } finally {
        setLoading(false);
      }
    },
    [trackFilter, includeArchived, selectedId, populateEditor]
  );

  useEffect(() => {
    loadStrategies();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trackFilter, includeArchived]);

  const startNewStrategy = () => {
    setIsNew(true);
    setSelectedId(null);
    setName("");
    setTrack("A");
    setDescription("");
    setIsLeftTrial(false);
    setPlannedRatio(0.2);
    setFirstTrancheRatio(0.1);
    setCoreRuleText("跌破 20 日均线或主线退潮时全部离场");
    setChangelog("初始创建");
    setEntryRules([defaultCondition("ma_cross_above")]);
    setStopLossMode("pct_below_entry");
    setStopValue(7);
    setReliefEnabled(true);
    setReliefTargetPct(8);
    setReliefReduceRatio(0.25);
    setCoreExitMode("trailing_drawdown_pct");
    setCoreExitVal(10);
    setNotice(null);
    setError(null);
  };

  const buildRuleSpec = (): StrategyRuleSpec => {
    let stop_loss: StopLossRule | null = null;
    if (stopLossMode === "pct_below_entry") stop_loss = { type: "pct_below_entry", pct: stopValue };
    else if (stopLossMode === "close_lt_ma") stop_loss = { type: "close_lt_ma", period: Math.max(1, Math.round(stopValue)) };
    else if (stopLossMode === "fixed_price") stop_loss = { type: "fixed_price", price: stopValue };

    const relief_exit: ReliefExitRule | null = reliefEnabled
      ? { target_pct_above_entry: reliefTargetPct, reduce_ratio: reliefReduceRatio }
      : null;

    let core_exit: CoreExitRule | null = null;
    if (coreExitMode === "trailing_drawdown_pct") core_exit = { type: "trailing_drawdown_pct", pct: coreExitVal };
    else if (coreExitMode === "close_lt_ma") core_exit = { type: "close_lt_ma", period: Math.max(1, Math.round(coreExitVal)) };

    return {
      entry_rules: entryRules,
      stop_loss,
      relief_exit,
      core_exit,
    };
  };

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const rule_spec = buildRuleSpec();
      let saved: StrategyTemplateRead;
      if (isNew || selectedId == null) {
        saved = await api.createStrategy({
          name: name.trim(),
          track,
          description: description.trim(),
          rule_spec,
          default_planned_position_ratio: plannedRatio,
          default_first_tranche_ratio: firstTrancheRatio,
          is_left_trial: isLeftTrial,
          default_core_exit_rule_text: coreRuleText.trim(),
          source: "manual",
          changelog: changelog.trim(),
        });
        setNotice(`已新建策略「${saved.name}」（v${saved.version}）`);
      } else {
        saved = await api.updateStrategy(selectedId, {
          name: name.trim(),
          track,
          description: description.trim(),
          rule_spec,
          default_planned_position_ratio: plannedRatio,
          default_first_tranche_ratio: firstTrancheRatio,
          is_left_trial: isLeftTrial,
          default_core_exit_rule_text: coreRuleText.trim(),
          source: "manual",
          changelog: changelog.trim(),
        });
        setNotice(`已保存更新「${saved.name}」，版本递增至 v${saved.version}`);
      }
      await loadStrategies(saved.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存策略失败");
    } finally {
      setSaving(false);
    }
  };

  const handleClone = async () => {
    if (selectedId == null) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const cloned = await api.cloneStrategy(selectedId);
      setNotice(`已克隆新策略「${cloned.name}」`);
      await loadStrategies(cloned.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "克隆策略失败");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (selectedId == null) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      await api.deleteStrategy(selectedId);
      setNotice("策略已删除");
      await loadStrategies(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除策略失败");
    } finally {
      setSaving(false);
    }
  };

  const selectedStrategy = strategies.find((s) => s.id === selectedId) ?? null;

  return (
    <div className="flex flex-col gap-5">
      {/* Header */}
      <div className="v-folio p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="v-kicker">Strategy Studio · Dual-Track Templates & Agent Sync</div>
          <h1 className="m-0 text-xl font-bold">策略设计与管理工坊</h1>
          <p className="m-0 mt-1 text-xs" style={{ color: "var(--v-ink-2)" }}>
            统一管理可复用策略规则与四线风控默认参数；支持在页面可视化调整，或由外部 Antigravity / Codex 经 MCP 修改后直接同步查看并一键套用到个股回测。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => loadStrategies(selectedId)}
            disabled={loading}
            className="v-btn v-btn--neutral"
          >
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
            <span>同步刷新</span>
          </button>
          <button type="button" onClick={startNewStrategy} className="v-btn v-btn--primary">
            <Plus size={14} />
            <span>新建策略</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="v-callout v-callout--alert text-sm">
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="v-callout v-callout--teal text-xs">
          <span>{notice}</span>
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        {/* Left List */}
        <section className="xl:col-span-4 v-folio p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1">
              {(["ALL", "A", "B"] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTrackFilter(t)}
                  className={`v-btn text-xs ${trackFilter === t ? "v-btn--tonal" : "v-btn--neutral"}`}
                  style={{ padding: "4px 9px" }}
                >
                  {t === "ALL" ? "全部" : `Track ${t}`}
                </button>
              ))}
            </div>
            <label className="flex items-center gap-1.5 text-xs cursor-pointer" style={{ color: "var(--v-ink-2)" }}>
              <input
                type="checkbox"
                checked={includeArchived}
                onChange={(e) => setIncludeArchived(e.target.checked)}
              />
              <span>含归档</span>
            </label>
          </div>

          {loading ? (
            <div className="v-well-md p-4 text-xs text-center" style={{ color: "var(--v-ink-3)" }}>
              加载中…
            </div>
          ) : strategies.length === 0 ? (
            <div className="v-well-md p-4 text-xs text-center" style={{ color: "var(--v-ink-3)" }}>
              当前无策略模板，可点击右上角「新建策略」或让外部 Agent 通过 MCP 创建。
            </div>
          ) : (
            <div className="flex flex-col gap-2 max-h-[680px] overflow-y-auto">
              {strategies.map((st) => {
                const active = !isNew && st.id === selectedId;
                return (
                  <button
                    key={st.id}
                    type="button"
                    onClick={() => {
                      setNotice(null);
                      setError(null);
                      populateEditor(st);
                    }}
                    className="v-well-md p-3 text-left cursor-pointer border-0 flex flex-col gap-1.5"
                    style={{
                      boxShadow: active ? "inset 0 0 0 2px var(--v-accent)" : "none",
                      backgroundColor: active ? "var(--v-accent-soft)" : "var(--v-well)",
                    }}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <TrackBadge track={st.track} />
                        {st.is_left_trial && <LeftTrialBadge />}
                        <span className="v-pill v-mono text-[10px]" style={{ backgroundColor: "var(--v-folio)" }}>
                          v{st.version}
                        </span>
                      </div>
                      <span
                        className="v-pill v-mono text-[10px]"
                        style={{ backgroundColor: "var(--v-info-soft)", color: "var(--v-info)" }}
                      >
                        {st.source}
                      </span>
                    </div>
                    <div className="text-sm font-semibold">{st.name}</div>
                    {st.description && (
                      <div className="text-xs line-clamp-2" style={{ color: "var(--v-ink-2)" }}>
                        {st.description}
                      </div>
                    )}
                    <div className="text-[11px] v-mono" style={{ color: "var(--v-ink-3)" }}>
                      入场节点 {st.rule_spec.entry_rules.length} 条 · 默认仓位 {fmtRatioPct(st.default_planned_position_ratio)} · 更新 {fmtDateTime(st.updated_at)}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* Right Designer */}
        <section className="xl:col-span-8 v-folio p-4 sm:p-5 flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="v-kicker">
                {isNew ? "Create New Strategy Template" : `Editing Strategy #${selectedStrategy?.id ?? ""}`}
              </div>
              <h2 className="m-0 text-base font-semibold">
                {isNew ? "新建可复用策略模板" : selectedStrategy?.name || "策略详情与规则编辑器"}
              </h2>
            </div>

            {!isNew && selectedStrategy && (
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex items-center gap-1">
                  <input
                    value={applySymbol}
                    onChange={(e) => {
                      applyTouchedRef.current = true;
                      setApplySymbol(e.target.value);
                    }}
                    placeholder="6位代码"
                    aria-label="套用到目标A股代码"
                    className="v-input v-mono text-xs"
                    style={{ width: "92px", padding: "5px 8px" }}
                  />
                  <button
                    type="button"
                    onClick={() => {
                      if (/^(?:[03468][0-9]{5}|92[0-9]{4})$/.test(applySymbol.trim())) {
                        onApplyToStock(applySymbol.trim(), selectedStrategy.id);
                      } else {
                        setError("请输入有效的 6 位 A 股代码以套用策略");
                      }
                    }}
                    className="v-btn v-btn--tonal text-xs"
                    style={{ padding: "5px 10px" }}
                  >
                    <span>套用到个股回测</span>
                    <ArrowRight size={13} />
                  </button>
                </div>
                <button
                  type="button"
                  onClick={handleClone}
                  disabled={saving}
                  className="v-btn v-btn--neutral text-xs"
                  style={{ padding: "5px 10px" }}
                >
                  <Copy size={12} />
                  <span>克隆</span>
                </button>
                <button
                  type="button"
                  onClick={handleDelete}
                  disabled={saving}
                  className="v-btn v-btn--warn text-xs"
                  style={{ padding: "5px 10px" }}
                >
                  <Trash2 size={12} />
                  <span>删除</span>
                </button>
              </div>
            )}
          </div>

          <form onSubmit={handleSave} className="flex flex-col gap-4 text-xs">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div className="md:col-span-2">
                <label className="block mb-1 font-medium">策略名称 *</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="例如：MA20 右侧趋势波段 + 两段减压"
                  className="v-input"
                />
              </div>
              <div>
                <label className="block mb-1 font-medium">适用轨道</label>
                <select value={track} onChange={(e) => setTrack(e.target.value as Track)} className="v-select">
                  <option value="A">Track A · 主仓波段</option>
                  <option value="B">Track B · 主线龙头</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block mb-1 font-medium">策略逻辑与适用市场说明</label>
              <textarea
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="说明适用行情风格、买点逻辑与典型失效条件"
                className="v-textarea"
              />
            </div>

            {/* Entry Conditions */}
            <div className="v-well-md p-3.5 flex flex-col gap-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-sm">入场信号规则（同日全部满足触发 BUY）</span>
                <button
                  type="button"
                  onClick={() => setEntryRules((prev) => [...prev, defaultCondition("close_gt_ma")])}
                  className="v-btn v-btn--neutral text-xs"
                  style={{ padding: "4px 9px" }}
                >
                  <Plus size={12} />
                  <span>新增条件</span>
                </button>
              </div>

              {entryRules.map((cond, idx) => (
                <div
                  key={idx}
                  className="grid grid-cols-1 md:grid-cols-12 gap-2 items-end p-2.5 rounded-lg"
                  style={{ backgroundColor: "var(--v-folio)" }}
                >
                  <div className="md:col-span-5">
                    <label className="block mb-1 text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                      条件类型 #{idx + 1}
                    </label>
                    <select
                      value={cond.type}
                      onChange={(e) => {
                        const next = defaultCondition(e.target.value as EntryCondition["type"]);
                        setEntryRules((prev) => prev.map((c, i) => (i === idx ? next : c)));
                      }}
                      className="v-select"
                    >
                      {Object.entries(ENTRY_TYPE_LABELS).map(([k, label]) => (
                        <option key={k} value={k}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </div>

                  {(cond.type === "close_gt_ma" || cond.type === "close_lt_ma" || cond.type === "no_new_low") && (
                    <div className="md:col-span-5">
                      <label className="block mb-1 text-[11px]">周期天数 N</label>
                      <input
                        type="number"
                        min="1"
                        value={cond.period ?? 20}
                        onChange={(e) =>
                          setEntryRules((prev) =>
                            prev.map((c, i) => (i === idx ? { ...c, period: Math.max(1, Number(e.target.value)) } : c))
                          )
                        }
                        className="v-input v-mono"
                      />
                    </div>
                  )}

                  {cond.type === "ma_cross_above" && (
                    <>
                      <div className="md:col-span-2">
                        <label className="block mb-1 text-[11px]">短均线</label>
                        <input
                          type="number"
                          min="1"
                          value={cond.fast_period ?? 5}
                          onChange={(e) =>
                            setEntryRules((prev) =>
                              prev.map((c, i) =>
                                i === idx ? { ...c, fast_period: Math.max(1, Number(e.target.value)) } : c
                              )
                            )
                          }
                          className="v-input v-mono"
                        />
                      </div>
                      <div className="md:col-span-3">
                        <label className="block mb-1 text-[11px]">长均线</label>
                        <input
                          type="number"
                          min="2"
                          value={cond.slow_period ?? 20}
                          onChange={(e) =>
                            setEntryRules((prev) =>
                              prev.map((c, i) =>
                                i === idx ? { ...c, slow_period: Math.max(2, Number(e.target.value)) } : c
                              )
                            )
                          }
                          className="v-input v-mono"
                        />
                      </div>
                    </>
                  )}

                  {cond.type === "volume_gt_ma_vol" && (
                    <>
                      <div className="md:col-span-2">
                        <label className="block mb-1 text-[11px]">均量天数</label>
                        <input
                          type="number"
                          min="1"
                          value={cond.period ?? 5}
                          onChange={(e) =>
                            setEntryRules((prev) =>
                              prev.map((c, i) => (i === idx ? { ...c, period: Math.max(1, Number(e.target.value)) } : c))
                            )
                          }
                          className="v-input v-mono"
                        />
                      </div>
                      <div className="md:col-span-3">
                        <label className="block mb-1 text-[11px]">放量倍数</label>
                        <input
                          type="number"
                          step="any"
                          min="0.1"
                          value={cond.multiplier ?? 1.5}
                          onChange={(e) =>
                            setEntryRules((prev) =>
                              prev.map((c, i) => (i === idx ? { ...c, multiplier: Number(e.target.value) } : c))
                            )
                          }
                          className="v-input v-mono"
                        />
                      </div>
                    </>
                  )}

                  {cond.type === "price_in_range" && (
                    <>
                      <div className="md:col-span-2">
                        <label className="block mb-1 text-[11px]">价格下沿</label>
                        <input
                          type="number"
                          step="0.01"
                          min="0.01"
                          value={cond.min_price ?? 10}
                          onChange={(e) =>
                            setEntryRules((prev) =>
                              prev.map((c, i) => (i === idx ? { ...c, min_price: Number(e.target.value) } : c))
                            )
                          }
                          className="v-input v-mono"
                        />
                      </div>
                      <div className="md:col-span-3">
                        <label className="block mb-1 text-[11px]">价格上沿</label>
                        <input
                          type="number"
                          step="0.01"
                          min="0.01"
                          value={cond.max_price ?? 12}
                          onChange={(e) =>
                            setEntryRules((prev) =>
                              prev.map((c, i) => (i === idx ? { ...c, max_price: Number(e.target.value) } : c))
                            )
                          }
                          className="v-input v-mono"
                        />
                      </div>
                    </>
                  )}

                  {cond.type === "drawdown_from_high" && (
                    <>
                      <div className="md:col-span-2">
                        <label className="block mb-1 text-[11px]">高点窗口(天)</label>
                        <input
                          type="number"
                          min="1"
                          value={cond.period ?? 60}
                          onChange={(e) =>
                            setEntryRules((prev) =>
                              prev.map((c, i) => (i === idx ? { ...c, period: Math.max(1, Number(e.target.value)) } : c))
                            )
                          }
                          className="v-input v-mono"
                        />
                      </div>
                      <div className="md:col-span-3">
                        <label className="block mb-1 text-[11px]">回撤幅度(%)</label>
                        <input
                          type="number"
                          step="any"
                          min="0.1"
                          max="100"
                          value={cond.pct ?? 15}
                          onChange={(e) =>
                            setEntryRules((prev) =>
                              prev.map((c, i) => (i === idx ? { ...c, pct: Number(e.target.value) } : c))
                            )
                          }
                          className="v-input v-mono"
                        />
                      </div>
                    </>
                  )}

                  <div className="md:col-span-2 flex justify-end">
                    <button
                      type="button"
                      disabled={entryRules.length <= 1}
                      onClick={() => setEntryRules((prev) => prev.filter((_, i) => i !== idx))}
                      className="v-btn v-btn--neutral text-xs"
                      style={{ padding: "5px 9px" }}
                    >
                      移除
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Exit & Guardrail Defaults */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div className="v-well-md p-3 flex flex-col gap-2">
                <div className="font-semibold" style={{ color: "var(--v-orange-text)" }}>
                  硬止损规则
                </div>
                <select
                  value={stopLossMode}
                  onChange={(e) => setStopLossMode(e.target.value as typeof stopLossMode)}
                  className="v-select"
                >
                  <option value="pct_below_entry">较成本价下跌 X%</option>
                  <option value="close_lt_ma">跌破 N 日均线</option>
                  <option value="fixed_price">固定硬止损价</option>
                  <option value="none">不设自动止损规则</option>
                </select>
                {stopLossMode !== "none" && (
                  <input
                    type="number"
                    step="any"
                    min="0.01"
                    value={stopValue}
                    onChange={(e) => setStopValue(Number(e.target.value))}
                    className="v-input v-mono"
                  />
                )}
              </div>

              <div className="v-well-md p-3 flex flex-col gap-2">
                <label className="flex items-center gap-2 cursor-pointer font-semibold" style={{ color: "var(--v-teal-text)" }}>
                  <input
                    type="checkbox"
                    checked={reliefEnabled}
                    onChange={(e) => setReliefEnabled(e.target.checked)}
                  />
                  <span>两段式减压减仓</span>
                </label>
                {reliefEnabled && (
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="block mb-0.5 text-[11px]">目标涨幅(%)</label>
                      <input
                        type="number"
                        step="any"
                        min="0"
                        value={reliefTargetPct}
                        onChange={(e) => setReliefTargetPct(Number(e.target.value))}
                        className="v-input v-mono"
                      />
                    </div>
                    <div>
                      <label className="block mb-0.5 text-[11px]">减压比例(≤0.5)</label>
                      <input
                        type="number"
                        step="any"
                        min="0.05"
                        max="0.5"
                        value={reliefReduceRatio}
                        onChange={(e) => setReliefReduceRatio(Number(e.target.value))}
                        className="v-input v-mono"
                      />
                    </div>
                  </div>
                )}
              </div>

              <div className="v-well-md p-3 flex flex-col gap-2">
                <div className="font-semibold">主仓趋势退出规则</div>
                <select
                  value={coreExitMode}
                  onChange={(e) => setCoreExitMode(e.target.value as typeof coreExitMode)}
                  className="v-select"
                >
                  <option value="trailing_drawdown_pct">最高点回撤 X% 止盈</option>
                  <option value="close_lt_ma">跌破 N 日均线退出</option>
                  <option value="none">不设自动趋势退出</option>
                </select>
                {coreExitMode !== "none" && (
                  <input
                    type="number"
                    step="any"
                    min="0.1"
                    value={coreExitVal}
                    onChange={(e) => setCoreExitVal(Number(e.target.value))}
                    className="v-input v-mono"
                  />
                )}
              </div>
            </div>

            {/* Position & Plan Defaults */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
              <div>
                <label className="block mb-1 font-medium">默认计划总仓位 (0~1)</label>
                <input
                  type="number"
                  step="any"
                  min="0.01"
                  max="1"
                  value={plannedRatio}
                  onChange={(e) => setPlannedRatio(Number(e.target.value))}
                  className="v-input v-mono"
                />
              </div>
              <div>
                <label className="block mb-1 font-medium">默认首仓上限 ({fmtRatioPct(firstTrancheRatio)})</label>
                <input
                  type="number"
                  step="any"
                  min="0"
                  max="1"
                  value={firstTrancheRatio}
                  onChange={(e) => setFirstTrancheRatio(Number(e.target.value))}
                  className="v-input v-mono"
                />
              </div>
              <label className="flex items-center gap-2 cursor-pointer py-2">
                <input
                  type="checkbox"
                  checked={isLeftTrial}
                  onChange={(e) => {
                    const checked = e.target.checked;
                    setIsLeftTrial(checked);
                    if (checked && firstTrancheRatio > plannedRatio / 3) {
                      setFirstTrancheRatio(Number((plannedRatio / 3).toFixed(3)));
                    }
                  }}
                />
                <span>左侧试错（首仓 ≤ 总仓 1/3）</span>
              </label>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label className="block mb-1 font-medium">默认主仓文字退出纪律 *</label>
                <input required value={coreRuleText} onChange={(e) => setCoreRuleText(e.target.value)} className="v-input" />
              </div>
              <div>
                <label className="block mb-1 font-medium">本次调整说明</label>
                <input
                  value={changelog}
                  onChange={(e) => setChangelog(e.target.value)}
                  placeholder="例如：收紧止损或提高放量阈值"
                  className="v-input"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button type="submit" disabled={saving} className="v-btn v-btn--primary">
                <Save size={14} />
                <span>{saving ? "保存中…" : isNew ? "创建并保存策略" : "保存更新并递增版本"}</span>
              </button>
            </div>
          </form>
        </section>
      </div>
    </div>
  );
}
