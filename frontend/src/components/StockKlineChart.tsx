import { useEffect, useMemo, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import { fmtMoney, fmtPct } from "../lib/format";
import {
  computeIndicatorSeries,
  summarizeTechnicalState,
  type IndicatorPoint,
} from "../lib/indicators";
import type {
  BacktestTrade,
  DailyBar,
  Guidance,
  PlanRead,
  PriceAdjustment,
} from "../types/api";

interface StockKlineChartProps {
  symbol?: string;
  bars: DailyBar[];
  activePlan: PlanRead | null;
  guidance?: Guidance | null;
  backtestTrades: BacktestTrade[];
  theme: "light" | "dark";
  adj?: PriceAdjustment;
  onChangeAdj?: (next: PriceAdjustment) => void;
  adjLoading?: boolean;
}

type MainOverlayMode = "MA" | "BOLL" | "NONE";
type SubPaneMode = "MACD" | "VOL" | "KDJ" | "RSI";

function fmtVolCompact(vol: number): string {
  const hands = vol / 100;
  if (hands >= 1e4) return `${(hands / 1e4).toFixed(2)}万手`;
  return `${hands.toFixed(0)}手`;
}

export function StockKlineChart({
  symbol,
  bars,
  activePlan,
  guidance = null,
  backtestTrades,
  theme,
  adj = "raw",
  onChangeAdj,
  adjLoading = false,
}: StockKlineChartProps) {
  const effectiveSymbol = symbol ?? bars[0]?.symbol ?? "";
  const mainContainerRef = useRef<HTMLDivElement>(null);
  const subContainerRef = useRef<HTMLDivElement>(null);

  const mainChartRef = useRef<IChartApi | null>(null);
  const subChartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);

  // Main overlay series (reused for MA or BOLL)
  const line1Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const line2Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const line3Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const line4Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);

  // Sub-pane series
  const subHistRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const subLine1Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const subLine2Ref = useRef<ISeriesApi<"Line"> | null>(null);
  const subLine3Ref = useRef<ISeriesApi<"Line"> | null>(null);

  const fittedSymbolRef = useRef<string>("");
  const syncingRangeRef = useRef(false);

  const [mainOverlay, setMainOverlay] = useState<MainOverlayMode>("MA");
  const [subPane, setSubPane] = useState<SubPaneMode>("MACD");
  const [hoveredDate, setHoveredDate] = useState<string | null>(null);

  const series = useMemo(() => computeIndicatorSeries(bars), [bars]);
  const summary = useMemo(() => summarizeTechnicalState(series), [series]);
  const pointByDate = useMemo(() => {
    const map = new Map<string, IndicatorPoint>();
    for (const pt of series) map.set(pt.bar.trade_date, pt);
    return map;
  }, [series]);

  const activePoint = useMemo(() => {
    if (series.length === 0) return null;
    if (hoveredDate && pointByDate.has(hoveredDate)) {
      return pointByDate.get(hoveredDate) ?? series[series.length - 1];
    }
    return series[series.length - 1];
  }, [series, hoveredDate, pointByDate]);

  const outOfWindowTradesCount = useMemo(() => {
    if (backtestTrades.length === 0 || series.length === 0) return 0;
    let count = 0;
    for (const t of backtestTrades) {
      if (!pointByDate.has(t.trade_date)) count++;
    }
    return count;
  }, [backtestTrades, series.length, pointByDate]);

  const hasBars = series.length > 0;

  // Create chart instances once per theme / empty->non-empty transition
  useEffect(() => {
    const mainEl = mainContainerRef.current;
    const subEl = subContainerRef.current;
    if (!hasBars || !mainEl || !subEl) return;

    const isDark = theme === "dark";
    const paperColor = isDark ? "#25222E" : "#FCFBFA";
    const textColor = isDark ? "#ABA6B6" : "#565261";
    const gridColor = isDark ? "rgba(131,125,144,0.14)" : "rgba(140,134,122,0.16)";
    const upColor = isDark ? "#E4858A" : "#9C3D42";
    const downColor = isDark ? "#68D4CA" : "#25837A";

    const commonLayout = {
      background: { type: ColorType.Solid, color: paperColor },
      textColor,
      fontFamily: "'CommitMonoWeb', 'CommitMono', monospace",
    };

    const mainChart = createChart(mainEl, {
      width: mainEl.clientWidth,
      height: 310,
      layout: commonLayout,
      grid: { vertLines: { color: gridColor }, horzLines: { color: gridColor } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: gridColor, minimumWidth: 68 },
      timeScale: { borderColor: gridColor, timeVisible: false, visible: false },
    });

    const subChart = createChart(subEl, {
      width: subEl.clientWidth,
      height: 140,
      layout: commonLayout,
      grid: { vertLines: { color: gridColor }, horzLines: { color: gridColor } },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: gridColor, minimumWidth: 68 },
      timeScale: { borderColor: gridColor, timeVisible: false },
    });

    mainChartRef.current = mainChart;
    subChartRef.current = subChart;

    candleSeriesRef.current = mainChart.addCandlestickSeries({
      upColor,
      downColor,
      wickUpColor: upColor,
      wickDownColor: downColor,
      borderVisible: false,
    });

    line1Ref.current = mainChart.addLineSeries({
      color: isDark ? "#F2C97D" : "#C48A1A",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    line2Ref.current = mainChart.addLineSeries({
      color: isDark ? "#9797F2" : "#292994",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    line3Ref.current = mainChart.addLineSeries({
      color: isDark ? "#E88CD2" : "#A23E8B",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    line4Ref.current = mainChart.addLineSeries({
      color: isDark ? "#68D4CA" : "#25837A",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });

    subHistRef.current = subChart.addHistogramSeries({
      priceLineVisible: false,
      lastValueVisible: false,
    });
    subLine1Ref.current = subChart.addLineSeries({
      color: isDark ? "#F2C97D" : "#B7561A",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    subLine2Ref.current = subChart.addLineSeries({
      color: isDark ? "#9797F2" : "#292994",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });
    subLine3Ref.current = subChart.addLineSeries({
      color: isDark ? "#E88CD2" : "#A23E8B",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
    });

    const syncMainToSub = () => {
      if (syncingRangeRef.current) return;
      const range = mainChart.timeScale().getVisibleLogicalRange();
      if (!range) return;
      syncingRangeRef.current = true;
      subChart.timeScale().setVisibleLogicalRange(range);
      syncingRangeRef.current = false;
    };
    const syncSubToMain = () => {
      if (syncingRangeRef.current) return;
      const range = subChart.timeScale().getVisibleLogicalRange();
      if (!range) return;
      syncingRangeRef.current = true;
      mainChart.timeScale().setVisibleLogicalRange(range);
      syncingRangeRef.current = false;
    };
    mainChart.timeScale().subscribeVisibleLogicalRangeChange(syncMainToSub);
    subChart.timeScale().subscribeVisibleLogicalRangeChange(syncSubToMain);

    mainChart.subscribeCrosshairMove((param) => {
      if (typeof param.time === "string") setHoveredDate(param.time);
      else setHoveredDate(null);
    });
    subChart.subscribeCrosshairMove((param) => {
      if (typeof param.time === "string") setHoveredDate(param.time);
      else setHoveredDate(null);
    });

    const ro = new ResizeObserver(() => {
      if (mainContainerRef.current && mainChartRef.current) {
        mainChartRef.current.applyOptions({ width: mainContainerRef.current.clientWidth });
      }
      if (subContainerRef.current && subChartRef.current) {
        subChartRef.current.applyOptions({ width: subContainerRef.current.clientWidth });
      }
    });
    ro.observe(mainEl);

    fittedSymbolRef.current = "";

    return () => {
      ro.disconnect();
      priceLinesRef.current = [];
      mainChart.remove();
      subChart.remove();
      mainChartRef.current = null;
      subChartRef.current = null;
      candleSeriesRef.current = null;
    };
  }, [hasBars, theme]);

  // Update OHLCV, Main Overlay (MA/BOLL), and Sub-Pane (MACD/VOL/KDJ/RSI) without losing zoom
  useEffect(() => {
    const candleSeries = candleSeriesRef.current;
    const mainChart = mainChartRef.current;
    const subChart = subChartRef.current;
    if (!candleSeries || !mainChart || !subChart || series.length === 0) return;

    const isDark = theme === "dark";
    const upBar = isDark ? "rgba(228,133,138,0.72)" : "rgba(156,61,66,0.68)";
    const downBar = isDark ? "rgba(104,212,202,0.72)" : "rgba(37,131,122,0.68)";

    candleSeries.setData(
      series.map((pt) => ({
        time: pt.bar.trade_date as Time,
        open: pt.bar.open,
        high: pt.bar.high,
        low: pt.bar.low,
        close: pt.bar.close,
      }))
    );

    const toLineData = (getter: (pt: IndicatorPoint) => number | null) =>
      series
        .filter((pt) => getter(pt) != null)
        .map((pt) => ({ time: pt.bar.trade_date as Time, value: getter(pt) as number }));

    if (mainOverlay === "MA") {
      line1Ref.current?.setData(toLineData((pt) => pt.ma5));
      line2Ref.current?.setData(toLineData((pt) => pt.ma10));
      line3Ref.current?.setData(toLineData((pt) => pt.ma20));
      line4Ref.current?.setData(toLineData((pt) => pt.ma60));
    } else if (mainOverlay === "BOLL") {
      line1Ref.current?.setData(toLineData((pt) => pt.bollUpper));
      line2Ref.current?.setData(toLineData((pt) => pt.bollMid));
      line3Ref.current?.setData(toLineData((pt) => pt.bollLower));
      line4Ref.current?.setData([]);
    } else {
      line1Ref.current?.setData([]);
      line2Ref.current?.setData([]);
      line3Ref.current?.setData([]);
      line4Ref.current?.setData([]);
    }

    if (subPane === "VOL") {
      subHistRef.current?.applyOptions({ priceFormat: { type: "volume" } });
      subHistRef.current?.setData(
        series.map((pt) => ({
          time: pt.bar.trade_date as Time,
          value: pt.bar.volume,
          color: pt.bar.close >= pt.bar.open ? upBar : downBar,
        }))
      );
      subLine1Ref.current?.setData(toLineData((pt) => pt.volMa5));
      subLine2Ref.current?.setData(toLineData((pt) => pt.volMa10));
      subLine3Ref.current?.setData([]);
    } else if (subPane === "MACD") {
      subHistRef.current?.applyOptions({ priceFormat: { type: "price", precision: 3, minMove: 0.001 } });
      subHistRef.current?.setData(
        series
          .filter((pt) => pt.macdHist != null)
          .map((pt) => ({
            time: pt.bar.trade_date as Time,
            value: pt.macdHist as number,
            color: (pt.macdHist as number) >= 0 ? upBar : downBar,
          }))
      );
      subLine1Ref.current?.setData(toLineData((pt) => pt.dif));
      subLine2Ref.current?.setData(toLineData((pt) => pt.dea));
      subLine3Ref.current?.setData([]);
    } else if (subPane === "KDJ") {
      subHistRef.current?.setData([]);
      subLine1Ref.current?.setData(toLineData((pt) => pt.kdjK));
      subLine2Ref.current?.setData(toLineData((pt) => pt.kdjD));
      subLine3Ref.current?.setData(toLineData((pt) => pt.kdjJ));
    } else {
      // RSI(6,12,24)
      subHistRef.current?.setData([]);
      subLine1Ref.current?.setData(toLineData((pt) => pt.rsi6));
      subLine2Ref.current?.setData(toLineData((pt) => pt.rsi12));
      subLine3Ref.current?.setData(toLineData((pt) => pt.rsi24));
    }

    if (fittedSymbolRef.current !== effectiveSymbol) {
      fittedSymbolRef.current = effectiveSymbol;
      const total = series.length;
      if (total > 120) {
        mainChart.timeScale().setVisibleLogicalRange({ from: total - 120, to: total + 4 });
      } else {
        mainChart.timeScale().fitContent();
      }
      const range = mainChart.timeScale().getVisibleLogicalRange();
      if (range) subChart.timeScale().setVisibleLogicalRange(range);
    }
  }, [series, mainOverlay, subPane, theme, effectiveSymbol]);

  // Update plan price lines in place
  useEffect(() => {
    const candleSeries = candleSeriesRef.current;
    if (!candleSeries) return;

    for (const pl of priceLinesRef.current) {
      candleSeries.removePriceLine(pl);
    }
    priceLinesRef.current = [];

    if (!activePlan) return;
    const isDark = theme === "dark";
    const downColor = isDark ? "#68D4CA" : "#25837A";
    const blueHour = isDark ? "#9797F2" : "#292994";
    const signalOrange = isDark ? "#EF9862" : "#B7561A";

    const addLine = (opts: Parameters<ISeriesApi<"Candlestick">["createPriceLine"]>[0]) => {
      priceLinesRef.current.push(candleSeries.createPriceLine(opts));
    };

    if (activePlan.entry_low != null) {
      addLine({
        price: activePlan.entry_low,
        color: blueHour,
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: true,
        title: "买区下沿",
      });
    }
    if (activePlan.entry_high != null) {
      addLine({
        price: activePlan.entry_high,
        color: blueHour,
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: true,
        title: "买区上沿",
      });
    }
    if (activePlan.stop_loss_price != null) {
      addLine({
        price: activePlan.stop_loss_price,
        color: signalOrange,
        lineWidth: 2,
        lineStyle: 0,
        axisLabelVisible: true,
        title: "硬止损",
      });
    }
    if (activePlan.relief_exit_price != null) {
      addLine({
        price: activePlan.relief_exit_price,
        color: downColor,
        lineWidth: 1,
        lineStyle: 1,
        axisLabelVisible: true,
        title: "减压减仓位",
      });
    }
    const effectivePeak = guidance?.peak_price_seen ?? activePlan.peak_price_seen;
    if (effectivePeak != null && activePlan.trailing_drawdown_pct != null) {
      const trailingLevel = effectivePeak * (1 - activePlan.trailing_drawdown_pct / 100);
      addLine({
        price: Number(trailingLevel.toFixed(2)),
        color: signalOrange,
        lineWidth: 1,
        lineStyle: 3,
        axisLabelVisible: true,
        title: "移动止盈参考",
      });
    }
  }, [activePlan, guidance?.peak_price_seen, theme, hasBars]);

  // Update backtest markers in place
  useEffect(() => {
    const candleSeries = candleSeriesRef.current;
    if (!candleSeries) return;

    if (backtestTrades.length === 0 || series.length === 0) {
      candleSeries.setMarkers([]);
      return;
    }

    const isDark = theme === "dark";
    const upColor = isDark ? "#E4858A" : "#9C3D42";
    const downColor = isDark ? "#68D4CA" : "#25837A";

    const markers: SeriesMarker<Time>[] = backtestTrades
      .filter((t) => pointByDate.has(t.trade_date))
      .sort((a, b) => a.trade_date.localeCompare(b.trade_date))
      .map((t) => ({
        time: t.trade_date as Time,
        position: t.side === "BUY" ? "belowBar" : "aboveBar",
        color: t.side === "BUY" ? upColor : downColor,
        shape: t.side === "BUY" ? "arrowUp" : "arrowDown",
        text:
          t.side === "BUY"
            ? `B @${t.price.toFixed(2)}`
            : `S(${t.reason === "relief_exit" ? "减压" : t.reason === "stop_loss" ? "止损" : "主仓"})`,
      }));
    candleSeries.setMarkers(markers);
  }, [backtestTrades, series.length, pointByDate, theme, hasBars]);

  return (
    <div className="flex flex-col gap-2 min-w-0">
      {/* Objective Technical Summary Pills */}
      {hasBars && (
        <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
          {summary.maAlignment && (
            <span
              className="v-pill"
              style={{
                backgroundColor:
                  summary.maAlignment === "多头排列"
                    ? "var(--v-err-soft)"
                    : summary.maAlignment === "空头排列"
                      ? "var(--v-teal-soft)"
                      : "var(--v-well)",
                color:
                  summary.maAlignment === "多头排列"
                    ? "var(--v-err)"
                    : summary.maAlignment === "空头排列"
                      ? "var(--v-teal-text)"
                      : "var(--v-ink-2)",
              }}
            >
              {summary.maAlignment}
            </span>
          )}
          {summary.macdState && (
            <span
              className="v-pill"
              style={{
                backgroundColor:
                  summary.macdState.includes("金叉") || summary.macdState.includes("红柱")
                    ? "var(--v-err-soft)"
                    : "var(--v-teal-soft)",
                color:
                  summary.macdState.includes("金叉") || summary.macdState.includes("红柱")
                    ? "var(--v-err)"
                    : "var(--v-teal-text)",
              }}
            >
              {summary.macdState}
            </span>
          )}
          {summary.ma20DeviationPct != null && (
            <span
              className="v-pill v-mono"
              style={{ backgroundColor: "var(--v-well)", color: "var(--v-ink-2)" }}
            >
              距 MA20 {fmtPct(summary.ma20DeviationPct)}
            </span>
          )}
          {summary.kdjState && (
            <span
              className="v-pill"
              style={{ backgroundColor: "var(--v-accent-soft)", color: "var(--v-accent)" }}
            >
              {summary.kdjState}
            </span>
          )}
        </div>
      )}

      {/* Controls: Main Overlay + Sub-Pane + Adjustment Basis + Reset */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-[11px]" style={{ color: "var(--v-ink-3)" }}>
            主图：
          </span>
          {(
            [
              { id: "MA", label: "均线 MA" },
              { id: "BOLL", label: "BOLL(20,2)" },
              { id: "NONE", label: "裸K" },
            ] as const
          ).map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => setMainOverlay(m.id)}
              className={`v-btn text-xs ${mainOverlay === m.id ? "v-btn--primary" : "v-btn--neutral"}`}
              style={{ padding: "3px 8px" }}
            >
              {m.label}
            </button>
          ))}

          <span className="text-[11px] ml-1" style={{ color: "var(--v-ink-3)" }}>
            副图：
          </span>
          {(["MACD", "VOL", "KDJ", "RSI"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => setSubPane(mode)}
              className={`v-btn text-xs ${subPane === mode ? "v-btn--primary" : "v-btn--neutral"}`}
              style={{ padding: "3px 8px" }}
            >
              {mode}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {onChangeAdj && (
            <div className="flex items-center gap-1">
              {(
                [
                  { id: "raw", label: "未复权" },
                  { id: "qfq", label: "前复权" },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  disabled={adjLoading}
                  onClick={() => onChangeAdj(opt.id)}
                  className={`v-btn text-xs ${adj === opt.id ? "v-btn--tonal" : "v-btn--neutral"}`}
                  style={{
                    padding: "3px 8px",
                    backgroundColor: adj === opt.id ? "var(--v-accent-soft)" : undefined,
                  }}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}
          <button
            type="button"
            onClick={() => {
              mainChartRef.current?.timeScale().fitContent();
              const r = mainChartRef.current?.timeScale().getVisibleLogicalRange();
              if (r) subChartRef.current?.timeScale().setVisibleLogicalRange(r);
            }}
            className="v-btn v-btn--neutral text-xs"
            style={{ padding: "3px 8px" }}
          >
            重置视野
          </button>
        </div>
      </div>

      {adj === "qfq" && (
        <div className="v-callout v-callout--insight text-xs">
          <span>
            当前为<strong>前复权 (qfq)</strong> 视图（适合观察连续趋势与均线/MACD）；计划买区、硬止损价与历史回测均按未复权实盘价执行。
          </span>
        </div>
      )}

      {/* Dynamic OHLCV + Overlay + Sub-Pane Readout Strip */}
      {activePoint && (
        <div className="v-well-md px-3 py-2 flex flex-col gap-1 text-[11.5px] v-mono">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
            <span className="font-semibold" style={{ color: "var(--v-ink)" }}>
              {activePoint.bar.trade_date}
            </span>
            <span>开 {fmtMoney(activePoint.bar.open)}</span>
            <span>高 {fmtMoney(activePoint.bar.high)}</span>
            <span>低 {fmtMoney(activePoint.bar.low)}</span>
            <span>收 {fmtMoney(activePoint.bar.close)}</span>
            {activePoint.changePct != null && (
              <span
                className="font-semibold"
                style={{
                  color: activePoint.changePct >= 0 ? "var(--v-err)" : "var(--v-teal-text)",
                }}
              >
                {fmtPct(activePoint.changePct)}
              </span>
            )}
            <span>量 {fmtVolCompact(activePoint.bar.volume)}</span>
            <span title="基于前5个完整交易日均量计算">
              5日量比(已收盘) {activePoint.volRatio5 != null ? activePoint.volRatio5.toFixed(2) : "—"}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px]">
            {mainOverlay === "MA" && (
              <>
                <span style={{ color: theme === "dark" ? "#F2C97D" : "#A3700A" }}>
                  MA5 {activePoint.ma5 != null ? activePoint.ma5.toFixed(2) : "—"}
                </span>
                <span style={{ color: "var(--v-accent)" }}>
                  MA10 {activePoint.ma10 != null ? activePoint.ma10.toFixed(2) : "—"}
                </span>
                <span style={{ color: theme === "dark" ? "#E88CD2" : "#8E2E78" }}>
                  MA20 {activePoint.ma20 != null ? activePoint.ma20.toFixed(2) : "—"}
                </span>
                <span style={{ color: "var(--v-teal-text)" }}>
                  MA60 {activePoint.ma60 != null ? activePoint.ma60.toFixed(2) : "—"}
                </span>
              </>
            )}
            {mainOverlay === "BOLL" && (
              <>
                <span style={{ color: theme === "dark" ? "#F2C97D" : "#A3700A" }}>
                  UP {activePoint.bollUpper != null ? activePoint.bollUpper.toFixed(2) : "—"}
                </span>
                <span style={{ color: "var(--v-accent)" }}>
                  MID {activePoint.bollMid != null ? activePoint.bollMid.toFixed(2) : "—"}
                </span>
                <span style={{ color: theme === "dark" ? "#E88CD2" : "#8E2E78" }}>
                  DN {activePoint.bollLower != null ? activePoint.bollLower.toFixed(2) : "—"}
                </span>
              </>
            )}
            {subPane === "MACD" && (
              <>
                <span style={{ color: "var(--v-orange-text)" }}>
                  DIF {activePoint.dif != null ? activePoint.dif.toFixed(3) : "—"}
                </span>
                <span style={{ color: "var(--v-accent)" }}>
                  DEA {activePoint.dea != null ? activePoint.dea.toFixed(3) : "—"}
                </span>
                <span
                  style={{
                    color:
                      activePoint.macdHist == null
                        ? "var(--v-ink-3)"
                        : activePoint.macdHist >= 0
                          ? "var(--v-err)"
                          : "var(--v-teal-text)",
                  }}
                >
                  MACD {activePoint.macdHist != null ? activePoint.macdHist.toFixed(3) : "—"}
                </span>
              </>
            )}
            {subPane === "VOL" && (
              <>
                <span style={{ color: theme === "dark" ? "#F2C97D" : "#A3700A" }}>
                  VOL5 {activePoint.volMa5 != null ? fmtVolCompact(activePoint.volMa5) : "—"}
                </span>
                <span style={{ color: "var(--v-accent)" }}>
                  VOL10 {activePoint.volMa10 != null ? fmtVolCompact(activePoint.volMa10) : "—"}
                </span>
              </>
            )}
            {subPane === "KDJ" && (
              <>
                <span style={{ color: "var(--v-orange-text)" }}>
                  K {activePoint.kdjK != null ? activePoint.kdjK.toFixed(2) : "—"}
                </span>
                <span style={{ color: "var(--v-accent)" }}>
                  D {activePoint.kdjD != null ? activePoint.kdjD.toFixed(2) : "—"}
                </span>
                <span style={{ color: theme === "dark" ? "#E88CD2" : "#8E2E78" }}>
                  J {activePoint.kdjJ != null ? activePoint.kdjJ.toFixed(2) : "—"}
                </span>
              </>
            )}
            {subPane === "RSI" && (
              <>
                <span style={{ color: "var(--v-orange-text)" }}>
                  RSI6 {activePoint.rsi6 != null ? activePoint.rsi6.toFixed(2) : "—"}
                </span>
                <span style={{ color: "var(--v-accent)" }}>
                  RSI12 {activePoint.rsi12 != null ? activePoint.rsi12.toFixed(2) : "—"}
                </span>
                <span style={{ color: theme === "dark" ? "#E88CD2" : "#8E2E78" }}>
                  RSI24 {activePoint.rsi24 != null ? activePoint.rsi24.toFixed(2) : "—"}
                </span>
              </>
            )}
          </div>
        </div>
      )}

      {outOfWindowTradesCount > 0 && (
        <div className="v-callout v-callout--warning text-xs">
          <span>
            当前选中回测包含 {outOfWindowTradesCount} 笔成交早于当前已加载的 {series.length} 根日线范围，未能全部标注在图上。
          </span>
        </div>
      )}

      {/* Main Chart + Sub-Pane */}
      <div className="v-folio-md p-2 overflow-hidden">
        {!hasBars ? (
          <div
            className="h-[360px] flex items-center justify-center text-sm"
            style={{ color: "var(--v-ink-3)" }}
          >
            暂无日线 K 线数据，请点击右上角“刷新行情”。
          </div>
        ) : (
          <div className="flex flex-col gap-1">
            <div ref={mainContainerRef} className="w-full h-[310px]" />
            <div className="pt-1" style={{ borderTop: "1px dashed var(--v-rule)" }}>
              <div ref={subContainerRef} className="w-full h-[140px]" />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
