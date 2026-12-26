/** Productions, alerts and production changes as entries of one list. */
import type { StudioProductionEntry } from "../../lib/api-client";
import { humanizeState } from "../../lib/format";
import { serviceName } from "../../lib/names";
import { plainName } from "../../lib/producer";
import { productionStatusLabel } from "../../lib/studio";
import type { OperationsAlertRecord, ProductionActivityEvent } from "../../lib/types";

export type AuditEntry = {
  id: string;
  ts: string;
  category: "production" | "alert" | "event";
  severity: "info" | "warning" | "critical";
  title: string;
  detail: string;
  source: string;
  productionId?: string;
};

export function productionToEntry(p: StudioProductionEntry): AuditEntry {
  return {
    id: `production-${p.production_id}`,
    ts: p.updated_at,
    category: "production",
    severity: p.status === "cancelled" ? "critical" : p.status === "in_review" ? "warning" : "info",
    title: `Production: ${p.title}`,
    detail: `Now ${productionStatusLabel(p.status)}`,
    source: "studio",
    productionId: p.production_id,
  };
}

export function alertToEntry(a: OperationsAlertRecord): AuditEntry {
  const sev: AuditEntry["severity"] =
    a.severity === "critical" || a.severity === "high" ? "critical"
    : a.severity === "medium" ? "warning"
    : "info";
  return {
    id: `alert-${a.alert_id}`,
    ts: a.created_at,
    category: "alert",
    severity: sev,
    title: a.title,
    detail: `${plainName(a.state)} · ${serviceName(a.source)}`,
    source: a.source,
  };
}

export function eventToEntry(
  ev: ProductionActivityEvent,
  titles: Map<string, string>,
): AuditEntry {
  const sev: AuditEntry["severity"] =
    ev.new_state.toUpperCase() === "CANCELLED" ? "warning"
    : ev.run_status?.startsWith("shoot_") ? "warning"
    : "info";
  const transition =
    ev.previous_state && ev.previous_state !== ev.new_state
      ? `${humanizeState(ev.previous_state)} → ${humanizeState(ev.new_state)}`
      : humanizeState(ev.new_state);
  const name = ev.title || titles.get(ev.production_id) || "A production";
  const run = ev.run_status ? ` · run: ${humanizeState(ev.run_status)}` : "";
  return {
    id: `event-${ev.production_id}-${ev.ts}`,
    ts: ev.ts,
    category: "event",
    severity: sev,
    title: name,
    detail: `${transition}${run}`,
    source: ev.production_id,
    productionId: ev.production_id,
  };
}

/** Newest first, each entry once. */
export function inOrder(list: AuditEntry[]): AuditEntry[] {
  return [...new Map(list.map((entry) => [entry.id, entry])).values()].sort(
    (a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime(),
  );
}

export function matching(entries: AuditEntry[], category: string, words: string): AuditEntry[] {
  const wanted = words.toLowerCase().trim();
  return entries.filter(
    (entry) =>
      (category === "ALL" || entry.category === category) &&
      [entry.title, entry.detail, entry.source].some((text) => text.toLowerCase().includes(wanted)),
  );
}
