import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { BookText, CalendarDays, Pencil, Plus, RefreshCw, Sparkles, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { fmtDateTime } from "../lib/format";
import type { PlanSource, ReviewPeriod, ReviewRead, Track } from "../types/api";
import { TrackBadge } from "./GuidanceBadge";
import { ModalDialog } from "./ModalDialog";

interface ReviewJournalPanelProps {
  onOpenStock: (symbol: string) => void;
}

const PERIOD_LABEL: Record<ReviewPeriod, string> = {
  DAILY: "日复盘",
  WEEKLY: "周复盘",
  STAGE: "阶段归因",
};

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function splitLines(raw: string): string[] {
  return raw
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function parseSymbols(raw: string): string[] {
  return raw
    .split(/[,，\s]+/)
    .map((s) => s.trim())
    .filter((s) => /^(?:[03468][0-9]{5}|92[0-9]{4})$/.test(s));
}

export function ReviewJournalPanel({ onOpenStock }: ReviewJournalPanelProps) {
  const [reviews, setReviews] = useState<ReviewRead[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [sourceFilter, setSourceFilter] = useState<"" | PlanSource>("");
  const [periodFilter, setPeriodFilter] = useState<"" | ReviewPeriod>("");

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Manual Create / Edit Modal
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingReview, setEditingReview] = useState<ReviewRead | null>(null);
  const [formDate, setFormDate] = useState(todayIso);
  const [formPeriod, setFormPeriod] = useState<ReviewPeriod>("DAILY");
  const [formWindowDays, setFormWindowDays] = useState(1);
  const [formTrack, setFormTrack] = useState<"" | Track>("");
  const [formTitle, setFormTitle] = useState("");
  const [formSummary, setFormSummary] = useState("");
  const [formFindings, setFormFindings] = useState("");
  const [formDeviations, setFormDeviations] = useState("");
  const [formActions, setFormActions] = useState("");
  const [formSymbols, setFormSymbols] = useState("");
  const [formMarkdown, setFormMarkdown] = useState("");
  const [saving, setSaving] = useState(false);

  // DeepSeek Generate Modal
  const [genOpen, setGenOpen] = useState(false);
  const [genDate, setGenDate] = useState(todayIso);
  const [genPeriod, setGenPeriod] = useState<ReviewPeriod>("DAILY");
  const [genDays, setGenDays] = useState(7);
  const [genTrack, setGenTrack] = useState<"" | Track>("");
  const [genQuestion, setGenQuestion] = useState("");
  const [generating, setGenerating] = useState(false);

  const loadReviews = useCallback(
    async (preferId?: number | null) => {
      setLoading(true);
      setError(null);
      try {
        const list = await api.listReviews({
          start_date: startDate || undefined,
          end_date: endDate || undefined,
          source: sourceFilter || undefined,
          period_type: periodFilter || undefined,
          limit: 100,
        });
        setReviews(list);
        if (list.length > 0) {
          const target = list.find((r) => r.id === (preferId ?? selectedId)) ?? list[0];
          setSelectedId(target.id);
        } else {
          setSelectedId(null);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "加载 AI 复盘档案失败");
      } finally {
        setLoading(false);
      }
    },
    [startDate, endDate, sourceFilter, periodFilter, selectedId]
  );

  useEffect(() => {
    loadReviews();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [startDate, endDate, sourceFilter, periodFilter]);

  const groupedByDate = useMemo(() => {
    const groups = new Map<string, ReviewRead[]>();
    for (const r of reviews) {
      const bucket = groups.get(r.review_date) ?? [];
      bucket.push(r);
      groups.set(r.review_date, bucket);
    }
    return Array.from(groups.entries()).sort((a, b) => b[0].localeCompare(a[0]));
  }, [reviews]);

  const activeReview = reviews.find((r) => r.id === selectedId) ?? null;

  const openCreateModal = () => {
    setEditingReview(null);
    setFormDate(todayIso());
    setFormPeriod("DAILY");
    setFormWindowDays(1);
    setFormTrack("");
    setFormTitle("");
    setFormSummary("");
    setFormFindings("");
    setFormDeviations("");
    setFormActions("");
    setFormSymbols("");
    setFormMarkdown("");
    setEditorOpen(true);
  };

  const openEditModal = (r: ReviewRead) => {
    setEditingReview(r);
    setFormDate(r.review_date);
    setFormPeriod(r.period_type);
    setFormWindowDays(r.window_days);
    setFormTrack(r.track ?? "");
    setFormTitle(r.title);
    setFormSummary(r.summary);
    setFormFindings(r.key_findings_json.join("\n"));
    setFormDeviations(r.deviation_notes_json.join("\n"));
    setFormActions(r.action_items_json.join("\n"));
    setFormSymbols(r.symbols_json.join(", "));
    setFormMarkdown(r.raw_markdown || "");
    setEditorOpen(true);
  };

  const handleSaveReview = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const payload = {
        review_date: formDate,
        period_type: formPeriod,
        window_days: formWindowDays,
        track: formTrack || null,
        title: formTitle.trim(),
        summary: formSummary.trim(),
        key_findings_json: splitLines(formFindings),
        deviation_notes_json: splitLines(formDeviations),
        action_items_json: splitLines(formActions),
        symbols_json: parseSymbols(formSymbols),
        raw_markdown: formMarkdown,
        source: (editingReview?.source ?? "manual") as PlanSource,
      };
      const saved = editingReview
        ? await api.updateReview(editingReview.id, payload)
        : await api.createReview(payload);
      setEditorOpen(false);
      setNotice(editingReview ? "已更新复盘记录" : "已保存新复盘记录");
      await loadReviews(saved.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存复盘失败");
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteReview = async (id: number) => {
    setError(null);
    setNotice(null);
    try {
      await api.deleteReview(id);
      setNotice("复盘记录已删除");
      await loadReviews(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除复盘失败");
    }
  };

  const handleGenerateDeepSeek = async (e: FormEvent) => {
    e.preventDefault();
    setGenerating(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.generateReview({
        review_date: genDate,
        period_type: genPeriod,
        days: genDays,
        track: genTrack || null,
        question: genQuestion.trim() || null,
        save: true,
      });
      if (res.status === "unconfigured") {
        setNotice(res.message || "未配置 DEEPSEEK_API_KEY：你仍可在 Antigravity / Codex 中直接调用 MCP 工具 save_trade_review 写入复盘报告。");
        setGenOpen(false);
        return;
      }
      if (res.status !== "ok") {
        setError(res.message || "生成复盘失败");
        return;
      }
      setGenOpen(false);
      setNotice("DeepSeek 复盘报告已生成并归档");
      await loadReviews(res.review?.id ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "调用 DeepSeek 生成复盘失败");
    } finally {
      setGenerating(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      {/* Filter & Action Toolbar */}
      <div className="v-folio p-4 flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-2.5 text-xs">
          <div>
            <label className="block mb-1 font-medium">起始日期</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="v-input v-mono"
            />
          </div>
          <div>
            <label className="block mb-1 font-medium">结束日期</label>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="v-input v-mono"
            />
          </div>
          <div>
            <label className="block mb-1 font-medium">来源</label>
            <select
              value={sourceFilter}
              onChange={(e) => setSourceFilter(e.target.value as "" | PlanSource)}
              className="v-select"
            >
              <option value="">全部来源</option>
              <option value="antigravity">antigravity</option>
              <option value="codex">codex</option>
              <option value="deepseek">deepseek</option>
              <option value="manual">manual</option>
            </select>
          </div>
          <div>
            <label className="block mb-1 font-medium">复盘周期</label>
            <select
              value={periodFilter}
              onChange={(e) => setPeriodFilter(e.target.value as "" | ReviewPeriod)}
              className="v-select"
            >
              <option value="">全部周期</option>
              <option value="DAILY">日复盘</option>
              <option value="WEEKLY">周复盘</option>
              <option value="STAGE">阶段归因</option>
            </select>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={() => loadReviews(selectedId)} className="v-btn v-btn--neutral text-xs">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
            <span>同步 MCP 复盘</span>
          </button>
          <button type="button" onClick={() => setGenOpen(true)} className="v-btn v-btn--tonal text-xs">
            <Sparkles size={13} />
            <span>DeepSeek 生成复盘</span>
          </button>
          <button type="button" onClick={openCreateModal} className="v-btn v-btn--primary text-xs">
            <Plus size={13} />
            <span>新建复盘档案</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="v-callout v-callout--alert text-xs">
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="v-callout v-callout--teal text-xs">
          <span>{notice}</span>
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        {/* Date-Grouped Timeline List */}
        <section className="xl:col-span-4 v-folio p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <CalendarDays size={16} style={{ color: "var(--v-accent)" }} />
              <h2 className="m-0 text-base font-semibold">按日期复盘目录 ({reviews.length})</h2>
            </div>
          </div>

          {loading ? (
            <div className="v-well-md p-4 text-xs text-center" style={{ color: "var(--v-ink-3)" }}>
              加载中…
            </div>
          ) : groupedByDate.length === 0 ? (
            <div className="v-well-md p-4 text-xs" style={{ color: "var(--v-ink-3)" }}>
              暂无复盘文本记录。可通过 Antigravity / Codex 执行复盘后调用 MCP `save_trade_review` 写入，或点击右上角「新建复盘档案」。
            </div>
          ) : (
            <div className="flex flex-col gap-3 max-h-[640px] overflow-y-auto">
              {groupedByDate.map(([dateKey, items]) => (
                <div key={dateKey} className="flex flex-col gap-1.5">
                  <div className="v-mono text-xs font-semibold px-1" style={{ color: "var(--v-ink-3)" }}>
                    {dateKey}
                  </div>
                  {items.map((r) => {
                    const selected = r.id === selectedId;
                    return (
                      <button
                        key={r.id}
                        type="button"
                        onClick={() => setSelectedId(r.id)}
                        className="v-well-md p-3 text-left cursor-pointer border-0 flex flex-col gap-1"
                        style={{
                          boxShadow: selected ? "inset 0 0 0 2px var(--v-accent)" : "none",
                          backgroundColor: selected ? "var(--v-accent-soft)" : "var(--v-well)",
                        }}
                      >
                        <div className="flex items-center justify-between gap-1.5">
                          <span className="v-pill text-[10px]" style={{ backgroundColor: "var(--v-folio)" }}>
                            {PERIOD_LABEL[r.period_type]} · 近{r.window_days}天
                          </span>
                          <span
                            className="v-pill v-mono text-[10px]"
                            style={{ backgroundColor: "var(--v-info-soft)", color: "var(--v-info)" }}
                          >
                            {r.source}
                          </span>
                        </div>
                        <div className="text-sm font-semibold">{r.title}</div>
                        <div className="text-xs line-clamp-2" style={{ color: "var(--v-ink-2)" }}>
                          {r.summary}
                        </div>
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Full Review Reader */}
        <section className="xl:col-span-8 v-folio p-4 sm:p-5 flex flex-col gap-4">
          {!activeReview ? (
            <div className="v-well-md p-8 text-center text-xs" style={{ color: "var(--v-ink-3)" }}>
              从左侧选择一条按日期归档的复盘记录，在此查看结构化结论、偏离归因与完整 Markdown 正文。
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2 mb-1">
                    <span className="v-mono text-xs font-semibold" style={{ color: "var(--v-accent)" }}>
                      {activeReview.review_date}
                    </span>
                    <span className="v-pill text-[11px]" style={{ backgroundColor: "var(--v-well)" }}>
                      {PERIOD_LABEL[activeReview.period_type]}（近 {activeReview.window_days} 天）
                    </span>
                    {activeReview.track && <TrackBadge track={activeReview.track} />}
                    <span
                      className="v-pill v-mono text-[11px]"
                      style={{ backgroundColor: "var(--v-info-soft)", color: "var(--v-info)" }}
                    >
                      {activeReview.source}
                    </span>
                  </div>
                  <h2 className="m-0 text-lg font-bold">{activeReview.title}</h2>
                  <div className="text-[11px] mt-0.5" style={{ color: "var(--v-ink-3)" }}>
                    记录于 {fmtDateTime(activeReview.created_at)}
                  </div>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => openEditModal(activeReview)}
                    className="v-btn v-btn--neutral text-xs"
                    style={{ padding: "5px 10px" }}
                  >
                    <Pencil size={12} />
                    <span>编辑</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDeleteReview(activeReview.id)}
                    className="v-btn v-btn--warn text-xs"
                    style={{ padding: "5px 10px" }}
                  >
                    <Trash2 size={12} />
                    <span>删除</span>
                  </button>
                </div>
              </div>

              <div className="v-well-md p-3.5 text-sm leading-relaxed">{activeReview.summary}</div>

              {activeReview.symbols_json.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span style={{ color: "var(--v-ink-3)" }}>涉及标的：</span>
                  {activeReview.symbols_json.map((sym) => (
                    <button
                      key={sym}
                      type="button"
                      onClick={() => onOpenStock(sym)}
                      className="v-btn v-btn--tonal v-mono text-xs"
                      style={{ padding: "3px 8px" }}
                    >
                      {sym}
                    </button>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                <div className="v-well-md p-3">
                  <div className="font-semibold mb-1.5" style={{ color: "var(--v-teal-text)" }}>
                    关键结论
                  </div>
                  {activeReview.key_findings_json.length === 0 ? (
                    <div style={{ color: "var(--v-ink-3)" }}>—</div>
                  ) : (
                    <ul className="m-0 pl-4 flex flex-col gap-1">
                      {activeReview.key_findings_json.map((item, i) => (
                        <li key={i}>{item}</li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="v-well-md p-3">
                  <div className="font-semibold mb-1.5" style={{ color: "var(--v-orange-text)" }}>
                    计划偏离归因
                  </div>
                  {activeReview.deviation_notes_json.length === 0 ? (
                    <div style={{ color: "var(--v-ink-3)" }}>—</div>
                  ) : (
                    <ul className="m-0 pl-4 flex flex-col gap-1">
                      {activeReview.deviation_notes_json.map((item, i) => (
                        <li key={i}>{item}</li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="v-well-md p-3">
                  <div className="font-semibold mb-1.5" style={{ color: "var(--v-accent)" }}>
                    后续改进清单
                  </div>
                  {activeReview.action_items_json.length === 0 ? (
                    <div style={{ color: "var(--v-ink-3)" }}>—</div>
                  ) : (
                    <ul className="m-0 pl-4 flex flex-col gap-1">
                      {activeReview.action_items_json.map((item, i) => (
                        <li key={i}>{item}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              <div>
                <div className="flex items-center gap-1.5 text-xs font-semibold mb-1.5" style={{ color: "var(--v-ink-2)" }}>
                  <BookText size={14} />
                  <span>完整复盘正文 (Markdown 原文)</span>
                </div>
                <pre
                  className="m-0 p-3.5 rounded-lg text-xs overflow-x-auto whitespace-pre-wrap leading-relaxed"
                  style={{
                    backgroundColor: "var(--v-well)",
                    fontFamily: "var(--v-font-sans)",
                    color: "var(--v-ink)",
                  }}
                >
                  {activeReview.raw_markdown || activeReview.summary}
                </pre>
              </div>
            </>
          )}
        </section>
      </div>

      {/* Create / Edit Modal */}
      <ModalDialog
        open={editorOpen}
        onClose={() => setEditorOpen(false)}
        title={editingReview ? "编辑复盘档案" : "新建按日期复盘档案"}
        subtitle="按日期存档复盘结论与改进清单；也可由外部 Antigravity / Codex Agent 经 MCP 自动写入。"
      >
        <form onSubmit={handleSaveReview} className="flex flex-col gap-2.5 text-xs">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <div>
              <label className="block mb-1 font-medium">复盘日期 *</label>
              <input required type="date" value={formDate} onChange={(e) => setFormDate(e.target.value)} className="v-input v-mono" />
            </div>
            <div>
              <label className="block mb-1 font-medium">周期类型</label>
              <select value={formPeriod} onChange={(e) => setFormPeriod(e.target.value as ReviewPeriod)} className="v-select">
                <option value="DAILY">日复盘</option>
                <option value="WEEKLY">周复盘</option>
                <option value="STAGE">阶段归因</option>
              </select>
            </div>
            <div>
              <label className="block mb-1 font-medium">回顾天数</label>
              <input
                type="number"
                min="1"
                max="365"
                value={formWindowDays}
                onChange={(e) => setFormWindowDays(Number(e.target.value))}
                className="v-input v-mono"
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">轨道范围</label>
              <select value={formTrack} onChange={(e) => setFormTrack(e.target.value as "" | Track)} className="v-select">
                <option value="">全账户</option>
                <option value="A">Track A</option>
                <option value="B">Track B</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block mb-1 font-medium">复盘标题 *</label>
            <input required value={formTitle} onChange={(e) => setFormTitle(e.target.value)} placeholder="如：2026-12-05 收盘复盘与纪律核验" className="v-input" />
          </div>

          <div>
            <label className="block mb-1 font-medium">核心结论摘要 *</label>
            <textarea required rows={2} value={formSummary} onChange={(e) => setFormSummary(e.target.value)} className="v-textarea" />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <div>
              <label className="block mb-1 font-medium">关键发现（每行一条）</label>
              <textarea rows={3} value={formFindings} onChange={(e) => setFormFindings(e.target.value)} className="v-textarea" />
            </div>
            <div>
              <label className="block mb-1 font-medium">偏离归因（每行一条）</label>
              <textarea rows={3} value={formDeviations} onChange={(e) => setFormDeviations(e.target.value)} className="v-textarea" />
            </div>
            <div>
              <label className="block mb-1 font-medium">改进清单（每行一条）</label>
              <textarea rows={3} value={formActions} onChange={(e) => setFormActions(e.target.value)} className="v-textarea" />
            </div>
          </div>

          <div>
            <label className="block mb-1 font-medium">相关标的（逗号分隔 6 位代码）</label>
            <input value={formSymbols} onChange={(e) => setFormSymbols(e.target.value)} placeholder="000977, 600519" className="v-input v-mono" />
          </div>

          <div>
            <label className="block mb-1 font-medium">完整复盘正文 (Markdown)</label>
            <textarea rows={4} value={formMarkdown} onChange={(e) => setFormMarkdown(e.target.value)} className="v-textarea" />
          </div>

          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={() => setEditorOpen(false)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={saving} className="v-btn v-btn--primary">
              {saving ? "保存中…" : "保存复盘档案"}
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* DeepSeek Generate Modal */}
      <ModalDialog
        open={genOpen}
        onClose={() => setGenOpen(false)}
        title="DeepSeek 生成并存档复盘报告"
        subtitle="基于指定日期及之前窗口期的真实成交流水与偏离审计上下文生成结构化复盘并自动写入档案。"
      >
        <form onSubmit={handleGenerateDeepSeek} className="flex flex-col gap-3 text-xs">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            <div>
              <label className="block mb-1 font-medium">复盘日期</label>
              <input required type="date" value={genDate} onChange={(e) => setGenDate(e.target.value)} className="v-input v-mono" />
            </div>
            <div>
              <label className="block mb-1 font-medium">周期类型</label>
              <select value={genPeriod} onChange={(e) => setGenPeriod(e.target.value as ReviewPeriod)} className="v-select">
                <option value="DAILY">日复盘</option>
                <option value="WEEKLY">周复盘</option>
                <option value="STAGE">阶段归因</option>
              </select>
            </div>
            <div>
              <label className="block mb-1 font-medium">回顾天数</label>
              <input type="number" min="1" max="365" value={genDays} onChange={(e) => setGenDays(Number(e.target.value))} className="v-input v-mono" />
            </div>
            <div>
              <label className="block mb-1 font-medium">轨道</label>
              <select value={genTrack} onChange={(e) => setGenTrack(e.target.value as "" | Track)} className="v-select">
                <option value="">全账户</option>
                <option value="A">Track A</option>
                <option value="B">Track B</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block mb-1 font-medium">补充追问重点（可选）</label>
            <input value={genQuestion} onChange={(e) => setGenQuestion(e.target.value)} placeholder="如：重点检查本周是否存在回本过早清仓" className="v-input" />
          </div>

          <div className="flex justify-end gap-2 pt-1">
            <button type="button" onClick={() => setGenOpen(false)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={generating} className="v-btn v-btn--primary">
              {generating ? "生成中…" : "生成并保存到档案"}
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
