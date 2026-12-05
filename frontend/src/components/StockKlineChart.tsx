import { useEffect, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  type IChartApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { BacktestTrade, DailyBar, PlanRead } from "../types/api";

interface StockKlineChartProps {
  bars: DailyBar[];
  activePlan: PlanRead | null;
  backtestTrades: BacktestTrade[];
  theme: "light" | "dark";
}

export function StockKlineChart({
  bars,
  activePlan,
  backtestTrades,
  theme,
}: StockKlineChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const isDark = theme === "dark";
    const paperColor = isDark ? "#25222E" : "#FCFBFA";
    const textColor = isDark ? "#ABA6B6" : "#565261";
    const gridColor = isDark ? "rgba(131,125,144,0.14)" : "rgba(140,134,122,0.16)";
    const upColor = isDark ? "#E4858A" : "#9C3D42";
    const downColor = isDark ? "#68D4CA" : "#25837A";
    const blueHour = isDark ? "#9797F2" : "#292994";
    const signalOrange = isDark ? "#EF9862" : "#B7561A";

    const chart = createChart(el, {
      width: el.clientWidth,
      height: 360,
      layout: {
        background: { type: ColorType.Solid, color: paperColor },
        textColor,
        fontFamily: "'CommitMonoWeb', 'CommitMono', monospace",
      },
      grid: {
        vertLines: { color: gridColor },
        horzLines: { color: gridColor },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: gridColor },
      timeScale: { borderColor: gridColor, timeVisible: false },
    });
    chartRef.current = chart;

    const candleSeries = chart.addCandlestickSeries({
      upColor,
      downColor,
      wickUpColor: upColor,
      wickDownColor: downColor,
      borderVisible: false,
    });

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });

    const sortedBars = [...bars].sort((a, b) => a.trade_date.localeCompare(b.trade_date));
    candleSeries.setData(
      sortedBars.map((b) => ({
        time: b.trade_date as Time,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      }))
    );

    volumeSeries.setData(
      sortedBars.map((b) => ({
        time: b.trade_date as Time,
        value: b.volume,
        color:
          b.close >= b.open
            ? isDark
              ? "rgba(228,133,138,0.34)"
              : "rgba(156,61,66,0.28)"
            : isDark
              ? "rgba(104,212,202,0.34)"
              : "rgba(37,131,122,0.28)",
      }))
    );

    // Strategy Overlays
    if (activePlan) {
      if (activePlan.entry_low != null) {
        candleSeries.createPriceLine({
          price: activePlan.entry_low,
          color: blueHour,
          lineWidth: 1,
          lineStyle: 2,
          axisLabelVisible: true,
          title: "买区下沿",
        });
      }
      if (activePlan.entry_high != null) {
        candleSeries.createPriceLine({
          price: activePlan.entry_high,
          color: blueHour,
          lineWidth: 1,
          lineStyle: 2,
          axisLabelVisible: true,
          title: "买区上沿",
        });
      }
      if (activePlan.stop_loss_price != null) {
        candleSeries.createPriceLine({
          price: activePlan.stop_loss_price,
          color: signalOrange,
          lineWidth: 2,
          lineStyle: 0,
          axisLabelVisible: true,
          title: "硬止损",
        });
      }
      if (activePlan.relief_exit_price != null) {
        candleSeries.createPriceLine({
          price: activePlan.relief_exit_price,
          color: downColor,
          lineWidth: 1,
          lineStyle: 1,
          axisLabelVisible: true,
          title: "减压减仓位",
        });
      }
      if (
        activePlan.peak_price_seen != null &&
        activePlan.trailing_drawdown_pct != null
      ) {
        const trailingLevel =
          activePlan.peak_price_seen * (1 - activePlan.trailing_drawdown_pct / 100);
        candleSeries.createPriceLine({
          price: Number(trailingLevel.toFixed(2)),
          color: signalOrange,
          lineWidth: 1,
          lineStyle: 3,
          axisLabelVisible: true,
          title: "移动止盈参考",
        });
      }
    }

    // Single-Stock Backtest B/S Markers
    if (backtestTrades.length > 0 && sortedBars.length > 0) {
      const barDates = new Set(sortedBars.map((b) => b.trade_date));
      const markers: SeriesMarker<Time>[] = backtestTrades
        .filter((t) => barDates.has(t.trade_date))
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
    }

    chart.timeScale().fitContent();

    const ro = new ResizeObserver(() => {
      if (containerRef.current && chartRef.current) {
        chartRef.current.applyOptions({ width: containerRef.current.clientWidth });
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
    };
  }, [bars, activePlan, backtestTrades, theme]);

  return (
    <div className="v-folio-md p-2 overflow-hidden">
      {bars.length === 0 ? (
        <div
          className="h-[360px] flex items-center justify-center text-sm"
          style={{ color: "var(--v-ink-3)" }}
        >
          暂无日线 K 线数据，请点击右上角“刷新行情”。
        </div>
      ) : (
        <div ref={containerRef} className="w-full h-[360px]" />
      )}
    </div>
  );
}
