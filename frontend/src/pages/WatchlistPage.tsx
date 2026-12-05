import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ArrowRight, Plus, Trash2 } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { STAGE_LABEL } from "../lib/format";
import type { Stage, Track, WatchlistRead } from "../types/api";
import { LeftTrialBadge, TrackBadge } from "../components/GuidanceBadge";
import { ModalDialog } from "../components/ModalDialog";

export function WatchlistPage({ onOpenStock }: { onOpenStock: (symbol: string) => void }) {
  const [activeTrack, setActiveTrack] = useState<Track>("A");
  const [stageFilter, setStageFilter] = useState<Stage | "ALL">("ALL");
  const [items, setItems] = useState<WatchlistRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [symbol, setSymbol] = useState("");
  const [name, setName] = useState("");
  const [track, setTrack] = useState<Track>("A");
  const [stage, setStage] = useState<Stage>("OBSERVATION");
  const [reason, setReason] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [isLeftTrial, setIsLeftTrial] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.listWatchlist(activeTrack, stageFilter === "ALL" ? undefined : stageFilter);
      setItems(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载标的池失败");
    } finally {
      setLoading(false);
    }
  }, [activeTrack, stageFilter]);

  useEffect(() => {
    load();
  }, [load]);

  const openCreate = () => {
    setSymbol("");
    setName("");
    setTrack(activeTrack);
    setStage("OBSERVATION");
    setReason("");
    setTagsText("");
    setIsLeftTrial(false);
    setModalOpen(true);
  };

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await api.upsertWatchlist({
        symbol: symbol.trim(),
        name: name.trim(),
        track,
        stage,
        reason: reason.trim(),
        tags_json: tagsText
          .split(/[,，]/)
          .map((t) => t.trim())
          .filter(Boolean),
        is_left_trial: isLeftTrial,
      });
      setModalOpen(false);
      setActiveTrack(track);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存标的失败");
    } finally {
      setSubmitting(false);
    }
  };

  const handleStageChange = async (sym: string, nextStage: Stage) => {
    try {
      await api.patchWatchlist(sym, { stage: nextStage });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "更新阶段失败");
    }
  };

  const handleDelete = async (sym: string) => {
    setError(null);
    try {
      await api.deleteWatchlist(sym);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "无法删除标的");
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="v-folio p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="v-kicker">Dual-Track Watchlist Pool</div>
          <h1 className="m-0 text-xl font-bold">双轨分屏标的池</h1>
          <p className="m-0 mt-0.5 text-xs" style={{ color: "var(--v-ink-2)" }}>
            同股同一时刻仅归属单一轨道；未企稳标的锁定在观察池或标为左侧试错。
          </p>
        </div>
        <button type="button" onClick={openCreate} className="v-btn v-btn--primary">
          <Plus size={15} />
          <span>添加标的</span>
        </button>
      </div>

      {/* Track Tabs + Stage Filter */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {(["A", "B"] as Track[]).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setActiveTrack(t)}
              className={`v-btn ${activeTrack === t ? "v-btn--primary" : "v-btn--neutral"}`}
            >
              {t === "A" ? "Track A · 基本面波段主仓" : "Track B · 市场主线龙头"}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1.5 flex-wrap">
          {(["ALL", "OBSERVATION", "READY", "HOLDING"] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStageFilter(st)}
              className={`v-btn ${stageFilter === st ? "v-btn--tonal" : "v-btn--neutral"}`}
              style={{ padding: "5px 10px", fontSize: "12.5px" }}
            >
              {st === "ALL" ? "全部层级" : STAGE_LABEL[st]}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div className="v-callout v-callout--warning text-sm">
          <span>{error}</span>
        </div>
      )}

      <div className="v-folio p-4">
        {loading ? (
          <div className="p-6 text-center text-sm" style={{ color: "var(--v-ink-3)" }}>
            加载中…
          </div>
        ) : items.length === 0 ? (
          <div className="v-well-md p-6 text-center text-sm" style={{ color: "var(--v-ink-3)" }}>
            Track {activeTrack} 当前筛选下暂无标的。可点击右上角“添加标的”或让 Antigravity / Codex 通过 MCP 推送候选池。
          </div>
        ) : (
          <div className="v-table-wrap" tabIndex={0} role="region" aria-label="双轨标的池表格">
            <table className="v-table-dense">
              <thead>
                <tr>
                  <th>代码 / 名称</th>
                  <th>轨道与风控标签</th>
                  <th>池层级</th>
                  <th>入池理由</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <button
                        type="button"
                        onClick={() => onOpenStock(item.symbol)}
                        className="bg-transparent border-0 p-0 text-left cursor-pointer"
                        style={{ color: "var(--v-accent)" }}
                      >
                        <div className="font-semibold">{item.name}</div>
                        <div className="v-mono text-xs">{item.symbol}</div>
                      </button>
                    </td>
                    <td>
                      <div className="flex flex-wrap gap-1.5">
                        <TrackBadge track={item.track} />
                        {item.is_left_trial && <LeftTrialBadge />}
                        {item.tags_json.map((tag) => (
                          <span
                            key={tag}
                            className="v-pill"
                            style={{ backgroundColor: "var(--v-well)", color: "var(--v-ink-2)" }}
                          >
                            {tag}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td>
                      <select
                        value={item.stage}
                        aria-label={`${item.name} 池层级`}
                        onChange={(e) => handleStageChange(item.symbol, e.target.value as Stage)}
                        className="v-select"
                        style={{ width: "110px", padding: "4px 8px", fontSize: "12.5px" }}
                      >
                        <option value="OBSERVATION">观察池</option>
                        <option value="READY">就绪池</option>
                        <option value="HOLDING">持仓池</option>
                      </select>
                    </td>
                    <td className="text-xs max-w-xs" style={{ color: "var(--v-ink-2)" }}>
                      {item.reason || "—"}
                    </td>
                    <td>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => onOpenStock(item.symbol)}
                          className="v-btn v-btn--tonal text-xs"
                          style={{ padding: "5px 10px" }}
                        >
                          <span>研判/回测</span>
                          <ArrowRight size={13} />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDelete(item.symbol)}
                          className="v-btn v-btn--neutral text-xs"
                          style={{ padding: "5px 8px" }}
                          title="移出观察池（有持仓或锁定计划时受护栏保护不可删除）"
                          aria-label={`删除 ${item.symbol}`}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <ModalDialog
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title="加入双轨标的池"
        subtitle="新入池标的默认锁定在同一时刻仅归属单一轨道。"
      >
        <form onSubmit={handleSave} className="flex flex-col gap-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">A 股代码 *</label>
              <input
                required
                value={symbol}
                onChange={(e) => setSymbol(e.target.value)}
                placeholder="如 600519"
                className="v-input v-mono"
                autoFocus
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">股票名称 *</label>
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="如 贵州茅台"
                className="v-input"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">所属轨道</label>
              <select value={track} onChange={(e) => setTrack(e.target.value as Track)} className="v-select">
                <option value="A">Track A · 基本面波段主仓</option>
                <option value="B">Track B · 主线龙头小仓</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">初始层级</label>
              <select value={stage} onChange={(e) => setStage(e.target.value as Stage)} className="v-select">
                <option value="OBSERVATION">观察池 (OBSERVATION)</option>
                <option value="READY">就绪池 (READY)</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium mb-1">入池理由</label>
            <textarea
              rows={2}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="一句话写清核心预期差或主线地位"
              className="v-textarea"
            />
          </div>

          <div>
            <label className="block text-xs font-medium mb-1">标签（逗号分隔）</label>
            <input
              value={tagsText}
              onChange={(e) => setTagsText(e.target.value)}
              placeholder="如 白酒, 业绩确定性, 放量突破"
              className="v-input"
            />
          </div>

          <label className="flex items-center gap-2 text-xs cursor-pointer">
            <input
              type="checkbox"
              checked={isLeftTrial}
              onChange={(e) => setIsLeftTrial(e.target.checked)}
            />
            <span>标记为“左侧试错”（未企稳前强制首仓上限 ≤ 计划总仓位的 1/3）</span>
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setModalOpen(false)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={submitting} className="v-btn v-btn--primary">
              {submitting ? "保存中…" : "保存入池"}
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
