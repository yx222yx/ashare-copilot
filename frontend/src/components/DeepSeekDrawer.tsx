import { useEffect, useState, type FormEvent } from "react";
import { Bot, Send, Sparkles, X } from "lucide-react";
import { api } from "../lib/api";
import type { QuickAssistResponse } from "../types/api";

interface DeepSeekDrawerProps {
  open: boolean;
  onClose: () => void;
  symbol: string;
  draftId?: number;
  hasLiveHolding: boolean;
  onSavedAnalysis: () => void;
}

type AssistMode = "stock_check" | "holding_check" | "draft_tweak";

export function DeepSeekDrawer({
  open,
  onClose,
  symbol,
  draftId,
  hasLiveHolding,
  onSavedAnalysis,
}: DeepSeekDrawerProps) {
  const [mode, setMode] = useState<AssistMode>(hasLiveHolding ? "holding_check" : "stock_check");
  const [question, setQuestion] = useState("");
  const [useReasoner, setUseReasoner] = useState(false);
  const [loading, setLoading] = useState(false);
  const [response, setResponse] = useState<QuickAssistResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const runAssist = async (e: FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      let res: QuickAssistResponse;
      if (mode === "holding_check") {
        res = await api.aiHoldingCheck(symbol, question.trim() || undefined, useReasoner);
      } else if (mode === "draft_tweak") {
        res = await api.aiDraftTweak(
          symbol,
          question.trim() || "请帮我评估当前策略参数是否容易半山腰重仓或过早止盈",
          draftId
        );
      } else {
        res = await api.aiStockCheck(symbol, question.trim() || undefined, useReasoner);
      }
      setResponse(res);
      if (res.analysis) {
        onSavedAnalysis();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "DeepSeek 请求失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <aside
      aria-label="DeepSeek 快捷即时问询抽屉"
      className="fixed inset-y-0 right-0 z-40 w-full max-w-md v-folio p-5 flex flex-col gap-4 v-drawer-panel overflow-y-auto"
      style={{
        boxShadow: "-12px 0 36px rgba(21,20,26,0.22)",
        borderLeft: "1px solid var(--v-rule)",
        borderRadius: 0,
      }}
    >
      <div className="flex items-start justify-between gap-3 pb-3" style={{ borderBottom: "1px solid var(--v-rule)" }}>
        <div className="flex items-center gap-2">
          <Bot size={18} style={{ color: "var(--v-accent)" }} />
          <div>
            <h2 className="m-0 text-base font-semibold">DeepSeek 快捷辅助 · {symbol}</h2>
            <p className="m-0 text-xs" style={{ color: "var(--v-ink-2)" }}>
              自动注入后端实时量价、财报与计划事实；深度选股复盘仍建议用 Antigravity / Codex。
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="v-btn v-btn--neutral"
          style={{ padding: "6px 8px" }}
          aria-label="关闭 DeepSeek 抽屉"
        >
          <X size={16} />
        </button>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {(
          [
            ["stock_check", "位置体检"],
            ["holding_check", "持仓去留核验"],
            ["draft_tweak", "草案参数微调"],
          ] as const
        ).map(([m, label]) => (
          <button
            key={m}
            type="button"
            onClick={() => setMode(m)}
            className={`v-btn ${mode === m ? "v-btn--primary" : "v-btn--neutral"}`}
            style={{ padding: "6px 11px", fontSize: "12.5px" }}
          >
            {label}
          </button>
        ))}
      </div>

      <form onSubmit={runAssist} className="flex flex-col gap-3">
        <textarea
          rows={3}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={
            mode === "holding_check"
              ? "例如：今天刚好回本一点，按计划我该拿住还是减压？"
              : mode === "draft_tweak"
                ? "例如：我想把止损设在20日线下方2%，这样合适吗？"
                : "输入你想核对的问题，留空则做默认全维体检"
          }
          className="v-textarea"
        />

        <div className="flex items-center justify-between gap-2">
          <label className="flex items-center gap-2 text-xs cursor-pointer">
            <input
              type="checkbox"
              checked={useReasoner}
              onChange={(e) => setUseReasoner(e.target.checked)}
            />
            <span>启用 deepseek-reasoner 深度推理</span>
          </label>
          <button type="submit" disabled={loading} className="v-btn v-btn--primary">
            <Send size={14} />
            <span>{loading ? "推演中…" : "发送事实并分析"}</span>
          </button>
        </div>
      </form>

      {error && (
        <div className="v-callout v-callout--alert text-xs">
          <span>{error}</span>
        </div>
      )}

      {response && (
        <div className="flex flex-col gap-3">
          {!response.configured && (
            <div className="v-callout v-callout--warning text-xs">
              <div>
                <div className="font-semibold">尚未配置 DEEPSEEK_API_KEY</div>
                <p className="m-0 mt-1" style={{ color: "var(--v-ink-2)" }}>
                  {response.message || "请在根目录 .env 中填写 DEEPSEEK_API_KEY 后重启后端，或继续通过 Antigravity / Codex MCP 写入分析结论。"}
                </p>
              </div>
            </div>
          )}

          {response.result && (
            <div className="v-well-md p-3.5 flex flex-col gap-2.5 text-sm">
              <div className="flex items-center justify-between">
                <span className="v-pill" style={{ backgroundColor: "var(--v-accent-soft)", color: "var(--v-accent)" }}>
                  <Sparkles size={12} />
                  <span>{response.model ?? "deepseek"}</span>
                </span>
                {response.fact_hash && (
                  <span className="v-mono text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                    事实哈希 #{response.fact_hash.slice(0, 8)}
                  </span>
                )}
              </div>

              {response.result.summary && <p className="m-0 leading-relaxed">{response.result.summary}</p>}

              {response.result.key_points_json && response.result.key_points_json.length > 0 && (
                <div>
                  <div className="text-xs font-semibold mb-1" style={{ color: "var(--v-ink-2)" }}>
                    关键依据
                  </div>
                  <ul className="m-0 pl-4 text-xs flex flex-col gap-1">
                    {response.result.key_points_json.map((pt, i) => (
                      <li key={i}>{pt}</li>
                    ))}
                  </ul>
                </div>
              )}

              {response.result.risks_json && response.result.risks_json.length > 0 && (
                <div>
                  <div className="text-xs font-semibold mb-1" style={{ color: "var(--v-orange-text)" }}>
                    风险提示
                  </div>
                  <ul className="m-0 pl-4 text-xs flex flex-col gap-1">
                    {response.result.risks_json.map((rk, i) => (
                      <li key={i}>{rk}</li>
                    ))}
                  </ul>
                </div>
              )}

              {response.result.raw_markdown && (
                <pre
                  className="m-0 p-2.5 rounded text-xs overflow-x-auto whitespace-pre-wrap"
                  style={{ backgroundColor: "var(--v-paper)", color: "var(--v-ink-2)" }}
                >
                  {response.result.raw_markdown}
                </pre>
              )}
            </div>
          )}
        </div>
      )}
    </aside>
  );
}
