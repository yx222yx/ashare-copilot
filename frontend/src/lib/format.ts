import type { DeviationType, GuidanceState, PlanStatus, Stage, Track } from "../types/api";

export function fmtMoney(val: number | null | undefined, digits = 2): string {
  if (val == null || Number.isNaN(val)) return "—";
  return val.toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function fmtCompactMoney(val: number | null | undefined): string {
  if (val == null || Number.isNaN(val)) return "—";
  const abs = Math.abs(val);
  if (abs >= 1e8) return `${(val / 1e8).toFixed(2)}亿`;
  if (abs >= 1e4) return `${(val / 1e4).toFixed(1)}万`;
  return fmtMoney(val, 0);
}

export function fmtPct(val: number | null | undefined, digits = 2, signed = true): string {
  if (val == null || Number.isNaN(val)) return "—";
  const prefix = signed && val > 0 ? "+" : "";
  return `${prefix}${val.toFixed(digits)}%`;
}

export function fmtRatioPct(ratio: number | null | undefined, digits = 1): string {
  if (ratio == null || Number.isNaN(ratio)) return "—";
  return `${(ratio * 100).toFixed(digits)}%`;
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export const STAGE_LABEL: Record<Stage, string> = {
  OBSERVATION: "观察池",
  READY: "就绪池",
  HOLDING: "持仓池",
};

export const PLAN_STATUS_LABEL: Record<PlanStatus, string> = {
  DRAFT: "策略草案",
  LOCKED: "已锁定计划",
  ACTIVE: "持仓执行中",
  CLOSED: "已结案",
  EXPIRED: "已过期",
};

export const GUIDANCE_META: Record<
  GuidanceState,
  { label: string; bg: string; color: string; hint: string }
> = {
  WAIT_ENTRY: {
    label: "等待入场",
    bg: "var(--v-well)",
    color: "var(--v-ink-2)",
    hint: "未进入预设建仓区间",
  },
  IN_ENTRY_ZONE: {
    label: "进入买区",
    bg: "var(--v-accent-soft)",
    color: "var(--v-accent)",
    hint: "达到建仓区间，按计划分批执行",
  },
  HOLD_PLAN_INTACT: {
    label: "按计划持有",
    bg: "var(--v-teal-soft)",
    color: "var(--v-teal-text)",
    hint: "未触发减压与主仓退出条件，避免回本冲动清仓",
  },
  TRIGGER_RELIEF_REDUCE: {
    label: "触发减压减仓",
    bg: "var(--v-teal-soft)",
    color: "var(--v-teal-text)",
    hint: "仅按预设小比例减压，主仓继续绑定趋势规则",
  },
  TRIGGER_TRAILING_STOP: {
    label: "触发趋势止盈",
    bg: "var(--v-orange-soft)",
    color: "var(--v-orange-text)",
    hint: "触发主仓移动止盈或趋势/退潮条件",
  },
  TRIGGER_STOP_LOSS: {
    label: "触及止损线",
    bg: "var(--v-err-soft)",
    color: "var(--v-err)",
    hint: "已触及硬止损位，按计划果断风控",
  },
};

export const DEVIATION_LABEL: Record<DeviationType, string> = {
  TRACK_SWITCH: "持仓改轨",
  UNPLANNED_BUY: "计划外买入",
  OVERSIZED_LEFT_TRIAL: "左侧试错超仓",
  EARLY_BREAKEVEN_EXIT: "回本提前清仓",
  IGNORED_STOP_LOSS: "未执行止损",
  OVER_ALLOCATED: "超轨道配额",
};

export const TRACK_LABEL: Record<Track, string> = {
  A: "Track A · 基本面波段主仓",
  B: "Track B · 主线龙头小仓",
};
