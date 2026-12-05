import type { Holding, LedgerSummary, StockQuote, Track } from "../types/api";

export interface HoldingValuation {
  price: number | null;
  changePct: number | null;
  marketValue: number;
  isLivePrice: boolean;
  unrealizedPnl: number | null;
  unrealizedPnlPct: number | null;
  todayPnl: number | null;
}

export interface TrackValuation {
  marketValue: number;
  costValue: number;
  unrealizedPnl: number | null;
  unrealizedPnlPct: number | null;
  todayPnl: number | null;
  realizedPnl: number;
  pricedCount: number;
  holdingCount: number;
}

export interface PortfolioTotals {
  totalCapital: number;
  totalMarketValue: number;
  totalCostValue: number;
  estimatedAvailableCash: number;
  positionRatio: number;
  totalUnrealizedPnl: number | null;
  totalUnrealizedPnlPct: number | null;
  totalTodayPnl: number | null;
  totalRealizedPnl: number;
  pricedHoldingsCount: number;
  totalHoldingsCount: number;
  tracks: Record<Track, TrackValuation>;
}

export function computeHoldingValuation(
  holding: Holding,
  quote?: StockQuote
): HoldingValuation {
  if (!quote) {
    return {
      price: null,
      changePct: null,
      marketValue: holding.cost_value,
      isLivePrice: false,
      unrealizedPnl: null,
      unrealizedPnlPct: null,
      todayPnl: null,
    };
  }
  const marketValue = quote.price * holding.shares;
  const unrealizedPnl = marketValue - holding.cost_value;
  const unrealizedPnlPct =
    holding.cost_value > 0 ? (unrealizedPnl / holding.cost_value) * 100 : null;
  const todayPnl =
    quote.previous_close != null
      ? (quote.price - quote.previous_close) * holding.shares
      : null;

  return {
    price: quote.price,
    changePct: quote.change_pct,
    marketValue,
    isLivePrice: true,
    unrealizedPnl,
    unrealizedPnlPct,
    todayPnl,
  };
}

function summarizeTrack(
  holdings: Holding[],
  costValue: number,
  realizedPnl: number,
  quotes: Record<string, StockQuote>
): TrackValuation {
  let marketValue = 0;
  let pricedCost = 0;
  let pricedMarket = 0;
  let todayPnlSum = 0;
  let hasToday = false;
  let pricedCount = 0;

  for (const h of holdings) {
    const val = computeHoldingValuation(h, quotes[h.symbol]);
    marketValue += val.marketValue;
    if (val.isLivePrice) {
      pricedCount += 1;
      pricedCost += h.cost_value;
      pricedMarket += val.marketValue;
    }
    if (val.todayPnl != null) {
      todayPnlSum += val.todayPnl;
      hasToday = true;
    }
  }

  const unrealizedPnl = pricedCount > 0 ? pricedMarket - pricedCost : null;
  const unrealizedPnlPct =
    unrealizedPnl != null && pricedCost > 0
      ? (unrealizedPnl / pricedCost) * 100
      : null;

  return {
    marketValue,
    costValue,
    unrealizedPnl,
    unrealizedPnlPct,
    todayPnl: hasToday ? todayPnlSum : null,
    realizedPnl,
    pricedCount,
    holdingCount: holdings.length,
  };
}

export function computePortfolioTotals(
  summary: LedgerSummary,
  quotes: Record<string, StockQuote>
): PortfolioTotals {
  const trackA = summarizeTrack(
    summary.tracks.A.holdings,
    summary.tracks.A.cost_value,
    summary.tracks.A.realized_pnl,
    quotes
  );
  const trackB = summarizeTrack(
    summary.tracks.B.holdings,
    summary.tracks.B.cost_value,
    summary.tracks.B.realized_pnl,
    quotes
  );

  const totalCostValue = trackA.costValue + trackB.costValue;
  const totalMarketValue = trackA.marketValue + trackB.marketValue;
  const pricedHoldingsCount = trackA.pricedCount + trackB.pricedCount;
  const totalHoldingsCount = trackA.holdingCount + trackB.holdingCount;

  const totalUnrealizedPnl =
    pricedHoldingsCount > 0
      ? (trackA.unrealizedPnl ?? 0) + (trackB.unrealizedPnl ?? 0)
      : null;

  const pricedCostSum = [...summary.tracks.A.holdings, ...summary.tracks.B.holdings]
    .filter((h) => Boolean(quotes[h.symbol]))
    .reduce((acc, h) => acc + h.cost_value, 0);

  const totalUnrealizedPnlPct =
    totalUnrealizedPnl != null && pricedCostSum > 0
      ? (totalUnrealizedPnl / pricedCostSum) * 100
      : null;

  const hasToday = trackA.todayPnl != null || trackB.todayPnl != null;
  const totalTodayPnl = hasToday
    ? (trackA.todayPnl ?? 0) + (trackB.todayPnl ?? 0)
    : null;

  return {
    totalCapital: summary.total_capital,
    totalMarketValue,
    totalCostValue,
    estimatedAvailableCash: summary.total_capital - totalCostValue,
    positionRatio: summary.total_capital > 0 ? totalMarketValue / summary.total_capital : 0,
    totalUnrealizedPnl,
    totalUnrealizedPnlPct,
    totalTodayPnl,
    totalRealizedPnl: trackA.realizedPnl + trackB.realizedPnl,
    pricedHoldingsCount,
    totalHoldingsCount,
    tracks: { A: trackA, B: trackB },
  };
}
