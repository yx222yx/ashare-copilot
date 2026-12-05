import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, BellRing, Check, RefreshCw, ShieldAlert, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import {
  DEVIATION_LABEL,
  fmtCompactMoney,
  fmtDateTime,
  fmtMoney,
  fmtPct,
  fmtRatioPct,
  STAGE_LABEL,
} from "../lib/format";
import type {
  AlertRead,
  CatalystHighlight,
  GlobalMarket,
  Guidance,
  LedgerSummary,
  MarketOverview,
  PlanRead,
  SettingsRead,
  StockQuote,
  Track,
  WatchlistRead,
} from "../types/api";
import { computeHoldingValuation, computePortfolioTotals } from "../lib/portfolio";
import { GuidanceBadge, LeftTrialBadge, PlanStatusBadge, TrackBadge } from "../components/GuidanceBadge";
import { PortfolioCapitalBar } from "../components/PortfolioCapitalBar";

interface DashboardPageProps {
  onOpenStock: (symbol: string) => void;
  onOpenCatalysts: () => void;
  onOpenLedger: () => void;
  onAlertsChanged: (unreadCount: number) => void;
}

export function DashboardPage({
  onOpenStock,
  onOpenCatalysts,
  onOpenLedger,
  onAlertsChanged,
}: DashboardPageProps) {
  const [activeMobileTrack, setActiveMobileTrack] = useState<Track>("A");
  const [settings, setSettings] = useState<SettingsRead | null>(null);
  const [ledger, setLedger] = useState<LedgerSummary | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistRead[]>([]);
  const [plans, setPlans] = useState<PlanRead[]>([]);
  const [alerts, setAlerts] = useState<AlertRead[]>([]);
  const [highlights, setHighlights] = useState<Record<string, CatalystHighlight[]>>({});
  const [overview, setOverview] = useState<MarketOverview | null>(null);
  const [globalMkt, setGlobalMkt] = useState<GlobalMarket | null>(null);
  const [guidances, setGuidances] = useState<Record<string, Guidance>>({});
  const [quotes, setQuotes] = useState<Record<string, StockQuote>>({});
  const [refreshingQuotes, setRefreshingQuotes] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, l, w, p, a, h] = await Promise.all([
        api.getSettings(),
        api.getLedgerSummary(),
        api.listWatchlist(),
        api.listPlans(),
        api.listAlerts(),
        api.getCatalystHighlights(),
      ]);
      setSettings(s);
      setLedger(l);
      setWatchlist(w);
      setPlans(p);
      setAlerts(a);
      setHighlights(h);
      onAlertsChanged(a.filter((x) => !x.is_read).length);

      // Market overview, global snapshot & holding quotes load independently
      api.getMarketOverview().then(setOverview).catch(() => setOverview(null));
      api.getGlobalMarket().then(setGlobalMkt).catch(() => setGlobalMkt(null));
      fetchHoldingQuotes(l, false);

      const liveSymbols = Array.from(
        new Set(p.filter((x) => x.status === "LOCKED" || x.status === "ACTIVE").map((x) => x.symbol))
      );
      if (liveSymbols.length > 0) {
        const entries = await Promise.all(
          liveSymbols.map(async (sym) => {
            try {
              const g = await api.getGuidance(sym);
              return [sym, g] as const;
            } catch {
              return null;
            }
          })
        );
        const map: Record<string, Guidance> = {};
        for (const item of entries) {
          if (item) map[item[0]] = item[1];
        }
        setGuidances(map);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载驾驶舱失败");
    } finally {
      setLoading(false);
    }
  }, [onAlertsChanged, fetchHoldingQuotes]);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const handleScan = async () => {
    setScanning(true);
    try {
      await api.scanAlerts();
      await loadDashboard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "扫描信号失败");
    } finally {
      setScanning(false);
    }
  };

  const handleMarkRead = async (id: number) => {
    try {
      await api.readAlert(id);
      const next = alerts.map((a) => (a.id === id ? { ...a, is_read: true } : a));
      setAlerts(next);
      onAlertsChanged(next.filter((x) => !x.is_read).length);
    } catch {
      // ignore
    }
  };

  const renderTrackColumn = (track: Track) => {
    const isA = track === "A";
    const maxRatio = isA ? (settings?.track_a_max_ratio ?? 0.75) : (settings?.track_b_max_ratio ?? 0.25);
    const trackSummary = ledger?.tracks[track];
    const usedRatio = trackSummary?.exposure_ratio ?? 0;
    const pctFill = maxRatio > 0 ? Math.min(100, (usedRatio / maxRatio) * 100) : 0;
    const overAllocated = usedRatio > maxRatio + 1e-6;

    const trackPlans = plans.filter(
      (p) => p.track === track && (p.status === "LOCKED" || p.status === "ACTIVE" || p.status === "DRAFT")
    );
    const trackWatch = watchlist.filter((w) => w.track === track);
    const holdings = trackSummary?.holdings ?? [];
    const devEntries = Object.entries(trackSummary?.deviation_counts ?? {}).filter(([, c]) => (c ?? 0) > 0);
    const portfolioTotals = ledger ? computePortfolioTotals(ledger, quotes) : null;
    const trackVal = portfolioTotals?.tracks[track];

    return (
      <section className="v-folio p-4 sm:p-5 flex flex-col gap-4" aria-label={isA ? "Track A 面板" : "Track B 面板"}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <TrackBadge track={track} />
            <h2 className="m-0 mt-1.5 text-lg font-semibold">
              {isA ? "基本面 + 右侧波段主仓" : "市场主线与龙头跟踪"}
            </h2>
            <p className="m-0 text-xs" style={{ color: "var(--v-ink-2)" }}>
              {isA ? "数周至数月 · 严防半山腰重仓与刚回本全清" : "1~2周情绪周期 · 硬上限隔离，禁止亏损被动转长线"}
            </p>
          </div>
          <div className="text-right">
            <div className="text-xs" style={{ color: "var(--v-ink-3)" }}>
              持仓市值 / 浮盈亏
            </div>
            <div className="v-mono text-sm font-semibold">
              ¥{fmtMoney(trackVal?.marketValue ?? 0)}
              {trackVal?.unrealizedPnl != null && (
                <span
                  className="ml-1.5"
                  style={{
                    color:
                      trackVal.unrealizedPnl > 0
                        ? "var(--v-err)"
                        : trackVal.unrealizedPnl < 0
                          ? "var(--v-teal-text)"
                          : "var(--v-ink)",
                  }}
                >
                  {trackVal.unrealizedPnl > 0 ? "+" : ""}¥{fmtMoney(trackVal.unrealizedPnl)} (
                  {fmtPct(trackVal.unrealizedPnlPct)})
                </span>
              )}
            </div>
            <div className="v-mono text-[11px]" style={{ color: "var(--v-ink-3)" }}>
              已实现{" "}
              <span
                style={{
                  color:
                    (trackSummary?.realized_pnl ?? 0) > 0
                      ? "var(--v-err)"
                      : (trackSummary?.realized_pnl ?? 0) < 0
                        ? "var(--v-teal-text)"
                        : "var(--v-ink-3)",
                }}
              >
                {fmtMoney(trackSummary?.realized_pnl ?? 0)}
              </span>
            </div>
          </div>
        </div>

        {/* Track Quota Bar */}
        <div className="v-well-md p-3.5">
          <div className="flex items-center justify-between text-xs mb-1.5">
            <span style={{ color: "var(--v-ink-2)" }}>轨道仓位占用 / 配额上限</span>
            <span
              className="v-mono font-semibold"
              style={{ color: overAllocated ? "var(--v-orange-text)" : "var(--v-ink)" }}
            >
              {fmtRatioPct(usedRatio)} / {fmtRatioPct(maxRatio, 0)}（{fmtCompactMoney(trackSummary?.cost_value ?? 0)}）
            </span>
          </div>
          <div className="w-full h-2 rounded-full overflow-hidden" style={{ backgroundColor: "var(--v-recessed)" }}>
            <div
              className="h-full rounded-full transition-all"
              style={{
                width: `${pctFill}%`,
                backgroundColor: overAllocated
                  ? "var(--v-orange)"
                  : isA
                    ? "var(--v-accent)"
                    : "var(--v-teal)",
              }}
            />
          </div>
          {devEntries.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {devEntries.map(([k, count]) => (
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
        </div>

        {/* Holdings & Guidance */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <h3 className="m-0 text-sm font-semibold">持仓执行指导 ({holdings.length})</h3>
            <button type="button" onClick={onOpenLedger} className="v-btn v-btn--neutral text-xs" style={{ padding: "4px 10px" }}>
              记账 / 补救
            </button>
          </div>
          {holdings.length === 0 ? (
            <div className="v-well-md p-3 text-xs" style={{ color: "var(--v-ink-3)" }}>
              当前轨道暂无真实持仓。
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {holdings.map((h) => {
                const g = guidances[h.symbol];
                const hl = highlights[h.symbol] ?? [];
                const val = computeHoldingValuation(h, quotes[h.symbol]);
                const pnlCol =
                  val.unrealizedPnl == null
                    ? "var(--v-ink-2)"
                    : val.unrealizedPnl > 0
                      ? "var(--v-err)"
                      : val.unrealizedPnl < 0
                        ? "var(--v-teal-text)"
                        : "var(--v-ink)";
                const dayCol =
                  val.changePct == null
                    ? "var(--v-ink-3)"
                    : val.changePct >= 0
                      ? "var(--v-err)"
                      : "var(--v-teal-text)";
                return (
                  <div
                    key={h.symbol}
                    onClick={() => onOpenStock(h.symbol)}
                    className="v-well-md p-3 cursor-pointer v-card-lift"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-sm">{h.name}</span>
                        <span className="v-mono text-xs" style={{ color: "var(--v-ink-3)" }}>
                          {h.symbol}
                        </span>
                        {h.needs_remedy_plan && (
                          <span
                            className="v-pill text-[11px]"
                            style={{ backgroundColor: "var(--v-err-soft)", color: "var(--v-err)" }}
                          >
                            缺补救计划
                          </span>
                        )}
                        {g ? (
                          <GuidanceBadge state={g.guidance_state} />
                        ) : (
                          <span className="v-pill text-[11px]" style={{ backgroundColor: "var(--v-paper)", color: "var(--v-ink-3)" }}>
                            无活跃计划
                          </span>
                        )}
                      </div>
                      <div className="text-right v-mono">
                        <div className="text-sm font-bold" style={{ color: "var(--v-ink)" }}>
                          ¥{fmtMoney(val.marketValue)}
                        </div>
                        <div className="text-xs font-semibold" style={{ color: pnlCol }}>
                          {val.unrealizedPnl != null
                            ? `${val.unrealizedPnl > 0 ? "+" : ""}¥${fmtMoney(val.unrealizedPnl)} (${fmtPct(val.unrealizedPnlPct)})`
                            : "现价未刷新"}
                        </div>
                      </div>
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-xs v-mono" style={{ color: "var(--v-ink-2)" }}>
                      <span>
                        {h.shares} 股 · 成本 {fmtMoney(h.avg_cost)} · 占总资 {fmtRatioPct(h.exposure_ratio)}
                      </span>
                      <span>
                        {val.price != null ? (
                          <>
                            现价 ¥{fmtMoney(val.price)}{" "}
                            <strong style={{ color: dayCol }}>{fmtPct(val.changePct)}</strong>
                          </>
                        ) : (
                          "现价待拉取"
                        )}
                      </span>
                    </div>
                    {g && (
                      <p className="m-0 mt-1 text-xs" style={{ color: "var(--v-ink-2)" }}>
                        {g.message}
                      </p>
                    )}
                    {hl.length > 0 && (
                      <div className="mt-1.5 flex items-center gap-1.5 text-[11px]" style={{ color: "var(--v-accent)" }}>
                        <Sparkles size={12} />
                        <span>有 {hl.length} 条催化/风险简报待复核（未改写锁定计划）</span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Locked / Draft Plans & Watchlist Preview */}
        <div>
          <h3 className="m-0 text-sm font-semibold mb-2">
            策略计划与观察池（计划 {trackPlans.length} · 观察 {trackWatch.length}）
          </h3>
          {trackPlans.length === 0 && trackWatch.length === 0 ? (
            <div className="v-well-md p-3 text-xs" style={{ color: "var(--v-ink-3)" }}>
              暂无计划或观察标的，前往“双轨标的池”或通过 Antigravity / Codex MCP 添加。
            </div>
          ) : (
            <div className="v-table-wrap" tabIndex={0} role="region" aria-label={`Track ${track} 标的计划表`}>
              <table className="v-table-dense">
                <thead>
                  <tr>
                    <th>标的</th>
                    <th>阶段 / 计划</th>
                    <th className="num">止损 / 买区</th>
                    <th>提示</th>
                  </tr>
                </thead>
                <tbody>
                  {trackPlans.slice(0, 6).map((p) => {
                    const hl = highlights[p.symbol] ?? [];
                    return (
                      <tr key={`plan-${p.id}`} onClick={() => onOpenStock(p.symbol)} className="cursor-pointer">
                        <td>
                          <div className="font-medium">{p.name}</div>
                          <div className="v-mono text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                            {p.symbol}
                          </div>
                        </td>
                        <td>
                          <div className="flex flex-wrap gap-1">
                            <PlanStatusBadge status={p.status} />
                            {p.is_left_trial && <LeftTrialBadge />}
                          </div>
                        </td>
                        <td className="num text-xs">
                          <div>止损 {fmtMoney(p.stop_loss_price)}</div>
                          <div style={{ color: "var(--v-ink-3)" }}>
                            买 {fmtMoney(p.entry_low)}~{fmtMoney(p.entry_high)}
                          </div>
                        </td>
                        <td className="text-xs">
                          {hl.length > 0 ? (
                            <span className="v-pill" style={{ backgroundColor: "var(--v-accent-soft)", color: "var(--v-accent)" }}>
                              简报×{hl.length}
                            </span>
                          ) : (
                            <span style={{ color: "var(--v-ink-3)" }}>—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {trackWatch
                    .filter((w) => !trackPlans.some((p) => p.symbol === w.symbol))
                    .slice(0, 5)
                    .map((w) => (
                      <tr key={`watch-${w.id}`} onClick={() => onOpenStock(w.symbol)} className="cursor-pointer">
                        <td>
                          <div className="font-medium">{w.name}</div>
                          <div className="v-mono text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                            {w.symbol}
                          </div>
                        </td>
                        <td>
                          <div className="flex flex-wrap gap-1">
                            <span className="v-pill" style={{ backgroundColor: "var(--v-well)", color: "var(--v-ink-2)" }}>
                              {STAGE_LABEL[w.stage]}
                            </span>
                            {w.is_left_trial && <LeftTrialBadge />}
                          </div>
                        </td>
                        <td className="num text-xs" style={{ color: "var(--v-ink-3)" }}>
                          尚未制定计划
                        </td>
                        <td className="text-xs truncate max-w-[120px]" style={{ color: "var(--v-ink-2)" }}>
                          {w.reason || "—"}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>
    );
  };

  const unreadAlerts = alerts.filter((a) => !a.is_read);

  return (
    <div className="flex flex-col gap-5">
      {/* Top Strip: Market Breadth + Overnight Global Strip + Signal Scan */}
      <div className="v-folio p-4 sm:p-5 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="v-kicker">Market Pulse & Guardrail Sentinel</div>
            <h1 className="m-0 text-xl sm:text-2xl font-bold tracking-tight">今日决策驾驶舱</h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={onOpenCatalysts} className="v-btn v-btn--neutral">
              全球视野与新闻催化
            </button>
            <button type="button" onClick={handleScan} disabled={scanning} className="v-btn v-btn--primary">
              <RefreshCw size={14} className={scanning ? "animate-spin" : ""} />
              <span>{scanning ? "扫描中…" : "立即扫描持仓信号"}</span>
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div className="v-well-md p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-semibold" style={{ color: "var(--v-ink-2)" }}>
              A 股大盘概览
            </span>
            {overview ? (
              <div className="flex flex-wrap items-center gap-3 v-mono">
                {overview.indices.slice(0, 3).map((idx) => (
                  <span key={idx.symbol}>
                    {idx.name}{" "}
                    <strong
                      style={{
                        color:
                          (idx.change_pct ?? 0) >= 0 ? "var(--v-err)" : "var(--v-teal-text)",
                      }}
                    >
                      {fmtPct(idx.change_pct)}
                    </strong>
                  </span>
                ))}
                <span style={{ color: "var(--v-ink-2)" }}>
                  涨/跌 {overview.breadth.advancing}/{overview.breadth.declining}
                </span>
              </div>
            ) : (
              <span style={{ color: "var(--v-ink-3)" }}>离线或待拉取（不影响本地护栏功能）</span>
            )}
          </div>

          <div className="v-well-md p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-semibold" style={{ color: "var(--v-ink-2)" }}>
              隔夜外盘映射
            </span>
            {globalMkt ? (
              <div className="flex flex-wrap items-center gap-3 v-mono">
                {globalMkt.instruments.slice(0, 4).map((ins) => (
                  <span key={ins.symbol}>
                    {ins.name}{" "}
                    <strong
                      style={{
                        color:
                          (ins.change_pct ?? 0) >= 0 ? "var(--v-err)" : "var(--v-teal-text)",
                      }}
                    >
                      {fmtPct(ins.change_pct)}
                    </strong>
                  </span>
                ))}
              </div>
            ) : (
              <span style={{ color: "var(--v-ink-3)" }}>暂无外盘快照</span>
            )}
          </div>
        </div>
      </div>

      {error && (
        <div className="v-callout v-callout--alert text-sm">
          <ShieldAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      <PortfolioCapitalBar
        summary={ledger}
        settings={settings}
        quotes={quotes}
        refreshingQuotes={refreshingQuotes}
        onRefreshQuotes={() => ledger && fetchHoldingQuotes(ledger, true)}
        onSettingsUpdated={loadDashboard}
      />

      {/* Active Signal Alerts */}
      {unreadAlerts.length > 0 && (
        <div className="v-folio p-4">
          <div className="flex items-center justify-between mb-2.5">
            <div className="flex items-center gap-2">
              <BellRing size={16} style={{ color: "var(--v-orange-text)" }} />
              <h2 className="m-0 text-sm font-semibold">待处理信号提示 ({unreadAlerts.length})</h2>
            </div>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {unreadAlerts.slice(0, 6).map((al) => (
              <div
                key={al.id}
                className={`v-callout ${
                  al.severity === "CRITICAL"
                    ? "v-callout--alert"
                    : al.severity === "WARN"
                      ? "v-callout--warning"
                      : "v-callout--insight"
                } justify-between items-center`}
              >
                <div className="cursor-pointer" onClick={() => onOpenStock(al.symbol)}>
                  <div className="flex items-center gap-2 text-xs font-semibold">
                    <span className="v-mono">{al.symbol}</span>
                    <GuidanceBadge state={al.guidance_state} />
                    {al.trigger_price != null && (
                      <span className="v-mono">@ {fmtMoney(al.trigger_price)}</span>
                    )}
                  </div>
                  <p className="m-0 mt-1 text-xs" style={{ color: "var(--v-ink-2)" }}>
                    {al.message} · {fmtDateTime(al.created_at)}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => handleMarkRead(al.id)}
                  className="v-btn v-btn--neutral text-xs shrink-0"
                  style={{ padding: "5px 8px" }}
                  title="标记已读"
                >
                  <Check size={13} />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Mobile Track Switcher */}
      <div className="flex lg:hidden gap-2">
        {(["A", "B"] as Track[]).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setActiveMobileTrack(t)}
            className={`flex-1 v-btn ${activeMobileTrack === t ? "v-btn--primary" : "v-btn--neutral"}`}
          >
            {t === "A" ? "Track A · 基本面主仓" : "Track B · 主线龙头"}
          </button>
        ))}
      </div>

      {/* Separated Dual-Track Workspace (Side-by-Side on Desktop, Tabbed on Mobile) */}
      {loading ? (
        <div className="v-folio p-8 text-center text-sm" style={{ color: "var(--v-ink-3)" }}>
          正在加载双轨驾驶舱数据…
        </div>
      ) : (
        <>
          <div className="hidden lg:grid lg:grid-cols-2 gap-5">
            {renderTrackColumn("A")}
            {renderTrackColumn("B")}
          </div>
          <div className="lg:hidden">{renderTrackColumn(activeMobileTrack)}</div>
        </>
      )}

      {ledger &&
        (ledger.tracks.A.holdings.some((h) => h.needs_remedy_plan) ||
          ledger.tracks.B.holdings.some((h) => h.needs_remedy_plan)) && (
          <div className="v-callout v-callout--warning items-center justify-between flex-wrap gap-3">
            <div className="flex items-center gap-2 text-sm">
              <AlertTriangle size={16} style={{ color: "var(--v-orange-text)" }} />
              <span>检测到计划外买入持仓尚未绑定“补救跟踪计划 (Remedy Plan)”，请尽快补设止损保护。</span>
            </div>
            <button type="button" onClick={onOpenLedger} className="v-btn v-btn--warn">
              前往账本补签
            </button>
          </div>
        )}
    </div>
  );
}
