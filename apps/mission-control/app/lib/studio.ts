/** Small display helpers for the studio console pages (build-out PR 9). */

import type { StudioArtDecision } from "./api-client";

export type StudioTone = "healthy" | "warning" | "critical" | "info" | "neutral";

const STATUS_LABELS: Record<string, string> = {
  draft: "Brief in progress",
  brief_locked: "Brief locked",
  in_production: "In production",
  in_review: "Ready to screen",
  delivered: "Delivered",
  cancelled: "Cancelled",
};

export function productionStatusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status.replace(/_/g, " ");
}

export function productionStatusTone(status: string): StudioTone {
  switch (status) {
    case "delivered":
      return "healthy";
    case "in_review":
      return "warning";
    case "in_production":
    case "brief_locked":
      return "info";
    case "cancelled":
      return "critical";
    default:
      return "neutral";
  }
}

export function usd(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "-";
  }
  return `$${value.toFixed(2)}`;
}

/** Share of the cap already spent, 0 to 100, or null without a cap. */
export function capUsedPercent(spent: number | null | undefined, cap: number | null | undefined): number | null {
  if (!cap || cap <= 0) {
    return null;
  }
  return Math.min(100, Math.max(0, Math.round(((spent ?? 0) / cap) * 100)));
}

export type TimelineSegment = { shotId: string; startS: number; durationS: number; label: string };

/** Lay the shots end to end so a click on one can seek the player. */
export function timelineSegments(
  shots: Array<{ id: string; duration_s: number | null; description?: string }>,
): TimelineSegment[] {
  let clock = 0;
  return shots.map((shot) => {
    const duration = shot.duration_s && shot.duration_s > 0 ? shot.duration_s : 0;
    const segment = { shotId: shot.id, startS: clock, durationS: duration, label: shot.description ?? shot.id };
    clock += duration;
    return segment;
  });
}

export function shotVerdictTone(verdict: string | undefined): StudioTone {
  if (verdict === "pass") {
    return "healthy";
  }
  if (verdict === "redo") {
    return "warning";
  }
  if (verdict === "escalate") {
    return "critical";
  }
  return "neutral";
}

/** References waiting on the operator, from the stored outcome of a production run. */
export function artDecisions(pipeline: unknown): StudioArtDecision[] {
  const shoot = (pipeline as { shoot?: { decisions?: unknown } } | null | undefined)?.shoot;
  const decisions = Array.isArray(shoot?.decisions) ? shoot.decisions : [];
  return decisions.filter(
    (item): item is StudioArtDecision =>
      typeof item === "object" && item !== null && (item as { art_review?: unknown }).art_review === true,
  );
}
