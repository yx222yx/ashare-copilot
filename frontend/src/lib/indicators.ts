import type { DailyBar } from "../types/api";

export interface IndicatorPoint {
  bar: DailyBar;
  prevClose: number | null;
  changePct: number | null;
  ma5: number | null;
  ma10: number | null;
  ma20: number | null;
  ma60: number | null;
  bollMid: number | null;
  bollUpper: number | null;
  bollLower: number | null;
  volMa5: number | null;
  volMa10: number | null;
  volRatio5: number | null;
  dif: number | null;
  dea: number | null;
  macdHist: number | null;
  kdjK: number | null;
  kdjD: number | null;
  kdjJ: number | null;
  rsi6: number | null;
  rsi12: number | null;
  rsi24: number | null;
}

export interface TechnicalSummary {
  maAlignment: "多头排列" | "空头排列" | "均线缠绕" | null;
  macdState: string | null;
  ma20DeviationPct: number | null;
  kdjState: string | null;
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
 * Bollinger Bands (20, 2) using population standard deviation (standard Tonghuashun/Eastmoney).
 */
export function computeBOLL(
  closes: number[],
  period = 20,
  k = 2
): { mid: (number | null)[]; upper: (number | null)[]; lower: (number | null)[] } {
  const n = closes.length;
  const mid = computeSMA(closes, period);
  const upper: (number | null)[] = new Array(n).fill(null);
  const lower: (number | null)[] = new Array(n).fill(null);
  for (let i = period - 1; i < n; i++) {
    const mean = mid[i];
    if (mean == null) continue;
    let sumSq = 0;
    for (let j = i - period + 1; j <= i; j++) {
      const diff = closes[j] - mean;
      sumSq += diff * diff;
    }
    const std = Math.sqrt(sumSq / period);
    upper[i] = mean + k * std;
    lower[i] = mean - k * std;
  }
  return { mid, upper, lower };
}

/**
 * Standard A-share MACD (12, 26, 9):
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
    deaVal = i === 0 ? d : d * kSignal + deaVal * (1 - kSignal);
    dea[i] = deaVal;
    hist[i] = 2 * (d - deaVal);
  }
  return { dif, dea, hist };
}

/**
 * Standard Tonghuashun KDJ (9, 3, 3), seeded with K=50, D=50.
 */
export function computeKDJ(
  bars: DailyBar[],
  period = 9
): { k: (number | null)[]; d: (number | null)[]; j: (number | null)[] } {
  const n = bars.length;
  const kArr: (number | null)[] = new Array(n).fill(null);
  const dArr: (number | null)[] = new Array(n).fill(null);
  const jArr: (number | null)[] = new Array(n).fill(null);
  if (n === 0) return { k: kArr, d: dArr, j: jArr };

  let prevK = 50;
  let prevD = 50;
  for (let i = 0; i < n; i++) {
    const start = Math.max(0, i - period + 1);
    let lowN = Infinity;
    let highN = -Infinity;
    for (let idx = start; idx <= i; idx++) {
      if (bars[idx].low < lowN) lowN = bars[idx].low;
      if (bars[idx].high > highN) highN = bars[idx].high;
    }
    const span = highN - lowN;
    const rsv = span > 0 ? ((bars[i].close - lowN) / span) * 100 : 50;
    const curK = (2 * prevK + rsv) / 3;
    const curD = (2 * prevD + curK) / 3;
    const curJ = 3 * curK - 2 * curD;
    kArr[i] = curK;
    dArr[i] = curD;
    jArr[i] = curJ;
    prevK = curK;
    prevD = curD;
  }
  return { k: kArr, d: dArr, j: jArr };
}

/**
 * Wilder/Tonghuashun smoothed RSI(period).
 */
export function computeRSI(closes: number[], period: number): (number | null)[] {
  const n = closes.length;
  const out: (number | null)[] = new Array(n).fill(null);
  if (n <= period || period <= 0) return out;

  let avgGain = 0;
  let avgLoss = 0;
  for (let i = 1; i <= period; i++) {
    const delta = closes[i] - closes[i - 1];
    if (delta > 0) avgGain += delta;
    else avgLoss -= delta;
  }
  avgGain /= period;
  avgLoss /= period;
  out[period] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);

  for (let i = period + 1; i < n; i++) {
    const delta = closes[i] - closes[i - 1];
    const gain = delta > 0 ? delta : 0;
    const loss = delta < 0 ? -delta : 0;
    avgGain = (avgGain * (period - 1) + gain) / period;
    avgLoss = (avgLoss * (period - 1) + loss) / period;
    out[i] = avgLoss === 0 ? (avgGain === 0 ? 50 : 100) : 100 - 100 / (1 + avgGain / avgLoss);
  }
  return out;
}

/**
 * Completed-day 5-day relative volume: today's volume divided by the mean volume
 * of the strictly preceding 5 completed sessions.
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
  const boll = computeBOLL(closes, 20, 2);
  const volMa5 = computeSMA(volumes, 5);
  const volMa10 = computeSMA(volumes, 10);
  const volRatio5 = computeCompletedVolRatio5(volumes);
  const macd = computeMACD(closes, 12, 26, 9);
  const kdj = computeKDJ(bars, 9);
  const rsi6 = computeRSI(closes, 6);
  const rsi12 = computeRSI(closes, 12);
  const rsi24 = computeRSI(closes, 24);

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
      bollMid: boll.mid[i],
      bollUpper: boll.upper[i],
      bollLower: boll.lower[i],
      volMa5: volMa5[i],
      volMa10: volMa10[i],
      volRatio5: volRatio5[i],
      dif: macd.dif[i],
      dea: macd.dea[i],
      macdHist: macd.hist[i],
      kdjK: kdj.k[i],
      kdjD: kdj.d[i],
      kdjJ: kdj.j[i],
      rsi6: rsi6[i],
      rsi12: rsi12[i],
      rsi24: rsi24[i],
    };
  });
}

export function summarizeTechnicalState(series: IndicatorPoint[]): TechnicalSummary {
  if (series.length === 0) {
    return { maAlignment: null, macdState: null, ma20DeviationPct: null, kdjState: null };
  }
  const last = series[series.length - 1];
  const prev = series.length >= 2 ? series[series.length - 2] : null;

  let maAlignment: TechnicalSummary["maAlignment"] = null;
  if (last.ma5 != null && last.ma10 != null && last.ma20 != null) {
    if (last.ma5 > last.ma10 && last.ma10 > last.ma20) maAlignment = "多头排列";
    else if (last.ma5 < last.ma10 && last.ma10 < last.ma20) maAlignment = "空头排列";
    else maAlignment = "均线缠绕";
  }

  let macdState: string | null = null;
  if (last.dif != null && last.dea != null && last.macdHist != null) {
    if (prev && prev.dif != null && prev.dea != null && prev.macdHist != null) {
      if (prev.dif <= prev.dea && last.dif > last.dea) macdState = "MACD 金叉";
      else if (prev.dif >= prev.dea && last.dif < last.dea) macdState = "MACD 死叉";
      else if (last.macdHist >= 0) {
        macdState = last.macdHist >= prev.macdHist ? "MACD 红柱扩张" : "MACD 红柱缩短";
      } else {
        macdState = last.macdHist <= prev.macdHist ? "MACD 绿柱扩张" : "MACD 绿柱缩短";
      }
    } else {
      macdState = last.macdHist >= 0 ? "MACD 多头红柱" : "MACD 空头绿柱";
    }
  }

  const ma20DeviationPct =
    last.ma20 != null && last.ma20 > 0 ? ((last.bar.close - last.ma20) / last.ma20) * 100 : null;

  let kdjState: string | null = null;
  if (last.kdjK != null && last.kdjD != null && last.kdjJ != null) {
    if (last.kdjJ > 90) kdjState = "KDJ 超买区";
    else if (last.kdjJ < 15) kdjState = "KDJ 超卖区";
    else if (prev && prev.kdjK != null && prev.kdjD != null) {
      if (prev.kdjK <= prev.kdjD && last.kdjK > last.kdjD) kdjState = "KDJ 金叉";
      else if (prev.kdjK >= prev.kdjD && last.kdjK < last.kdjD) kdjState = "KDJ 死叉";
    }
  }

  return { maAlignment, macdState, ma20DeviationPct, kdjState };
}
