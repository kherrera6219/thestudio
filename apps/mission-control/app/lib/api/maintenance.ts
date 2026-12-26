/** Looking after the studio: backups, cleaning up, settings and the report for support. */
import type { SettingProblem } from "../settings-check";
import type { ApiSchemas } from "../types/api";
import { fetchJson, missionApiUrl } from "./request";

export type PruneAuditResult = ApiSchemas["PruneResult"];

export async function pruneAuditTables(retentionDays?: number): Promise<PruneAuditResult> {
  const query = typeof retentionDays === "number" ? `?retention_days=${retentionDays}` : "";
  return fetchJson<PruneAuditResult>(missionApiUrl(`/v1/maintenance/prune-audit${query}`), {
    method: "POST",
  });
}

/** The studio's settings and state for support, without secrets. */
export async function createDiagnosticReport(): Promise<ApiSchemas["DiagnosticReport"]> {
  return fetchJson(missionApiUrl("/v1/maintenance/diagnostics"), { method: "POST" });
}

export type StudioBackup = ApiSchemas["Backup"];

export type MaintenanceJob = ApiSchemas["MaintenanceJob"];

export type StudioBackups = ApiSchemas["Backups"];

/** One thing the studio does by itself. */
export type UpkeepTask = ApiSchemas["UpkeepTask"];

export type MediaCleanupChoice = ApiSchemas["MediaCleanupChoice"];

export type StudioUpkeep = ApiSchemas["Upkeep"];

export type MediaCleanupPreview = ApiSchemas["MediaCleanupPreview"];

export type SettingsCheck = ApiSchemas["SettingsReport"];

/** The services' settings that are not used as they were written, and the console's own. */
export async function getSettingsCheck(): Promise<SettingsCheck> {
  const [check, own] = await Promise.all([
    fetchJson<SettingsCheck>(missionApiUrl("/v1/operations/settings")),
    fetchJson<{ problems: SettingProblem[] }>("/api/settings", { method: "GET" }),
  ]);
  const problems = check.problems.map((problem) => ({ ...problem, services: [...problem.services] }));
  for (const { name, value, problem, used } of own.problems) {
    const known = problems.find((found) => found.name === name);
    if (known) known.services.push("console");
    else problems.push({ name, value, problem, used, services: ["console"] });
  }
  return { ...check, problems };
}

export async function getUpkeep(): Promise<StudioUpkeep> {
  return fetchJson<StudioUpkeep>(missionApiUrl("/v1/maintenance/upkeep"));
}

export async function triggerRestoreTest(): Promise<MaintenanceJob> {
  return fetchJson<MaintenanceJob>(missionApiUrl("/v1/maintenance/restore-test"), { method: "POST" });
}

export async function previewMediaCleanup(days: number): Promise<MediaCleanupPreview> {
  return fetchJson<MediaCleanupPreview>(missionApiUrl(`/v1/maintenance/media-cleanup?days=${days}`));
}

export async function chooseMediaCleanup(choice: MediaCleanupChoice): Promise<MediaCleanupChoice> {
  return fetchJson<MediaCleanupChoice>(missionApiUrl("/v1/maintenance/media-cleanup"), {
    method: "POST",
    body: JSON.stringify(choice),
  });
}

export async function listBackups(): Promise<StudioBackups> {
  return fetchJson<StudioBackups>(missionApiUrl("/v1/maintenance/backups"));
}

export async function triggerBackup(): Promise<MaintenanceJob> {
  return fetchJson<MaintenanceJob>(missionApiUrl("/v1/maintenance/backup"), { method: "POST" });
}

export async function restoreBackup(name: string): Promise<MaintenanceJob> {
  return fetchJson<MaintenanceJob>(missionApiUrl("/v1/maintenance/restore"), {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}
