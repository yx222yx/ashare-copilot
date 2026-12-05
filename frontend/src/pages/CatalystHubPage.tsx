import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Bot, Globe2, Plus, RefreshCw, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { fmtDateTime, fmtMoney, fmtPct } from "../lib/format";
import type { CatalystOverview, QuickAssistResponse } from "../types/api";
import { ModalDialog } from "../components/ModalDialog";

export function CatalystHubPage({ onOpenStock }: { onOpenStock: (symbol: string) => void }) {
  const [overview, setOverview] = useState<CatalystOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [eventFilter, setEventFilter] = useState<"ALL" | "MACRO" | "POLICY" | "SECTOR" | "STOCK">("ALL");
  const [eventModalOpen, setEventModalOpen] = useState(false);
  const [evTitle, setEvTitle] = useState("");
  const [evSummary, setEvSummary] = useState("");
  const [evType, setEvType] = useState<"MACRO" | "POLICY" | "SECTOR" | "STOCK">("POLICY");
  const [evSectors, setEvSectors] = useState("");
  const [evSymbols, setEvSymbols] = useState("");
  const [savingEvent, setSavingEvent] = useState(false);

  const [aiQuestion, setAiQuestion] = useState("");
  const [aiLoading, setAiLoading] = useState(false);
  const [aiResult, setAiResult] = useState<QuickAssistResponse | null>(null);

  const load = useCallback(async (refresh = false) => {
    if (refresh) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const data = await api.getCatalystOverview(refresh);
      setOverview(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载全球视野与新闻催化失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    load(false);
  }, [load]);

  const handleAddEvent = async (e: FormEvent) => {
    e.preventDefault();
    setSavingEvent(true);
    setError(null);
    try {
      await api.createCatalystEvent({
        title: evTitle.trim(),
        summary: evSummary.trim(),
        event_type: evType,
        sectors_json: evSectors
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
        symbols_json: evSymbols
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
        published_at: new Date().toISOString(),
      });
      setEventModalOpen(false);
      setEvTitle("");
      setEvSummary("");
      setEvSectors("");
      setEvSymbols("");
      await load(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "录入事件失败");
    } finally {
      setSavingEvent(false);
    }
  };

  const handleAiBrief = async (e: FormEvent) => {
    e.preventDefault();
    setAiLoading(true);
    setError(null);
    try {
      const res = await api.aiCatalystBrief(aiQuestion.trim() || undefined);
      setAiResult(res);
      if (res.brief) {
        await load(false);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "生成催化简报失败");
    } finally {
      setAiLoading(false);
    }
  };

  const filteredManual =
    overview?.manual_events.filter((ev) => eventFilter === "ALL" || ev.event_type === eventFilter) ?? [];

  return (
    <div className="flex flex-col gap-5">
      <div className="v-folio p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="v-kicker">Global Markets, Current Affairs & Sector News</div>
          <h1 className="m-0 text-xl font-bold flex items-center gap-2">
            <Globe2 size={20} style={{ color: "var(--v-accent)" }} />
            <span>全球视野与新闻催化中心</span>
          </h1>
          <p className="m-0 mt-1 text-xs" style={{ color: "var(--v-ink-2)" }}>
            聚合隔夜外盘、宏观时事、行业动态与外部 Agent 综合研判；简报仅作关联高亮复核，绝不自动篡改已锁定交易计划。
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setEventModalOpen(true)} className="v-btn v-btn--neutral">
            <Plus size={14} />
            <span>录入时事/新闻</span>
          </button>
          <button type="button" onClick={() => load(true)} disabled={refreshing} className="v-btn v-btn--primary">
            <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} />
            <span>{refreshing ? "拉取中…" : "刷新外盘与快讯"}</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="v-callout v-callout--alert text-sm">
          <span>{error}</span>
        </div>
      )}

      {/* Global Market Snapshot Strip */}
      <section className="v-folio p-4">
        <div className="flex items-center justify-between mb-3">
          <h2 className="m-0 text-base font-semibold">隔夜外盘 · 汇率 · 大宗商品映射</h2>
          <span className="v-mono text-xs" style={{ color: "var(--v-ink-3)" }}>
            状态：{overview?.global_market_status ?? "LOADING"}
          </span>
        </div>
        {loading ? (
          <div className="text-xs p-3" style={{ color: "var(--v-ink-3)" }}>
            加载中…
          </div>
        ) : !overview?.global_market ? (
          <div className="v-well-md p-3 text-xs" style={{ color: "var(--v-ink-3)" }}>
            当前未能拉取外盘实时快照，本地已录入新闻与简报不受影响。
          </div>
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2.5">
            {overview.global_market.instruments.map((ins) => (
              <div key={ins.symbol} className="v-well-md p-3">
                <div className="text-xs font-medium truncate">{ins.name}</div>
                <div className="v-mono text-sm font-bold mt-1">{fmtMoney(ins.price)}</div>
                <div
                  className="v-mono text-xs font-semibold"
                  style={{
                    color:
                      (ins.change_pct ?? 0) >= 0 ? "var(--v-err)" : "var(--v-teal-text)",
                  }}
                >
                  {fmtPct(ins.change_pct)}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* DeepSeek Quick Catalyst Synthesis + Synced Catalyst Briefs */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <section className="lg:col-span-5 v-folio p-4 flex flex-col gap-3">
          <div className="flex items-center gap-2">
            <Bot size={17} style={{ color: "var(--v-accent)" }} />
            <h2 className="m-0 text-base font-semibold">催化与风险简报列表</h2>
          </div>

          <form onSubmit={handleAiBrief} className="v-well-md p-3 flex flex-col gap-2">
            <textarea
              rows={2}
              value={aiQuestion}
              onChange={(e) => setAiQuestion(e.target.value)}
              placeholder="用 DeepSeek 结合当前持仓与隔夜消息生成一份开盘映射简报（也可直接由 Antigravity / Codex 联网检索后通过 MCP 写入）"
              className="v-textarea text-xs"
            />
            <div className="flex justify-end">
              <button type="submit" disabled={aiLoading} className="v-btn v-btn--tonal text-xs">
                <Sparkles size={13} />
                <span>{aiLoading ? "生成中…" : "DeepSeek 一键综合简报"}</span>
              </button>
            </div>
          </form>

          {aiResult && !aiResult.configured && (
            <div className="v-callout v-callout--warning text-xs">
              <span>{aiResult.message}</span>
            </div>
          )}

          {overview?.recent_briefs.length === 0 ? (
            <div className="v-well-md p-4 text-xs" style={{ color: "var(--v-ink-3)" }}>
              暂无综合简报。可在 Antigravity / Codex 中联网分析时事后调用 `save_news_and_macro_brief` 写回此处。
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              {overview?.recent_briefs.map((b) => (
                <article key={b.id} className="v-well-md p-3.5 flex flex-col gap-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className="v-pill v-mono"
                      style={{ backgroundColor: "var(--v-accent-soft)", color: "var(--v-accent)" }}
                    >
                      {b.source}
                    </span>
                    <span style={{ color: "var(--v-ink-3)" }}>{fmtDateTime(b.created_at)}</span>
                  </div>
                  <h3 className="m-0 text-sm font-semibold">{b.title}</h3>
                  {b.global_drivers && (
                    <div style={{ color: "var(--v-ink-2)" }}>
                      <strong>外盘/宏观驱动：</strong>
                      {b.global_drivers}
                    </div>
                  )}
                  <p className="m-0 leading-relaxed">{b.summary}</p>
                  {b.risks && (
                    <div style={{ color: "var(--v-orange-text)" }}>
                      <strong>潜在风险：</strong>
                      {b.risks}
                    </div>
                  )}
                  {(b.affected_sectors_json.length > 0 || b.affected_symbols_json.length > 0) && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {b.affected_sectors_json.map((sec) => (
                        <span key={sec} className="v-pill" style={{ backgroundColor: "var(--v-paper)" }}>
                          {sec}
                        </span>
                      ))}
                      {b.affected_symbols_json.map((sym) => (
                        <button
                          key={sym}
                          type="button"
                          onClick={() => onOpenStock(sym)}
                          className="v-pill v-mono cursor-pointer border-0"
                          style={{ backgroundColor: "var(--v-accent-soft)", color: "var(--v-accent)" }}
                        >
                          {sym}
                        </button>
                      ))}
                    </div>
                  )}
                </article>
              ))}
            </div>
          )}
        </section>

        {/* News & Current Affairs Stream */}
        <section className="lg:col-span-7 v-folio p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="m-0 text-base font-semibold">时事要闻与领域动态流</h2>
            <div className="flex flex-wrap gap-1">
              {(["ALL", "MACRO", "POLICY", "SECTOR", "STOCK"] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setEventFilter(t)}
                  className={`v-btn ${eventFilter === t ? "v-btn--tonal" : "v-btn--neutral"}`}
                  style={{ padding: "4px 9px", fontSize: "12px" }}
                >
                  {t}
                </button>
              ))}
            </div>
          </div>

          {filteredManual.length > 0 && (
            <div className="flex flex-col gap-2">
              {filteredManual.map((ev) => (
                <div key={`m-${ev.id}`} className="v-callout v-callout--insight flex-col gap-1 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-sm">
                      [{ev.event_type}] {ev.title}
                    </span>
                    <span style={{ color: "var(--v-ink-3)" }}>{fmtDateTime(ev.published_at)}</span>
                  </div>
                  <p className="m-0" style={{ color: "var(--v-ink-2)" }}>
                    {ev.summary}
                  </p>
                  {ev.symbols_json.length > 0 && (
                    <div className="flex flex-wrap gap-1 pt-1">
                      {ev.symbols_json.map((sym) => (
                        <button
                          key={sym}
                          type="button"
                          onClick={() => onOpenStock(sym)}
                          className="v-pill v-mono cursor-pointer border-0"
                          style={{ backgroundColor: "var(--v-paper)", color: "var(--v-accent)" }}
                        >
                          {sym}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          <div className="flex flex-col gap-2 max-h-[540px] overflow-y-auto">
            {overview?.provider_news.map((n, idx) => (
              <div key={idx} className="v-well-md p-3 text-xs">
                <div className="flex items-start justify-between gap-2">
                  <span className="font-semibold text-sm">{n.title}</span>
                  <span className="v-mono shrink-0" style={{ color: "var(--v-ink-3)" }}>
                    {fmtDateTime(n.published_at)}
                  </span>
                </div>
                {n.summary && (
                  <p className="m-0 mt-1" style={{ color: "var(--v-ink-2)" }}>
                    {n.summary}
                  </p>
                )}
              </div>
            ))}
          </div>
        </section>
      </div>

      <ModalDialog
        open={eventModalOpen}
        onClose={() => setEventModalOpen(false)}
        title="手动录入时事 / 行业重要新闻"
        subtitle="补充系统自动快讯未覆盖的政策、研报或产业催化，供 AI 综合分析关联。"
      >
        <form onSubmit={handleAddEvent} className="flex flex-col gap-3">
          <div>
            <label className="block text-xs font-medium mb-1">事件标题 *</label>
            <input required value={evTitle} onChange={(e) => setEvTitle(e.target.value)} className="v-input" autoFocus />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">类别</label>
            <select
              value={evType}
              onChange={(e) => setEvType(e.target.value as "MACRO" | "POLICY" | "SECTOR" | "STOCK")}
              className="v-select"
            >
              <option value="MACRO">MACRO · 宏观</option>
              <option value="POLICY">POLICY · 政策</option>
              <option value="SECTOR">SECTOR · 行业产业链</option>
              <option value="STOCK">STOCK · 个股公告</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">内容摘要 *</label>
            <textarea required rows={3} value={evSummary} onChange={(e) => setEvSummary(e.target.value)} className="v-textarea" />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">关联板块（逗号分隔）</label>
              <input value={evSectors} onChange={(e) => setEvSectors(e.target.value)} placeholder="半导体, AI算力" className="v-input" />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">关联股票代码（逗号分隔）</label>
              <input value={evSymbols} onChange={(e) => setEvSymbols(e.target.value)} placeholder="600519, 000001" className="v-input v-mono" />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setEventModalOpen(false)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={savingEvent} className="v-btn v-btn--primary">
              {savingEvent ? "保存中…" : "保存事件"}
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
