import type { DailyBar } from "../types/api";

export interface IndicatorPoint {
  bar: DailyBar;
  prevClose: number | null;
  changePct: number | null;
  ma5: number | null;
  ma10: number | null;
  ma20: number | null;
  ma60: number | null;
  volMa5: number | null;
  volMa10: number | null;
  volRatio5: number | null;
  dif: number | null;
  dea: number | null;
  macdHist: number | null;
}

export function sortAndDedupeBars(bars: DailyBar[]): DailyBar[] {
  const byDate = new Map<string, DailyBar>();
  for (const bar of bars) {
    byDate.set(bar.trade_date, bar);
  }
  return Array.from(byDate.values()).sort((a, b) => a.trade_date.localeCompare(b.trade_date));
}

export function computeSMA(values: number[], period: number): (number | null)[] {
  const out: (number | null)[] = new Array(values.length).fill(null);
  if (period <= 0) return out;
  let sum = 0;
  for (let i = 0; i < values.length; i++) {
    sum += values[i];
    if (i >= period) sum -= values[i - period];
    if (i >= period - 1) out[i] = sum / period;
  }
  return out;
}

export function computeEMA(values: number[], period: number): (number | null)[] {
  const out: (number | null)[] = new Array(values.length).fill(null);
  if (values.length === 0 || period <= 0) return out;
  const k = 2 / (period + 1);
  let ema = values[0];
  out[0] = ema;
  for (let i = 1; i < values.length; i++) {
    ema = values[i] * k + ema * (1 - k);
    out[i] = ema;
  }
  return out;
}

/**
 * Standard A-share MACD (12, 26, 9) matching Tonghuashun / Eastmoney convention:
 * DIF = EMA(12) - EMA(26), DEA = EMA(DIF, 9), HIST = 2 * (DIF - DEA).
 */
export function computeMACD(
  closes: number[],
  fast = 12,
  slow = 26,
  signal = 9
): { dif: (number | null)[]; dea: (number | null)[]; hist: (number | null)[] } {
  const n = closes.length;
  const dif: (number | null)[] = new Array(n).fill(null);
  const dea: (number | null)[] = new Array(n).fill(null);
  const hist: (number | null)[] = new Array(n).fill(null);
  if (n === 0) return { dif, dea, hist };

  const emaFast = computeEMA(closes, fast);
  const emaSlow = computeEMA(closes, slow);
  const kSignal = 2 / (signal + 1);
  let deaVal = 0;

  for (let i = 0; i < n; i++) {
    const f = emaFast[i];
    const s = emaSlow[i];
    if (f == null || s == null) continue;
    const d = f - s;
    dif[i] = d;
    if (i === 0) {
      deaVal = d;
    } else {
      deaVal = d * kSignal + deaVal * (1 - kSignal);
    }
    dea[i] = deaVal;
    hist[i] = 2 * (d - deaVal);
  }
  return { dif, dea, hist };
}

/**
 * Completed-day 5-day relative volume: today's volume divided by the mean volume
 * of the strictly preceding 5 completed sessions. Returns null when < 5 prior bars
 * or when the baseline mean is 0.
 */
export function computeCompletedVolRatio5(volumes: number[]): (number | null)[] {
  const out: (number | null)[] = new Array(volumes.length).fill(null);
  for (let i = 5; i < volumes.length; i++) {
    let sum = 0;
    for (let j = i - 5; j < i; j++) {
      sum += volumes[j];
    }
    const mean = sum / 5;
    if (mean > 0 && volumes[i] >= 0) {
      out[i] = volumes[i] / mean;
    }
  }
  return out;
}

export function computeIndicatorSeries(rawBars: DailyBar[]): IndicatorPoint[] {
  const bars = sortAndDedupeBars(rawBars);
  if (bars.length === 0) return [];

  const closes = bars.map((b) => b.close);
  const volumes = bars.map((b) => b.volume);

  const ma5 = computeSMA(closes, 5);
  const ma10 = computeSMA(closes, 10);
  const ma20 = computeSMA(closes, 20);
  const ma60 = computeSMA(closes, 60);
  const volMa5 = computeSMA(volumes, 5);
  const volMa10 = computeSMA(volumes, 10);
  const volRatio5 = computeCompletedVolRatio5(volumes);
  const macd = computeMACD(closes, 12, 26, 9);

  return bars.map((bar, i) => {
    const prevClose = i > 0 ? bars[i - 1].close : null;
    const changePct =
      prevClose != null && prevClose > 0 ? ((bar.close - prevClose) / prevClose) * 100 : null;
    return {
      bar,
      prevClose,
      changePct,
      ma5: ma5[i],
      ma10: ma10[i],
      ma20: ma20[i],
      ma60: ma60[i],
      volMa5: volMa5[i],
      volMa10: volMa10[i],
      volRatio5: volRatio5[i],
      dif: macd.dif[i],
      dea: macd.dea[i],
      macdHist: macd.hist[i],
    };
  });
}
