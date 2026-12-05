import { fmtCompactMoney, fmtDateTime, fmtMoney } from "../lib/format";
import type { DailyBar, PriceAdjustment, StockQuote } from "../types/api";

interface StockQuoteStripProps {
  quote: StockQuote | null;
  latestBar: DailyBar | null;
  quoteCacheStatus: string | null;
  barsCacheStatus: string | null;
  adj?: PriceAdjustment;
}

function fmtVolShares(volume: number | null | undefined): string {
  if (volume == null || !Number.isFinite(volume)) return "—";
  const hands = volume / 100;
  if (hands >= 1e4) return `${(hands / 1e4).toFixed(2)}万手`;
  return `${hands.toFixed(0)}手`;
}

function fmtNum(val: number | null | undefined, digits = 2, suffix = ""): string {
  if (val == null || !Number.isFinite(val)) return "—";
  return `${val.toFixed(digits)}${suffix}`;
}

function priceColor(val: number | null | undefined, prevClose: number | null | undefined): string {
  if (val == null || prevClose == null || !Number.isFinite(val) || !Number.isFinite(prevClose)) {
    return "var(--v-ink)";
  }
  if (val > prevClose) return "var(--v-err)";
  if (val < prevClose) return "var(--v-teal-text)";
  return "var(--v-ink)";
}

export function StockQuoteStrip({
  quote,
  latestBar,
  quoteCacheStatus,
  barsCacheStatus,
  adj = "raw",
}: StockQuoteStripProps) {
  const prevClose = quote?.previous_close ?? null;
  const open = quote?.open ?? latestBar?.open ?? null;
  const high = quote?.high ?? latestBar?.high ?? null;
  const low = quote?.low ?? latestBar?.low ?? null;
  const amount = quote?.amount ?? latestBar?.amount ?? null;
  const volume = quote?.volume ?? latestBar?.volume ?? null;

  const volRatio = quote?.volume_ratio ?? null;
  const volRatioColor =
    volRatio == null
      ? "var(--v-ink)"
      : volRatio >= 1.5
        ? "var(--v-err)"
        : volRatio <= 0.7
          ? "var(--v-teal-text)"
          : "var(--v-ink)";

  const cells: Array<{ label: string; value: string; color?: string; title?: string }> = [
    { label: "今开", value: open != null ? fmtMoney(open) : "—", color: priceColor(open, prevClose) },
    { label: "最高", value: high != null ? fmtMoney(high) : "—", color: priceColor(high, prevClose) },
    { label: "最低", value: low != null ? fmtMoney(low) : "—", color: priceColor(low, prevClose) },
    { label: "昨收", value: prevClose != null ? fmtMoney(prevClose) : "—" },
    {
      label: "盘中量比",
      value: fmtNum(volRatio, 2),
      color: volRatioColor,
      title: "上游实时行情回报的盘中量比（与下方日线图已收盘5日量比区分）",
    },
    { label: "换手率", value: fmtNum(quote?.turnover_rate, 2, "%") },
    { label: "振幅", value: fmtNum(quote?.amplitude, 2, "%") },
    { label: "成交量", value: fmtVolShares(volume) },
    { label: "成交额", value: fmtCompactMoney(amount) },
    { label: "PE(动)", value: fmtNum(quote?.pe, 2) },
    { label: "PB", value: fmtNum(quote?.pb, 2) },
    { label: "流通市值", value: fmtCompactMoney(quote?.float_market_cap) },
    { label: "总市值", value: fmtCompactMoney(quote?.total_market_cap) },
    {
      label: "涨停 / 跌停",
      value:
        quote?.limit_up != null || quote?.limit_down != null
          ? `${quote?.limit_up != null ? fmtMoney(quote.limit_up) : "—"} / ${quote?.limit_down != null ? fmtMoney(quote.limit_down) : "—"}`
          : "—",
    },
  ];

  return (
    <div className="v-well-md p-3 flex flex-col gap-2.5">
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-x-3 gap-y-2">
        {cells.map((cell) => (
          <div key={cell.label} className="flex flex-col min-w-0" title={cell.title}>
            <span className="text-[11px] leading-tight" style={{ color: "var(--v-ink-3)" }}>
              {cell.label}
            </span>
            <span
              className="v-mono text-xs font-semibold truncate mt-0.5"
              style={{ color: cell.color ?? "var(--v-ink)" }}
            >
              {cell.value}
            </span>
          </div>
        ))}
      </div>

      <div
        className="flex flex-wrap items-center justify-between gap-2 pt-1.5 text-[11px] v-mono"
        style={{
          color: "var(--v-ink-3)",
          borderTop: "1px solid var(--v-rule)",
        }}
      >
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>口径：{adj === "qfq" ? "前复权日线 (qfq)" : "未复权日线 (raw)"}</span>
          {quote?.as_of && <span>行情时间：{fmtDateTime(quote.as_of)}</span>}
          {quote?.source && <span>来源：{quote.source}</span>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {quoteCacheStatus && <span>Quote: {quoteCacheStatus}</span>}
          {barsCacheStatus && <span>Bars: {barsCacheStatus}</span>}
        </div>
      </div>
    </div>
  );
}
