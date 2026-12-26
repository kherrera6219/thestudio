/**
 * What the desktop app knows about the studio's health: the containers, asked from Docker,
 * and the list behind GET /v1/operations/health, when the backend answers.
 *
 * The answers come from other programs, so their shape is checked here, once.
 */

import type { ServiceState as Service, ServiceStates } from "../app/lib/electron-bridge";

export type { ServiceStates };
export type ServiceState = Service["state"];

export type HealthState = "ok" | "warning" | "critical" | "unknown";
export type HealthItem = {
  id: string;
  area: string;
  state: HealthState;
  title: string;
  detail: string;
  fix: string | null;
  since: string | null;
};
export type HealthAnswer = { checked_at: string; items: HealthItem[] };

export type HealthSource = {
  /** null when nothing could be asked. */
  services: () => Promise<ServiceStates | null>;
  /** null while the backend does not answer. */
  health: () => Promise<HealthAnswer | null>;
};

const STATES: readonly unknown[] = ["ok", "warning", "critical", "unknown"];

function isItem(value: unknown): value is HealthItem {
  if (typeof value !== "object" || value === null) return false;
  const item = value as Record<string, unknown>;
  return typeof item.id === "string" && typeof item.title === "string" && STATES.includes(item.state);
}

/** The items of an answer of GET /v1/operations/health; null when it is something else. */
export function healthAnswer(answer: unknown): HealthAnswer | null {
  if (typeof answer !== "object" || answer === null) return null;
  const { checked_at: checkedAt, items } = answer as Record<string, unknown>;
  if (!Array.isArray(items)) return null;
  return { checked_at: typeof checkedAt === "string" ? checkedAt : "", items: items.filter(isItem) };
}
