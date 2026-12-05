import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowDownUp, BarChart3, Layers, Plus, RefreshCw, Search, TrendingDown, TrendingUp } from "lucide-react";
import { api } from "../lib/api";
import { fmtCompactMoney, fmtDateTime, fmtMoney, fmtPct } from "../lib/format";
import type {
  DailyBar,
  MarketOverview,
  SectorDetail,
  SectorFlow,
  Track,
} from "../types/api";
import { StockKlineChart } from "../components/StockKlineChart";

interface MarketPageProps {
  theme: "light" | "dark";
  onOpenStock: (symbol: string) => void;
}

type SortColumn = "name" | "change_pct" | "net_inflow" | "turnover";
type SortDir = "asc" | "desc";

export function MarketPage({ theme, onOpenStock }: MarketPageProps) {
  const [overview, setOverview] = useState<MarketOverview | null>(null);
  const [selectedIndex, setSelectedIndex] = useState("sh000001");
  const [indexBars, setIndexBars] = useState<DailyBar[]>([]);
  const [chartDays, setChartDays] = useState(120);
  const [loadingBars, setLoadingBars] = useState(false);

  const [sectorKind, setSectorKind] = useState<"industry" | "concept">("industry");
  const [sectors, setSectors] = useState<SectorFlow[]>([]);
  const [sectorQuery, setSectorQuery] = useState("");
  const [sortCol, setSortCol] = useState<SortColumn>("net_inflow");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [sortStatus, setSortStatus] = useState("");

  const [activeSector, setActiveSector] = useState<SectorFlow | null>(null);
  const [detailOrder, setDetailOrder] = useState<"desc" | "asc">("desc");
  const [sectorDetail, setSectorDetail] = useState<SectorDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [addedFeedback, setAddedFeedback] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadIndexBars = useCallback(async (indexCode: string, days: number, refresh = false) => {
    setLoadingBars(true);
    try {
      const bars = await api.getIndexBars(indexCode, days, refresh);
      setIndexBars(bars);
    } catch {
      setIndexBars([]);
    } finally {
      setLoadingBars(false);
    }
  }, []);

  const loadSectorDetail = useCallback(
    async (sector: SectorFlow, order: "desc" | "asc", refresh = false) => {
      if (!sector.code) {
        setDetailError("当前板块数据源未提供板块代码，无法展开成分股明细。");
        setSectorDetail(null);
        return;
      }
      setLoadingDetail(true);
      setDetailError(null);
      try {
        const res = await api.getSectorDetail(sector.code, sector.kind, sector.name, 30, refresh, order);
        setSectorDetail(res);
      } catch (err) {
        setDetailError(err instanceof Error ? err.message : "加载板块成分股失败");
        setSectorDetail(null);
      } finally {
        setLoadingDetail(false);
      }
    },
    []
  );

  const loadSectors = useCallback(async (kind: "industry" | "concept", refresh = false) => {
    const list = await api.getSectors(kind, 40, refresh);
    setSectors(list);
    return list;
  }, []);

  const loadAll = useCallback(
    async (refresh = false) => {
      if (refresh) setRefreshing(true);
      else setLoading(true);
      setError(null);
      try {
        const [ov, secList] = await Promise.all([
          api.getMarketOverview(refresh),
          loadSectors(sectorKind, refresh),
        ]);
        setOverview(ov);
        const firstIdx = ov.indices.find((i) => i.symbol === selectedIndex)?.symbol ?? ov.indices[0]?.symbol ?? "sh000001";
        setSelectedIndex(firstIdx);
        await loadIndexBars(firstIdx, chartDays, refresh);

        if (activeSector && secList.some((s) => s.code && s.code === activeSector.code)) {
          await loadSectorDetail(activeSector, detailOrder, refresh);
        } else if (secList.length > 0 && secList[0].code) {
          setActiveSector(secList[0]);
          await loadSectorDetail(secList[0], detailOrder, refresh);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "加载大盘与板块数据失败");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [sectorKind, selectedIndex, chartDays, activeSector, detailOrder, loadSectors, loadIndexBars, loadSectorDetail]
  );

  useEffect(() => {
    loadAll(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleKindChange = async (nextKind: "industry" | "concept") => {
    if (nextKind === sectorKind) return;
    setSectorKind(nextKind);
    setSectorQuery("");
    try {
      const list = await loadSectors(nextKind, false);
      if (list.length > 0 && list[0].code) {
        setActiveSector(list[0]);
        await loadSectorDetail(list[0], detailOrder, false);
      } else {
        setActiveSector(null);
        setSectorDetail(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "切换板块榜单失败");
    }
  };

  const handleSelectIndex = async (code: string) => {
    setSelectedIndex(code);
    await loadIndexBars(code, chartDays, false);
  };

  const handleSort = (col: SortColumn, label: string) => {
    const nextDir: SortDir = sortCol === col ? (sortDir === "desc" ? "asc" : "desc") : "desc";
    setSortCol(col);
    setSortDir(nextDir);
    setSortStatus(`已按${label}${nextDir === "desc" ? "降序" : "升序"}排列`);
  };

  const filteredAndSortedSectors = useMemo(() => {
    const q = sectorQuery.trim().toLowerCase();
    const collator = new Intl.Collator("zh-CN", { numeric: true, sensitivity: "base" });
    const rows = q
      ? sectors.filter(
          (s) =>
            s.name.toLowerCase().includes(q) ||
            (s.leader_name ?? "").toLowerCase().includes(q) ||
            (s.leader_symbol ?? "").includes(q)
        )
      : [...sectors];
    const factor = sortDir === "asc" ? 1 : -1;
    return rows.sort((a, b) => {
      if (sortCol === "name") return factor * collator.compare(a.name, b.name);
      const valA = a[sortCol] ?? Number.NEGATIVE_INFINITY;
      const valB = b[sortCol] ?? Number.NEGATIVE_INFINITY;
      return factor * (valA - valB);
    });
  }, [sectors, sectorQuery, sortCol, sortDir]);

  const handleAddWatch = async (symbol: string, name: string, track: Track) => {
    setAddedFeedback(null);
    try {
      await api.upsertWatchlist({
        symbol,
        name,
        track,
        stage: "OBSERVATION",
        reason: activeSector ? `来自${activeSector.name}板块筛选` : "大盘板块筛选",
      });
      setAddedFeedback(`已将 ${name} (${symbol}) 加入 Track ${track} 观察池`);
    } catch (err) {
      setAddedFeedback(err instanceof Error ? err.message : "加入自选失败");
    }
  };

  const activeIndexObj = overview?.indices.find((i) => i.symbol === selectedIndex) ?? overview?.indices[0] ?? null;
  const totalBreadth = overview
    ? overview.breadth.advancing + overview.breadth.declining + overview.breadth.unchanged
    : 0;
  const sectorMeasures = Array.from(new Set(sectors.map((s) => s.measure)));

  return (
    <div className="flex flex-col gap-5">
      {/* Header */}
      <div className="v-folio p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="v-kicker">A-Share Broad Market & Sector Explorer</div>
          <h1 className="m-0 text-xl font-bold">A 股大盘详情与行业 / 概念板块</h1>
          <p className="m-0 mt-1 text-xs" style={{ color: "var(--v-ink-2)" }}>
            覆盖六大宽基指数走势、两市涨跌广度、板块资金排行与成分股龙头/领跌透视，支持一键加入双轨自选池。
          </p>
        </div>

        <button
          type="button"
          onClick={() => loadAll(true)}
          disabled={refreshing}
          className="v-btn v-btn--tonal"
        >
          <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} />
          <span>{refreshing ? "刷新行情…" : "强制刷新"}</span>
        </button>
      </div>

      {error && (
        <div className="v-callout v-callout--alert text-sm">
          <span>{error}</span>
        </div>
      )}

      {/* Index Cards + Breadth Summary + Index K-Line */}
      {loading ? (
        <div className="v-folio p-6 text-center text-sm" style={{ color: "var(--v-ink-3)" }}>
          正在拉取大盘指数与板块资金流向…
        </div>
      ) : (
        overview && (
          <>
            <section aria-label="主要宽基指数" className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
              {overview.indices.map((idx) => {
                const selected = idx.symbol === selectedIndex;
                const up = (idx.change_pct ?? 0) >= 0;
                return (
                  <button
                    key={idx.symbol}
                    type="button"
                    onClick={() => handleSelectIndex(idx.symbol)}
                    aria-pressed={selected}
                    className="v-folio v-card-lift p-3.5 text-left cursor-pointer"
                    style={{
                      outline: selected ? "2px solid var(--v-accent)" : "none",
                      backgroundColor: selected ? "var(--v-accent-soft)" : "var(--v-folio)",
                    }}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-xs font-semibold truncate">{idx.name}</span>
                      <span className="v-mono text-[10px]" style={{ color: "var(--v-ink-3)" }}>
                        {idx.symbol}
                      </span>
                    </div>
                    <div className="v-mono text-lg font-bold mt-1">{fmtMoney(idx.price)}</div>
                    <div className="flex items-center justify-between gap-1 mt-1 text-xs v-mono">
                      <span style={{ color: up ? "var(--v-err)" : "var(--v-teal-text)" }}>
                        {fmtPct(idx.change_pct)}
                      </span>
                      {idx.turnover != null && (
                        <span className="text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                          {fmtCompactMoney(idx.turnover)}
                        </span>
                      )}
                    </div>
                  </button>
                );
              })}
            </section>

            {/* Market Breadth + Selected Index Chart */}
            <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
              <section className="xl:col-span-4 v-folio p-4 flex flex-col gap-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <BarChart3 size={16} style={{ color: "var(--v-accent)" }} />
                    <h2 className="m-0 text-base font-semibold">市场广度与情绪</h2>
                  </div>
                  <span className="v-mono text-[11px]" style={{ color: "var(--v-ink-3)" }}>
                    {fmtDateTime(overview.as_of)}
                  </span>
                </div>

                {totalBreadth > 0 && (
                  <div>
                    <div className="flex justify-between text-xs v-mono mb-1">
                      <span style={{ color: "var(--v-err)" }}>上涨 {overview.breadth.advancing}</span>
                      <span style={{ color: "var(--v-ink-3)" }}>平 {overview.breadth.unchanged}</span>
                      <span style={{ color: "var(--v-teal-text)" }}>下跌 {overview.breadth.declining}</span>
                    </div>
                    <div className="h-2.5 rounded-full overflow-hidden flex" style={{ backgroundColor: "var(--v-well)" }}>
                      <div
                        style={{
                          width: `${(overview.breadth.advancing / totalBreadth) * 100}%`,
                          backgroundColor: "var(--v-err)",
                        }}
                      />
                      <div
                        style={{
                          width: `${(overview.breadth.unchanged / totalBreadth) * 100}%`,
                          backgroundColor: "var(--v-bar-muted)",
                        }}
                      />
                      <div
                        style={{
                          width: `${(overview.breadth.declining / totalBreadth) * 100}%`,
                          backgroundColor: "var(--v-teal)",
                        }}
                      />
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-2 gap-2.5 text-xs">
                  <div className="v-well-md p-3">
                    <div style={{ color: "var(--v-ink-3)" }}>沪深总成交额</div>
                    <div className="v-mono text-base font-bold mt-0.5">
                      {fmtCompactMoney(overview.breadth.turnover)}
                    </div>
                  </div>
                  <div className="v-well-md p-3">
                    <div style={{ color: "var(--v-ink-3)" }}>涨停 / 跌停家数</div>
                    <div className="v-mono text-base font-bold mt-0.5">
                      <span style={{ color: "var(--v-err)" }}>{overview.breadth.limit_up ?? "—"}</span>
                      <span className="mx-1.5" style={{ color: "var(--v-ink-3)" }}>
                        /
                      </span>
                      <span style={{ color: "var(--v-teal-text)" }}>{overview.breadth.limit_down ?? "—"}</span>
                    </div>
                  </div>
                </div>

                <div className="v-well-md p-3 text-xs flex flex-col gap-1" style={{ color: "var(--v-ink-2)" }}>
                  <div>数据源：{overview.source}</div>
                  <div>点击任意上方指数卡片，右侧立即切换对应日线走势与成交量分布。</div>
                </div>
              </section>

              <section className="xl:col-span-8 v-folio p-4 flex flex-col gap-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <h2 className="m-0 text-base font-semibold">
                      {activeIndexObj?.name ?? selectedIndex} 日 K 线走势
                    </h2>
                    <span className="v-mono text-xs" style={{ color: "var(--v-ink-3)" }}>
                      {selectedIndex}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    {[60, 120, 240].map((d) => (
                      <button
                        key={d}
                        type="button"
                        onClick={() => {
                          setChartDays(d);
                          loadIndexBars(selectedIndex, d, false);
                        }}
                        className={`v-btn text-xs ${chartDays === d ? "v-btn--tonal" : "v-btn--neutral"}`}
                        style={{ padding: "4px 10px" }}
                      >
                        {d}日
                      </button>
                    ))}
                  </div>
                </div>

                {loadingBars ? (
                  <div className="v-well-md p-10 text-center text-xs" style={{ color: "var(--v-ink-3)" }}>
                    加载指数 K 线中…
                  </div>
                ) : indexBars.length === 0 ? (
                  <div className="v-well-md p-10 text-center text-xs" style={{ color: "var(--v-ink-3)" }}>
                    暂无该指数日线数据。
                  </div>
                ) : (
                  <StockKlineChart bars={indexBars} activePlan={null} backtestTrades={[]} theme={theme} />
                )}
              </section>
            </div>
          </>
        )
      )}

      {/* Sectors Explorer + Constituent Drill-Down */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <section className="xl:col-span-7 v-folio p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Layers size={16} style={{ color: "var(--v-accent)" }} />
              <h2 id="sector-table-caption" className="m-0 text-base font-semibold">
                {sectorKind === "industry" ? "行业板块" : "概念板块"}排行 ({filteredAndSortedSectors.length})
              </h2>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {sectorMeasures.map((m) => (
                <span
                  key={m}
                  className="v-pill text-[11px]"
                  style={{ backgroundColor: "var(--v-well)", color: "var(--v-ink-2)" }}
                >
                  口径：{m === "main_fund" ? "主力净流入" : "全市场资金净流入"}
                </span>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div role="tablist" aria-label="板块类别" className="v-tablist">
              <button
                type="button"
                role="tab"
                aria-selected={sectorKind === "industry"}
                onClick={() => handleKindChange("industry")}
                className="v-tab"
              >
                行业板块
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={sectorKind === "concept"}
                onClick={() => handleKindChange("concept")}
                className="v-tab"
              >
                概念板块
              </button>
            </div>

            <div className="relative">
              <input
                type="search"
                value={sectorQuery}
                onChange={(e) => setSectorQuery(e.target.value)}
                placeholder="筛选板块或领涨股"
                aria-label="筛选板块或领涨股"
                className="v-input text-xs"
                style={{ width: "180px", paddingLeft: "28px" }}
              />
              <Search
                size={13}
                style={{
                  position: "absolute",
                  left: "9px",
                  top: "50%",
                  transform: "translateY(-50%)",
                  color: "var(--v-ink-3)",
                }}
              />
            </div>
          </div>

          <div role="status" aria-live="polite" className="v-sr-only">
            {sortStatus}
          </div>

          <div className="v-table-wrap max-h-[460px]" role="region" aria-labelledby="sector-table-caption" tabIndex={0}>
            <table className="v-table-dense">
              <thead>
                <tr>
                  <th scope="col" aria-sort={sortCol === "name" ? (sortDir === "asc" ? "ascending" : "descending") : undefined}>
                    <button
                      type="button"
                      className="v-sort-btn"
                      aria-description="Sortable"
                      onClick={() => handleSort("name", "板块名称")}
                    >
                      <span>板块</span>
                      <ArrowDownUp size={11} aria-hidden="true" />
                    </button>
                  </th>
                  <th
                    scope="col"
                    className="num"
                    aria-sort={sortCol === "change_pct" ? (sortDir === "asc" ? "ascending" : "descending") : undefined}
                  >
                    <button
                      type="button"
                      className="v-sort-btn"
                      aria-description="Sortable"
                      onClick={() => handleSort("change_pct", "涨跌幅")}
                    >
                      <span>涨跌幅</span>
                      <ArrowDownUp size={11} aria-hidden="true" />
                    </button>
                  </th>
                  <th
                    scope="col"
                    className="num"
                    aria-sort={sortCol === "net_inflow" ? (sortDir === "asc" ? "ascending" : "descending") : undefined}
                  >
                    <button
                      type="button"
                      className="v-sort-btn"
                      aria-description="Sortable"
                      onClick={() => handleSort("net_inflow", "资金净流入")}
                    >
                      <span>净流入</span>
                      <ArrowDownUp size={11} aria-hidden="true" />
                    </button>
                  </th>
                  <th
                    scope="col"
                    className="num"
                    aria-sort={sortCol === "turnover" ? (sortDir === "asc" ? "ascending" : "descending") : undefined}
                  >
                    <button
                      type="button"
                      className="v-sort-btn"
                      aria-description="Sortable"
                      onClick={() => handleSort("turnover", "成交额")}
                    >
                      <span>成交额</span>
                      <ArrowDownUp size={11} aria-hidden="true" />
                    </button>
                  </th>
                  <th scope="col">领涨标的</th>
                  <th scope="col">明细</th>
                </tr>
              </thead>
              <tbody>
                {filteredAndSortedSectors.map((sec) => {
                  const selected = Boolean(activeSector && activeSector.name === sec.name && activeSector.kind === sec.kind);
                  const up = (sec.change_pct ?? 0) >= 0;
                  const inflowUp = sec.net_inflow >= 0;
                  return (
                    <tr
                      key={`${sec.kind}-${sec.code ?? sec.name}`}
                      style={selected ? { backgroundColor: "var(--v-accent-soft)" } : undefined}
                    >
                      <td className="font-medium">
                        <div>{sec.name}</div>
                        <div className="v-mono text-[10px]" style={{ color: "var(--v-ink-3)" }}>
                          {sec.code ?? "—"}
                        </div>
                      </td>
                      <td className="num" style={{ color: up ? "var(--v-err)" : "var(--v-teal-text)" }}>
                        {fmtPct(sec.change_pct)}
                      </td>
                      <td className="num" style={{ color: inflowUp ? "var(--v-err)" : "var(--v-teal-text)" }}>
                        {sec.net_inflow > 0 ? "+" : ""}
                        {fmtCompactMoney(sec.net_inflow)}
                      </td>
                      <td className="num">{sec.turnover != null ? fmtCompactMoney(sec.turnover) : "—"}</td>
                      <td className="text-xs">
                        {sec.leader_name ? (
                          <button
                            type="button"
                            onClick={() => sec.leader_symbol && onOpenStock(sec.leader_symbol)}
                            className="bg-transparent border-0 p-0 text-left cursor-pointer"
                            style={{ color: "var(--v-accent)" }}
                          >
                            {sec.leader_name}{" "}
                            {sec.leader_change_pct != null && (
                              <span
                                className="v-mono text-[11px]"
                                style={{
                                  color: sec.leader_change_pct >= 0 ? "var(--v-err)" : "var(--v-teal-text)",
                                }}
                              >
                                {fmtPct(sec.leader_change_pct)}
                              </span>
                            )}
                          </button>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        <button
                          type="button"
                          onClick={() => {
                            setActiveSector(sec);
                            loadSectorDetail(sec, detailOrder, false);
                          }}
                          className="v-btn v-btn--neutral text-[11px]"
                          style={{ padding: "3px 8px" }}
                        >
                          查看成分
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        {/* Constituent Detail Panel */}
        <section className="xl:col-span-5 v-folio p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="v-kicker">Sector Constituents</div>
              <h2 className="m-0 text-base font-semibold">
                {activeSector ? `${activeSector.name} · 成分股透视` : "点击左侧板块查看成分股"}
              </h2>
            </div>

            {activeSector && (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    setDetailOrder("desc");
                    loadSectorDetail(activeSector, "desc", false);
                  }}
                  className={`v-btn text-xs ${detailOrder === "desc" ? "v-btn--tonal" : "v-btn--neutral"}`}
                  style={{ padding: "4px 9px" }}
                >
                  <TrendingUp size={12} />
                  <span>领涨榜</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setDetailOrder("asc");
                    loadSectorDetail(activeSector, "asc", false);
                  }}
                  className={`v-btn text-xs ${detailOrder === "asc" ? "v-btn--tonal" : "v-btn--neutral"}`}
                  style={{ padding: "4px 9px" }}
                >
                  <TrendingDown size={12} />
                  <span>领跌榜</span>
                </button>
              </div>
            )}
          </div>

          {addedFeedback && (
            <div className="v-callout v-callout--teal text-xs">
              <span>{addedFeedback}</span>
            </div>
          )}

          {detailError && (
            <div className="v-callout v-callout--alert text-xs">
              <span>{detailError}</span>
            </div>
          )}

          {loadingDetail ? (
            <div className="v-well-md p-6 text-center text-xs" style={{ color: "var(--v-ink-3)" }}>
              加载成分股明细中…
            </div>
          ) : !sectorDetail || sectorDetail.constituents.length === 0 ? (
            <div className="v-well-md p-6 text-center text-xs" style={{ color: "var(--v-ink-3)" }}>
              暂无可展示的板块成分股数据。
            </div>
          ) : (
            <div className="v-table-wrap max-h-[460px]" tabIndex={0}>
              <table className="v-table-dense">
                <thead>
                  <tr>
                    <th>标的</th>
                    <th className="num">现价</th>
                    <th className="num">涨跌幅</th>
                    <th className="num">换手 / 成交额</th>
                    <th>自选</th>
                  </tr>
                </thead>
                <tbody>
                  {sectorDetail.constituents.map((c) => {
                    const up = (c.change_pct ?? 0) >= 0;
                    return (
                      <tr key={c.symbol}>
                        <td>
                          <button
                            type="button"
                            onClick={() => onOpenStock(c.symbol)}
                            className="bg-transparent border-0 p-0 text-left cursor-pointer"
                            style={{ color: "var(--v-accent)" }}
                          >
                            <div className="font-semibold">{c.name}</div>
                            <div className="v-mono text-[11px]">{c.symbol}</div>
                          </button>
                        </td>
                        <td className="num">{fmtMoney(c.price)}</td>
                        <td className="num font-semibold" style={{ color: up ? "var(--v-err)" : "var(--v-teal-text)" }}>
                          {fmtPct(c.change_pct)}
                        </td>
                        <td className="num text-xs">
                          <div>{c.turnover_rate != null ? `${c.turnover_rate.toFixed(2)}%` : "—"}</div>
                          <div style={{ color: "var(--v-ink-3)" }}>{fmtCompactMoney(c.amount)}</div>
                        </td>
                        <td>
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => handleAddWatch(c.symbol, c.name, "A")}
                              className="v-btn v-btn--neutral text-[11px]"
                              style={{ padding: "2px 6px" }}
                              title="加入 Track A 主仓观察池"
                            >
                              <Plus size={10} />A
                            </button>
                            <button
                              type="button"
                              onClick={() => handleAddWatch(c.symbol, c.name, "B")}
                              className="v-btn v-btn--tonal text-[11px]"
                              style={{ padding: "2px 6px" }}
                              title="加入 Track B 龙头观察池"
                            >
                              <Plus size={10} />B
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
