/** Small display helpers for the studio console pages (build-out PR 9). */

import type { StudioArtDecision, StudioAsset } from "./api-client";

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

/** The shots a rendered cut holds. A cutdown, an act or a trailer has only some of the plan. */
export function masterShots<T extends { id: string; duration_s: number | null }>(
  master: { metadata: { shots?: string[]; shot_seconds?: number[] } } | null,
  planned: T[],
): Array<{ id: string; duration_s: number | null; description?: string }> {
  const order = master?.metadata.shots;
  if (!order) {
    return planned;
  }
  const byId = new Map(planned.map((shot) => [shot.id, shot]));
  return order.map((id, index) => ({
    ...byId.get(id),
    id,
    duration_s: master.metadata.shot_seconds?.[index] ?? byId.get(id)?.duration_s ?? null,
  }));
}

/**
 * Which spending cap ended the last run: the production's own, the studio's monthly one, or
 * none. A production cap that was raised since then no longer stops anything.
 */
export function capStop(
  production: { cost_cap_usd: number | null; metadata: Record<string, unknown> },
): "production" | "monthly" | null {
  const report = JSON.stringify(production.metadata.pipeline ?? production.metadata.shoot ?? null);
  if (/would pass the \$[\d,.]+ monthly cap/.test(report)) {
    return "monthly";
  }
  const hit = /would pass the production's \$([\d,]+(?:\.\d+)?) cap/.exec(report);
  if (!hit) {
    return null;
  }
  const raised = (production.cost_cap_usd ?? 0) > Number(hit[1].replace(/,/g, "")) + 0.005;
  return raised ? null : "production";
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

/**
 * The clips filmed for each shot, first take first. Dry-run placeholders and
 * files the cleanup removed have nothing to play, so they are left out.
 */
export function takesByShot(assets: StudioAsset[]): Map<string, StudioAsset[]> {
  const takes = new Map<string, StudioAsset[]>();
  for (const asset of assets) {
    if (asset.kind === "video" && asset.shot_id && asset.uri.startsWith("s3://")) {
      takes.set(asset.shot_id, [...(takes.get(asset.shot_id) ?? []), asset]);
    }
  }
  for (const list of takes.values()) {
    list.sort((a, b) => a.created_at.localeCompare(b.created_at));
  }
  return takes;
}
