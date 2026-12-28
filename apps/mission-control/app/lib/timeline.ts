/** The rules of the timeline editor: moving, trimming and the length of the film. */
import type { StudioTimelineRow } from "./api-client";

export const TRANSITIONS: Record<string, string> = {
  cut: "Cut",
  fade: "Fade over the shot before",
  black: "Through black",
};
export const MIN_SHOT_S = 0.5;

const tenth = (value: number) => Math.round(value * 10) / 10;

export function filmLength(rows: StudioTimelineRow[]): number {
  return tenth(rows.reduce((sum, row) => sum + row.duration_s, 0));
}

/** Whether the shot can go one place up (-1) or down (1). It stays inside its act and chapter. */
export function canMove(rows: StudioTimelineRow[], index: number, step: -1 | 1): boolean {
  const other = rows[index + step];
  return other !== undefined && other.part === rows[index].part;
}

export function move(rows: StudioTimelineRow[], index: number, step: -1 | 1): StudioTimelineRow[] {
  if (!canMove(rows, index, step)) return rows;
  const next = [...rows];
  [next[index], next[index + step]] = [next[index + step], next[index]];
  return next;
}

/** The row with a new start, length or take, always inside the footage there is. */
export function trim(row: StudioTimelineRow, change: Partial<StudioTimelineRow>): StudioTimelineRow {
  const next = { ...row, ...change };
  if (change.asset_id !== undefined && change.asset_id !== row.asset_id) {
    next.length_s = row.takes.find((take) => take.asset_id === change.asset_id)?.length_s || row.length_s;
    next.still = false;
  }
  next.in_s = next.still ? 0 : Math.max(0, Math.min(next.in_s, next.length_s - MIN_SHOT_S));
  next.duration_s = Math.max(MIN_SHOT_S, Math.min(next.duration_s, next.length_s - next.in_s));
  return next;
}

/** The row with the clip that was just changed, trimmed the way the person left the one before. */
export function withNewClip(row: StudioTimelineRow, fresh: StudioTimelineRow): StudioTimelineRow {
  return trim({ ...row, takes: fresh.takes, repair_usd: fresh.repair_usd }, { asset_id: fresh.asset_id });
}
