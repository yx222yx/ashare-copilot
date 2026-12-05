import { useState, type FormEvent } from "react";
import { RefreshCw, SlidersHorizontal, Wallet } from "lucide-react";
import { api } from "../lib/api";
import { fmtCompactMoney, fmtMoney, fmtPct, fmtRatioPct } from "../lib/format";
import { computePortfolioTotals } from "../lib/portfolio";
import type { LedgerSummary, SettingsRead, StockQuote } from "../types/api";
import { ModalDialog } from "./ModalDialog";

interface PortfolioCapitalBarProps {
  summary: LedgerSummary | null;
  settings: SettingsRead | null;
  quotes: Record<string, StockQuote>;
  refreshingQuotes: boolean;
  onRefreshQuotes: () => void;
  onSettingsUpdated: () => void;
}

function pnlColor(value: number | null): string {
  if (value == null || Math.abs(value) < 1e-6) return "var(--v-ink)";
  return value > 0 ? "var(--v-err)" : "var(--v-teal-text)";
}

export function PortfolioCapitalBar({
  summary,
  settings,
  quotes,
  refreshingQuotes,
  onRefreshQuotes,
  onSettingsUpdated,
}: PortfolioCapitalBarProps) {
  const [editOpen, setEditOpen] = useState(false);
  const [capitalInput, setCapitalInput] = useState("");
  const [trackAInput, setTrackAInput] = useState("");
  const [trackBInput, setTrackBInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  if (!summary) return null;

  const totals = computePortfolioTotals(summary, quotes);

  const openEditor = () => {
    setCapitalInput(String(settings?.total_capital ?? summary.total_capital));
    setTrackAInput(String(Number(((settings?.track_a_max_ratio ?? 0.75) * 100).toFixed(2))));
    setTrackBInput(String(Number(((settings?.track_b_max_ratio ?? 0.25) * 100).toFixed(2))));
    setSaveError(null);
    setEditOpen(true);
  };

  const handleSaveSettings = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      await api.updateSettings({
        total_capital: Number(capitalInput),
        track_a_max_ratio: Number(trackAInput) / 100,
        track_b_max_ratio: Number(trackBInput) / 100,
      });
      setEditOpen(false);
      onSettingsUpdated();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "保存资金配置失败");
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="v-folio p-4 sm:p-5 flex flex-col gap-3" aria-label="当前持仓资金总览">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Wallet size={16} style={{ color: "var(--v-accent)" }} />
          <h2 className="m-0 text-sm sm:text-base font-semibold">当前持仓资金总览</h2>
          <span className="v-mono text-xs" style={{ color: "var(--v-ink-3)" }}>
            持仓 {totals.totalHoldingsCount} 只
            {totals.totalHoldingsCount > 0 &&
              ` · 实时报价 ${totals.pricedHoldingsCount}/${totals.totalHoldingsCount}`}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {totals.totalHoldingsCount > 0 && (
            <button
              type="button"
              onClick={onRefreshQuotes}
              disabled={refreshingQuotes}
              className="v-btn v-btn--neutral text-xs"
              style={{ padding: "5px 10px" }}
            >
              <RefreshCw size={13} className={refreshingQuotes ? "animate-spin" : ""} />
              <span>{refreshingQuotes ? "刷新报价中…" : "刷新持仓报价"}</span>
            </button>
          )}
          <button
            type="button"
            onClick={openEditor}
            className="v-btn v-btn--tonal text-xs"
            style={{ padding: "5px 10px" }}
          >
            <SlidersHorizontal size={13} />
            <span>设置总资金/配额</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="v-well-md p-3.5">
          <div className="text-xs" style={{ color: "var(--v-ink-2)" }}>
            当前持仓总市值
          </div>
          <div className="v-mono text-lg sm:text-xl font-bold mt-1" style={{ color: "var(--v-ink)" }}>
            ¥{fmtMoney(totals.totalMarketValue)}
          </div>
          <div className="v-mono text-[11px] mt-1" style={{ color: "var(--v-ink-3)" }}>
            总仓位 {fmtRatioPct(totals.positionRatio)} · A {fmtCompactMoney(totals.tracks.A.marketValue)} / B{" "}
            {fmtCompactMoney(totals.tracks.B.marketValue)}
          </div>
        </div>

        <div className="v-well-md p-3.5">
          <div className="text-xs" style={{ color: "var(--v-ink-2)" }}>
            持仓浮动盈亏
          </div>
          <div
            className="v-mono text-lg sm:text-xl font-bold mt-1"
            style={{ color: pnlColor(totals.totalUnrealizedPnl) }}
          >
            {totals.totalUnrealizedPnl == null
              ? totals.totalHoldingsCount === 0
                ? "¥0.00"
                : "待刷新报价"
              : `${totals.totalUnrealizedPnl > 0 ? "+" : ""}¥${fmtMoney(totals.totalUnrealizedPnl)}`}
          </div>
          <div className="v-mono text-[11px] mt-1" style={{ color: pnlColor(totals.totalUnrealizedPnl) }}>
            {totals.totalUnrealizedPnlPct != null
              ? `收益率 ${fmtPct(totals.totalUnrealizedPnlPct)}`
              : "—"}
            {totals.totalTodayPnl != null && (
              <span style={{ color: pnlColor(totals.totalTodayPnl) }}>
                {" "}
                · 今日 {totals.totalTodayPnl > 0 ? "+" : ""}¥{fmtMoney(totals.totalTodayPnl)}
              </span>
            )}
          </div>
        </div>

        <div className="v-well-md p-3.5">
          <div className="text-xs" style={{ color: "var(--v-ink-2)" }}>
            总资金与估算可用
          </div>
          <div className="v-mono text-lg sm:text-xl font-bold mt-1" style={{ color: "var(--v-ink)" }}>
            ¥{fmtCompactMoney(totals.estimatedAvailableCash)}
          </div>
          <div className="v-mono text-[11px] mt-1" style={{ color: "var(--v-ink-3)" }}>
            总资金 ¥{fmtCompactMoney(totals.totalCapital)} · 成本 ¥{fmtCompactMoney(totals.totalCostValue)}
          </div>
        </div>

        <div className="v-well-md p-3.5">
          <div className="text-xs" style={{ color: "var(--v-ink-2)" }}>
            累计已实现盈亏
          </div>
          <div
            className="v-mono text-lg sm:text-xl font-bold mt-1"
            style={{ color: pnlColor(totals.totalRealizedPnl) }}
          >
            {totals.totalRealizedPnl > 0 ? "+" : ""}¥{fmtMoney(totals.totalRealizedPnl)}
          </div>
          <div className="v-mono text-[11px] mt-1" style={{ color: "var(--v-ink-3)" }}>
            A {fmtMoney(totals.tracks.A.realizedPnl)} · B {fmtMoney(totals.tracks.B.realizedPnl)}
          </div>
        </div>
      </div>

      <ModalDialog
        open={editOpen}
        onClose={() => setEditOpen(false)}
        title="配置账户总资金与双轨配额"
        subtitle="总资金将用于计算持仓仓位占比、可用资金及轨道上限护栏。"
      >
        <form onSubmit={handleSaveSettings} className="flex flex-col gap-3">
          {saveError && (
            <div className="v-callout v-callout--alert text-xs">
              <span>{saveError}</span>
            </div>
          )}
          <div>
            <label className="block text-xs font-medium mb-1">账户总资金 (¥) *</label>
            <input
              required
              type="number"
              step="0.01"
              min="0.01"
              value={capitalInput}
              onChange={(e) => setCapitalInput(e.target.value)}
              className="v-input v-mono"
              autoFocus
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium mb-1">Track A 主仓上限 (%)</label>
              <input
                required
                type="number"
                step="0.1"
                min="0"
                max="100"
                value={trackAInput}
                onChange={(e) => setTrackAInput(e.target.value)}
                className="v-input v-mono"
              />
            </div>
            <div>
              <label className="block text-xs font-medium mb-1">Track B 龙头上限 (%)</label>
              <input
                required
                type="number"
                step="0.1"
                min="0"
                max="100"
                value={trackBInput}
                onChange={(e) => setTrackBInput(e.target.value)}
                className="v-input v-mono"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setEditOpen(false)} className="v-btn v-btn--neutral">
              取消
            </button>
            <button type="submit" disabled={saving} className="v-btn v-btn--primary">
              {saving ? "保存中…" : "保存配置"}
            </button>
          </div>
        </form>
      </ModalDialog>
    </section>
  );
}
