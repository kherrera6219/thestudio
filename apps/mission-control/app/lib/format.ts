const TERMINAL_STATES = new Set(["COMPLETE", "FAILED"]);

export const PROGRESS_BY_STATE: Record<string, number> = {
  INTAKE: 8,
  QUEUED: 25,
  PM_INTAKE: 32,
  CEO_DELEGATED: 40,
  POD_ASSIGNED: 48,
  SPECIALIST_ASSIGNED: 56,
  RUNNING: 62,
  GATING: 74,
  FUSION: 82,
  VERIFIED: 88,
  COMPLETE: 100,
  FAILED: 100,
};

export const ETA_BY_STATE: Record<string, string> = {
  INTAKE: "about 2-3 minutes",
  QUEUED: "about 1-2 minutes",
  PM_INTAKE: "about 90 seconds",
  CEO_DELEGATED: "about 75 seconds",
  POD_ASSIGNED: "about 60 seconds",
  SPECIALIST_ASSIGNED: "about 45 seconds",
  RUNNING: "under 1 minute",
  GATING: "under 45 seconds",
  FUSION: "under 30 seconds",
  VERIFIED: "under 30 seconds",
  COMPLETE: "finished",
  FAILED: "unavailable",
};

export function normalizeState(state: string | null | undefined): string {
  return (state ?? "UNKNOWN").toUpperCase();
}

export function humanizeState(state: string | null | undefined): string {
  return normalizeState(state)
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/(^\w|\s\w)/g, (match) => match.toUpperCase());
}

export function isTerminalState(state: string | null | undefined): boolean {
  return TERMINAL_STATES.has(normalizeState(state));
}

export function formatDateTime(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return "Unknown";
  }
  return parsed.toLocaleString();
}

export function formatTime(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return "Unknown";
  }
  return parsed.toLocaleTimeString();
}

export function formatPercent(value: number): string {
  return `${Math.max(0, Math.min(100, Math.round(value)))}%`;
}

/** A file size in the largest unit that keeps it readable, e.g. `1.4 GB`. */
export function formatFileSize(bytes: number): string {
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let value = Math.max(0, bytes);
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${unit === 0 || value >= 100 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}
