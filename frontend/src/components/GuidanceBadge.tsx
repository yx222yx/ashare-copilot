import { GUIDANCE_META, PLAN_STATUS_LABEL } from "../lib/format";
import type { GuidanceState, PlanStatus, Track } from "../types/api";

export function TrackBadge({ track }: { track: Track }) {
  const isA = track === "A";
  return (
    <span
      className="v-pill v-mono"
      style={{
        backgroundColor: isA ? "var(--v-accent-soft)" : "var(--v-teal-soft)",
        color: isA ? "var(--v-accent)" : "var(--v-teal-text)",
      }}
    >
      {isA ? "Track A 主仓" : "Track B 龙头"}
    </span>
  );
}

export function GuidanceBadge({ state }: { state: GuidanceState }) {
  const meta = GUIDANCE_META[state];
  return (
    <span className="v-pill" style={{ backgroundColor: meta.bg, color: meta.color }} title={meta.hint}>
      {meta.label}
    </span>
  );
}

export function PlanStatusBadge({ status }: { status: PlanStatus }) {
  const map: Record<PlanStatus, { bg: string; color: string }> = {
    DRAFT: { bg: "var(--v-well)", color: "var(--v-ink-2)" },
    LOCKED: { bg: "var(--v-accent-soft)", color: "var(--v-accent)" },
    ACTIVE: { bg: "var(--v-teal-soft)", color: "var(--v-teal-text)" },
    CLOSED: { bg: "var(--v-well)", color: "var(--v-ink-3)" },
    EXPIRED: { bg: "var(--v-orange-soft)", color: "var(--v-orange-text)" },
  };
  const style = map[status];
  return (
    <span className="v-pill" style={{ backgroundColor: style.bg, color: style.color }}>
      {PLAN_STATUS_LABEL[status]}
    </span>
  );
}

export function LeftTrialBadge() {
  return (
    <span
      className="v-pill"
      style={{ backgroundColor: "var(--v-orange-soft)", color: "var(--v-orange-text)" }}
      title="左侧试错：首仓不得超过该股计划总仓位的 1/3"
    >
      左侧试错 · 首仓≤1/3
    </span>
  );
}
