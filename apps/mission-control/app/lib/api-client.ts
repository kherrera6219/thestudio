import type { Decision } from "./decisions";
import { plainName } from "./producer";
import type {
  GatewayHealth,
  LiveStateStreamEvent,
  ProductionActivityEvent,
  OperationsAgentIntegrationsSnapshot,
  OperationsAgentsSnapshot,
  OperationsAlertRecord,
  OperationsSummary,
} from "./types";
import type {
  ErrorResponseBody,
  FactoryErrorPayload,
} from "./types/api";

const DEFAULT_TIMEOUT_MS = 10_000;

// Browser and Electron both go through the Next.js /api/gateway proxy so the
// session cookie can inject x-api-key. Talking to :8200 directly 401s because
// the renderer has no operator key. Override only via NEXT_PUBLIC_API_PROXY_BASE_URL.
const getMissionApiBase = () => {
  if (typeof process !== "undefined" && process.env.NEXT_PUBLIC_API_PROXY_BASE_URL) {
    return process.env.NEXT_PUBLIC_API_PROXY_BASE_URL;
  }
  return "/api/gateway";
};

const missionApiBase = getMissionApiBase();

export class ApiError extends Error {
  statusCode: number;
  // Populated when the backend sends a Local-First standard error payload
  // ({ user_message, recovery_action, error_code }). Absent for plain errors.
  errorCode?: string;
  recoveryAction?: string;

  constructor(
    message: string,
    statusCode: number,
    extra?: { errorCode?: string; recoveryAction?: string },
  ) {
    super(message);
    this.statusCode = statusCode;
    this.errorCode = extra?.errorCode;
    this.recoveryAction = extra?.recoveryAction;
  }
}

type ParsedError = {
  message: string;
  errorCode?: string;
  recoveryAction?: string;
};

function normalizeApiErrorMessage(message: string): ParsedError {
  const normalized = message.trim();
  const lower = normalized.toLowerCase();

  if (lower.includes("x-api-key") || lower.includes("api key")) {
    return {
      message: "Mission Control is not authorized to read live runtime data.",
      recoveryAction:
        "Restart the local runtime stack and confirm INTERNAL_SERVICE_API_KEY is configured consistently for the gateway and orchestrator.",
      errorCode: "MISSION_CONTROL_API_KEY_REQUIRED",
    };
  }

  if (lower.includes("failed to fetch") || lower.includes("gateway is unavailable")) {
    return {
      message: "The local runtime gateway is not reachable.",
      recoveryAction:
        "Start the Docker runtime stack, verify http://localhost:8200/health, then retry.",
      errorCode: "LOCAL_RUNTIME_UNREACHABLE",
    };
  }

  if (lower.includes("orchestrator unavailable")) {
    return {
      message: "The orchestrator service is not reachable.",
      recoveryAction: "Wait for the runtime health checks to settle, then refresh this view.",
      errorCode: "ORCHESTRATOR_UNREACHABLE",
    };
  }

  return { message: normalized };
}

function withTimeout(timeoutMs: number): { signal: AbortSignal; cleanup: () => void } {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  return {
    signal: controller.signal,
    cleanup: () => clearTimeout(timeoutId),
  };
}

function _extractFactoryUserPayload(detail: unknown): ParsedError | null {
  // Local-First standard user payload: { user_message, recovery_action, error_code }.
  if (detail && typeof detail === "object") {
    const candidate = detail as FactoryErrorPayload;
    if (typeof candidate.user_message === "string" && candidate.user_message.trim().length > 0) {
      return {
        message: candidate.user_message,
        errorCode: typeof candidate.error_code === "string" ? candidate.error_code : undefined,
        recoveryAction:
          typeof candidate.recovery_action === "string" ? candidate.recovery_action : undefined,
      };
    }
  }
  return null;
}

function _extractFastApiValidationErrors(detail: unknown): ParsedError | null {
  if (!Array.isArray(detail)) {
    return null;
  }

  const messages = detail
    .map((item) => {
      if (!item || typeof item !== "object") {
        return "";
      }
      const candidate = item as { loc?: unknown; msg?: unknown };
      const path = Array.isArray(candidate.loc)
        ? candidate.loc.map((part) => String(part)).join(".")
        : "";
      const msg = typeof candidate.msg === "string" ? candidate.msg.trim() : "";
      if (!msg) {
        return "";
      }
      return path ? `${path}: ${msg}` : msg;
    })
    .filter(Boolean);

  if (messages.length === 0) {
    return null;
  }

  return {
    message: `Validation failed: ${messages.slice(0, 4).join("; ")}`,
    errorCode: "REQUEST_VALIDATION_FAILED",
    recoveryAction: "Review the highlighted request fields and retry.",
  };
}

async function parseError(response: Response): Promise<ParsedError> {
  try {
    const payload = (await response.json()) as ErrorResponseBody;
    // Structured FactoryError payload may arrive under `detail` or at the top level.
    const structured =
      _extractFactoryUserPayload(payload.detail) ?? _extractFactoryUserPayload(payload);
    if (structured) {
      return structured;
    }
    const validation = _extractFastApiValidationErrors(payload.detail);
    if (validation) {
      return validation;
    }
    if (typeof payload.detail === "string" && payload.detail.trim().length > 0) {
      return normalizeApiErrorMessage(payload.detail);
    }
    if (
      payload.detail &&
      typeof payload.detail === "object" &&
      "message" in payload.detail &&
      typeof (payload.detail as { message?: unknown }).message === "string"
    ) {
      const { message, ...rest } = payload.detail as { message: string } & Record<string, unknown>;
      // A refused brief lists what to fix next to its message.
      const issues = [rest.brief_issues, rest.rights_issues]
        .flatMap((list) => (Array.isArray(list) ? list : []))
        .filter((issue): issue is string => typeof issue === "string");
      return normalizeApiErrorMessage(issues.length > 0 ? `${message}: ${issues.join("; ")}` : message);
    }
  } catch {
    // ignore
  }

  if (response.status === 429) {
    return { message: "Rate limit exceeded. Retry shortly." };
  }
  if (response.status >= 500) {
    return { message: "Service is temporarily unavailable." };
  }
  return { message: `Request failed with status ${response.status}` };
}

function isAbortOrTimeoutError(error: unknown): boolean {
  if (!error || typeof error !== "object") {
    return false;
  }
  const candidate = error as { name?: unknown; message?: unknown };
  const marker = `${String(candidate.name ?? "")} ${String(candidate.message ?? "")}`.toLowerCase();
  return marker.includes("abort") || marker.includes("timeout") || marker.includes("timed out");
}

export async function fetchJson<T>(input: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, ...requestInit } = init ?? {};
  const { signal, cleanup } = withTimeout(timeoutMs);
  try {
    const response = await fetch(input, {
      ...requestInit,
      cache: "no-store",
      signal: requestInit.signal ?? signal,
      headers: {
        "Content-Type": "application/json",
        ...(requestInit.headers ?? {}),
      },
    });

    if (!response.ok) {
      const parsed = await parseError(response);
      throw new ApiError(parsed.message, response.status, {
        errorCode: parsed.errorCode,
        recoveryAction: parsed.recoveryAction,
      });
    }
    return (await response.json()) as T;
  } catch (error) {
    if (isAbortOrTimeoutError(error)) {
      throw new ApiError("The local runtime took too long to respond.", 408, {
        errorCode: "LOCAL_RUNTIME_REQUEST_TIMEOUT",
        recoveryAction: "Wait for the runtime to finish warming up, then retry the request.",
      });
    }
    throw error;
  } finally {
    cleanup();
  }
}

/**
 * Structured, secret-free view of an error for user-facing display, following the
 * Local-First Error Handling Standard §4 (Something went wrong / What happened /
 * What you can do / Error code). Works for ApiError (with or without structured
 * fields) and any other Error or string.
 */
export type DisplayError = {
  whatHappened: string;
  whatYouCanDo: string;
  errorCode?: string;
};

export function toDisplayError(err: unknown): DisplayError {
  if (err instanceof ApiError) {
    return {
      whatHappened: err.message,
      whatYouCanDo: err.recoveryAction ?? "Try again. If the problem persists, retry shortly.",
      errorCode: err.errorCode,
    };
  }
  if (err instanceof Error) {
    return {
      whatHappened: err.message || "An unexpected error occurred.",
      whatYouCanDo: "Try again. If the problem persists, retry shortly.",
    };
  }
  return {
    whatHappened: typeof err === "string" && err ? err : "An unexpected error occurred.",
    whatYouCanDo: "Try again. If the problem persists, retry shortly.",
  };
}

export function missionApiUrl(path: string): string {
    const base = missionApiBase.endsWith("/") ? missionApiBase.slice(0, -1) : missionApiBase;
    const cleanPath = path.startsWith("/") ? path : `/${path}`;
    // Collapse /v1/v1 when a custom base already ends with /v1.
    if (base.endsWith("/v1") && cleanPath.startsWith("/v1/")) {
        return `${base}${cleanPath.slice(3)}`;
    }
    return `${base}${cleanPath}`;
}

export function missionStateStreamUrl(params?: {
  missionId?: string;
  includeAgentEvents?: boolean;
}): string {
  const searchParams = new URLSearchParams();
  if (params?.missionId) {
    searchParams.set("mission_id", params.missionId);
  }
  if (params?.includeAgentEvents === false) {
    searchParams.set("include_agent_events", "false");
  }
  const query = searchParams.toString();
  const base = missionApiUrl("/v1/stream/state");
  return query ? `${base}?${query}` : base;
}

export function parseLiveStateStreamMessage(raw: string): LiveStateStreamEvent | null {
  try {
    const parsed = JSON.parse(raw) as LiveStateStreamEvent;
    if (!parsed || typeof parsed !== "object") return null;
    if (typeof parsed.event_type !== "string" || typeof parsed.stream_id !== "string") return null;
    return parsed;
  } catch {
    return null;
  }
}

export async function getGatewayHealth(): Promise<GatewayHealth> {
  return fetchJson<GatewayHealth>(missionApiUrl("/health"));
}

export async function getGatewayReadyState(): Promise<{ ready: boolean; detail?: string }> {
  try {
    await fetchJson(missionApiUrl("/readyz"));
    return { ready: true };
  } catch (error: unknown) {
    if (error instanceof ApiError) {
      return { ready: false, detail: error.message };
    }
    return { ready: false, detail: "Readiness check failed." };
  }
}

export async function getOperationsSummary(): Promise<OperationsSummary> {
  return fetchJson<OperationsSummary>(missionApiUrl("/v1/operations/summary"));
}

export async function getOperationsAgents(): Promise<OperationsAgentsSnapshot> {
  return fetchJson<OperationsAgentsSnapshot>(missionApiUrl("/v1/operations/agents"));
}

export async function getOperationsAgentIntegrations(): Promise<OperationsAgentIntegrationsSnapshot> {
  return fetchJson<OperationsAgentIntegrationsSnapshot>(missionApiUrl("/v1/operations/agent-integrations"));
}

/** The newest change of each production; the last one's `cursor` asks for older ones. */
export async function listOperationsEvents(limit: number, cursor?: string): Promise<ProductionActivityEvent[]> {
  const older = cursor ? `&cursor=${encodeURIComponent(cursor)}` : "";
  return fetchJson<ProductionActivityEvent[]>(missionApiUrl(`/v1/operations/events?limit=${limit}${older}`));
}

export async function listOperationsAlerts(limit: number): Promise<OperationsAlertRecord[]> {
  return fetchJson<OperationsAlertRecord[]>(missionApiUrl(`/v1/operations/alerts?limit=${limit}`));
}

export async function updateAlertState(
  alertId: string,
  state: "acknowledged" | "resolved",
): Promise<{ alert_id: string; state: string }> {
  return fetchJson<{ alert_id: string; state: string }>(
    missionApiUrl(`/v1/operations/alerts/${encodeURIComponent(alertId)}/state`),
    {
      method: "POST",
      body: JSON.stringify({ state }),
    },
  );
}

export type PruneAuditResult = {
  generated_at: string;
  retention_days: number;
  total_rows_deleted: number;
  tables: Array<{ table_name: string; rows_deleted: number }>;
};

export async function pruneAuditTables(retentionDays?: number): Promise<PruneAuditResult> {
  const query = typeof retentionDays === "number" ? `?retention_days=${retentionDays}` : "";
  return fetchJson<PruneAuditResult>(missionApiUrl(`/v1/maintenance/prune-audit${query}`), {
    method: "POST",
  });
}

/** The studio's settings and state for support, without secrets. */
export async function createDiagnosticReport(): Promise<{ name: string }> {
  return fetchJson(missionApiUrl("/v1/maintenance/diagnostics"), { method: "POST" });
}

/** Whether the log of decisions is whole and unchanged. */
export type DecisionCheck = {
  state: "verified" | "not_verified" | "empty";
  entries: number;
  /** The short name of the key that signs exports: the same on every export of this studio. */
  seal_id: string;
  problems: string[];
  notes: string[];
};

export async function listDecisions(
  given: { productionId?: string; before?: number } = {},
): Promise<{ entries: Decision[]; next_before: number | null }> {
  const query = new URLSearchParams({ limit: "20" });
  if (given.productionId) query.set("production_id", given.productionId);
  if (given.before) query.set("before", String(given.before));
  return fetchJson(missionApiUrl(`/v1/audit?${query.toString()}`));
}

export async function checkDecisions(): Promise<DecisionCheck> {
  return fetchJson(missionApiUrl("/v1/audit/verify"), { timeoutMs: 60_000 });
}

/** The signed log, byte for byte: a changed byte breaks its signature. */
export async function exportDecisions(): Promise<Blob> {
  const response = await fetch(missionApiUrl("/v1/audit/export"), { cache: "no-store" });
  if (!response.ok) throw new ApiError((await parseError(response)).message, response.status);
  return response.blob();
}

export type StudioBackup = {
  name: string;
  kind: "scheduled" | "manual" | "before_update" | "before_restore";
  created_at: string;
  with_media: boolean;
  productions: number;
  media_files: number;
  bytes: number;
  /** What it took on the disk; media that earlier backups have is not stored again. */
  added_bytes: number;
};

export type MaintenanceJob = {
  kind: "backup" | "restore" | "restore_test";
  status: "running" | "finished" | "failed";
  error: string | null;
};

export type StudioBackups = { folder: string; backups: StudioBackup[]; job: MaintenanceJob | null };

/** One thing the studio does by itself. */
export type UpkeepTask = {
  task: "backup" | "restore_test" | "trash" | "history" | "media_cleanup";
  running: boolean;
  last_ok_at: string | null;
  error: string | null;
  failed_at: string | null;
  next_run_at: string | null;
  result: Record<string, unknown> | null;
};

export type MediaCleanupChoice = { enabled: boolean; days: number };

export type StudioUpkeep = {
  /** False when STUDIO_UPKEEP switches all of it off. */
  on: boolean;
  /** A film is being worked on, so nothing starts now. */
  waiting: boolean;
  tasks: UpkeepTask[];
  media_cleanup: MediaCleanupChoice;
};

export type MediaCleanupPreview = {
  days: number;
  films: {
    production_id: string;
    title: string;
    delivered_at: string;
    files: { asset_id: string; kind: string; shot_id: string | null; reason: string; bytes: number }[];
    bytes: number;
  }[];
  files: number;
  bytes: number;
  problems: string[];
};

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

// ---------------------------------------------------------------------------
// Studio productions: screening (build-out PR 7)
// ---------------------------------------------------------------------------

export type StudioProduction = {
  production_id: string;
  title: string;
  status: string;
  tier: string;
  target_runtime_s: number | null;
  cost_actual_usd: number | null;
  cost_cap_usd: number | null;
  updated_at: string;
};

export type StudioMaster = {
  asset_id: string;
  role: string;
  duration_s: number | null;
  width: number | null;
  height: number | null;
  created_at: string;
  metadata: {
    platform?: string;
    /** Which render of the film this cut is from. */
    revision?: number;
    aspect_ratio?: string;
    technical_issues?: string[];
    captions_too_fast?: string[];
    measurements?: { integrated_lufs?: number | null; true_peak_db?: number | null };
    stills?: string[];
    /** The shots in this cut, in order, and how long each one runs in it. */
    shots?: string[];
    shot_seconds?: number[];
    /** Episodes: chapter markers embedded in the master (build-out PR 12). */
    chapters?: { start_s: number; title: string }[];
    /** Episodes: set on a vertical cutdown master. */
    cutdown?: { key: string; label: string; duration_s: number; shot_ids: string[] };
    /** Features: set on an act master (build-out PR 13). */
    act?: { number: number; title: string; duration_s: number; shot_ids: string[] };
    /** Features: set on the trailer master. */
    trailer?: { label: string; duration_s: number; shot_ids: string[]; acts: number[] };
    provenance?: {
      manifest_sha256?: string;
      ai_generated?: boolean;
      disclosure?: { platform: string; label: string; how: string };
    };
  };
};

export type StudioReview = {
  decision: "approve" | "changes";
  notes: string;
  reviewer: string;
  at: string;
  master_asset_id: string | null;
};

export type StudioMasters = {
  production_id: string;
  status: string;
  masters: StudioMaster[];
  reviews: StudioReview[];
  /** Episodes: the newest thumbnail image, when one was made. */
  thumbnail?: { asset_id: string; metadata?: { source?: string } } | null;
  render?: { chapter_lines?: string; chapter_issues?: string[] };
  /** What the Mix Reviewer and the Director made of the newest cut. Advice only. */
  final_review?: StudioFinalReview | null;
};

export type StudioFinalReview = {
  master_asset_id: string;
  status: "reviewed" | "not_reviewed";
  reason?: string;
  mix?: { scores: Record<string, number>; notes: string[]; heard: boolean } | null;
  director?: { verdict: "ready" | "needs_changes"; summary: string; notes: string[] } | null;
};

/** The tab label for a master: a cutdown's own label, else its platform and shape. */
export function studioMasterLabel(master: StudioMaster): string {
  if (master.metadata.act) {
    const title = master.metadata.act.title ? `: ${master.metadata.act.title}` : "";
    return `Act ${master.metadata.act.number}${title}`;
  }
  if (master.metadata.trailer) {
    return "Trailer";
  }
  if (master.metadata.cutdown?.label) {
    return `${master.metadata.cutdown.label} ${master.metadata.aspect_ratio ?? ""}`.trim();
  }
  return `${plainName(master.metadata.platform ?? master.role)} ${master.metadata.aspect_ratio ?? ""}`.trim();
}

/** "m:ss" (or "h:mm:ss") for a chapter start. */
export function chapterTimestamp(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const secs = String(whole % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${secs}` : `${minutes}:${secs}`;
}

/** A production as a list shows it: without its brief and reports. */
export type StudioProductionEntry = StudioProduction & {
  /** Only in the trash: when it was deleted, and how long it can still be put back. */
  deleted_at?: string;
  removed_after?: string | null;
  days_left?: number | null;
};

export type ProductionPage = {
  productions: StudioProductionEntry[];
  /** How many match in all, not only on this page. */
  total: number;
  /** Every production by its status, whatever the filters are. */
  status_counts: Record<string, number>;
  next_cursor: string | null;
};

export type ProductionFilters = {
  /** One status, or several with commas. */
  status?: string;
  /** Words in the title or the idea. */
  query?: string;
  trash?: boolean;
};

/** One page of short entries, newest activity first. */
export async function listStudioProductions({
  status,
  query,
  trash,
  limit = 50,
  cursor,
}: ProductionFilters & { limit?: number; cursor?: string | null } = {}): Promise<ProductionPage> {
  const params = new URLSearchParams({ summary: "true", limit: String(limit) });
  if (status) params.set("status", status);
  if (query?.trim()) params.set("q", query.trim());
  if (trash) params.set("trash", "true");
  if (cursor) params.set("cursor", cursor);
  const page = await fetchJson<Partial<ProductionPage>>(missionApiUrl(`/v1/productions?${params.toString()}`));
  const productions = page.productions ?? [];
  return {
    productions,
    total: page.total ?? productions.length,
    status_counts: page.status_counts ?? {},
    next_cursor: page.next_cursor ?? null,
  };
}

/** Move a production to the trash. Refused while the studio works on it. */
export async function trashStudioProduction(productionId: string): Promise<{ days_left: number | null }> {
  return fetchJson<{ days_left: number | null }>(productionPath(productionId), { method: "DELETE" });
}

/** Take a production out of the trash, as it was. */
export async function restoreStudioProduction(productionId: string): Promise<StudioProduction> {
  return fetchJson<StudioProduction>(productionPath(productionId, "/restore"), { method: "POST" });
}

/** Remove a production that is in the trash. This cannot be undone. */
export async function deleteStudioProductionForGood(productionId: string): Promise<void> {
  await fetchJson(productionPath(productionId, "/delete-for-good"), { method: "POST" });
}

/** The whole production as one zip file, made while it downloads. */
export function studioExportUrl(productionId: string): string {
  return productionPath(productionId, "/export");
}

export async function getStudioMasters(productionId: string): Promise<StudioMasters> {
  return fetchJson<StudioMasters>(
    missionApiUrl(`/v1/productions/${encodeURIComponent(productionId)}/masters`),
  );
}

export function studioAssetUrl(productionId: string, assetId: string): string {
  return missionApiUrl(
    `/v1/productions/${encodeURIComponent(productionId)}/assets/${encodeURIComponent(assetId)}/content`,
  );
}

export function studioProvenanceUrl(productionId: string, assetId: string): string {
  return missionApiUrl(
    `/v1/productions/${encodeURIComponent(productionId)}/masters/${encodeURIComponent(assetId)}/provenance`,
  );
}

export async function reviewStudioProduction(
  productionId: string,
  decision: "approve" | "changes",
  notes: string,
  masterAssetId?: string,
): Promise<StudioProduction> {
  return fetchJson<StudioProduction>(
    missionApiUrl(`/v1/productions/${encodeURIComponent(productionId)}/review`),
    {
      method: "POST",
      body: JSON.stringify({ decision, notes, master_asset_id: masterAssetId ?? null }),
    },
  );
}

// ---------------------------------------------------------------------------
// Studio console: running a production (build-out PR 9)
// ---------------------------------------------------------------------------

export type StudioShot = {
  id: string;
  scene_id: string;
  description: string;
  duration_s: number | null;
  status: string;
  dialogue: string;
  /** Voice-over spoken by the narrator over this shot (explainers, faceless videos). */
  narration?: string;
  characters: string[];
  metadata: { qc?: { verdict?: string; overall?: number | null; issues?: string[] }; qc_redos?: number };
};

export type StudioScene = { id: string; title: string; summary?: string; shots: StudioShot[] };

/** The last run broke off because the studio stopped, and nothing has run since. */
export type StudioInterruptedRun = {
  kind: string;
  /** What it was doing, in words that fit after "while". */
  step: string | null;
  at: string;
  reason: string;
  message: string;
};

/** The last run ended because a person pressed Stop, and nothing has run since. */
export type StudioStoppedRun = {
  kind: string;
  /** What it was doing, in words that fit after "while". */
  step: string | null;
  at: string;
  by: string | null;
  /** It did not wait for the jobs that were out, so those are lost. */
  now: boolean;
  /** Jobs that were at a provider when Stop was pressed. */
  open_orders: number;
  message: string;
};

export type StudioRunningJob = {
  kind: string;
  step: string | null;
  started_at: string;
  stop_requested_at?: string | null;
  stop_now?: boolean;
  /** While stopping: jobs still at a provider. */
  waiting_for?: number;
};

export type StudioProductionDetail = StudioProduction & {
  running_job?: StudioRunningJob | null;
  interrupted_run?: StudioInterruptedRun | null;
  stopped_run?: StudioStoppedRun | null;
  brief: Record<string, unknown>;
  cost_estimate_usd: number | null;
  cost_remaining_usd: number | null;
  metadata: Record<string, unknown> & { producer?: StudioProducerConversation };
  scenes: StudioScene[];
};

/** One decision the Producer asks for, shown as a card with options to pick. */
export type StudioProducerQuestion = {
  id: string;
  question: string;
  options?: string[];
  recommended_default?: string | null;
  impact?: string;
};

export type StudioEstimate = { total_usd?: number; planned_shots?: number; runtime_s?: number };

/** The conversation saved on the production: `metadata.producer`. */
export type StudioProducerConversation = {
  chat?: Array<{ role: "user" | "producer"; content: string; at?: string }>;
  questions?: StudioProducerQuestion[];
  issues?: string[];
  /** "fallback" when no language model answered. */
  source?: string;
  estimate?: StudioEstimate | null;
};

export type StudioProducerTurn = {
  reply: string;
  questions: StudioProducerQuestion[];
  brief: Record<string, unknown>;
  brief_issues: string[];
  source: string;
  estimate?: StudioEstimate | null;
};

export type StudioAsset = {
  asset_id: string;
  kind: string;
  role: string;
  shot_id: string | null;
  uri: string;
  mime_type: string | null;
  duration_s: number | null;
  provider: string | null;
  model: string | null;
  cost_usd: number;
  created_at: string;
};

/** The plan made before the script: `metadata.direction`. */
export type StudioCreativePlan = {
  plan?: { vision: string; beats: Array<{ title: string; purpose: string }>; pacing: string };
  style_guide?: { palette?: string; lighting?: string; camera?: string; texture?: string };
  audience?: { hook: string; pacing: string; notes: string[] };
  research?: { facts: Array<{ fact: string; source: string }>; searched: boolean };
  set_aside?: string;
};

/** A reference image the Art Reviewer rejected twice; the shoot waits for a person. */
export type StudioArtDecision = {
  reference: string;
  asset_id: string;
  art_review: true;
  reason: string;
  issues: string[];
};

/** A reference with no picture, after trying; nothing is filmed until a person decides. */
export type StudioMissingReference = {
  reference: string;
  missing: true;
  /** The stored picture is gone, so it has to be made again. */
  remake?: boolean;
  reason: string;
};

export type StudioRunState = {
  production_id: string;
  status: string;
  running: boolean;
  /** Notes were sent back and nobody has agreed to what they change yet. */
  notes_waiting?: boolean;
  pipeline: Record<string, unknown> & { status?: string };
  qc: Record<string, unknown> & { status?: string; counts?: Record<string, number> };
  render: Record<string, unknown> & { status?: string };
};

export type StudioSpend = {
  period: string;
  settled_usd: number;
  reserved_usd: number;
  open_jobs: number;
  monthly_cap_usd: number | null;
  remaining_usd: number | null;
};

export interface StudioStoragePolicy {
  limits_mb: Record<string, number>;
  retention_days: number;
  /** One line per mistake in the storage settings. Nothing is deleted while there are any. */
  problems?: string[];
}

export type StudioProviders = {
  provider: string;
  models: Record<string, string>;
  /** One line per model setting that names a model its provider shut down. */
  model_warnings?: string[];
  unconfigured_kinds: string[];
  key_in_environment: boolean;
  rates: Record<string, number>;
  terms: { label?: string; commercial_use?: string; terms_url?: string; checked_on?: string };
  storage_policy?: StudioStoragePolicy;
};

function productionPath(productionId: string, suffix = ""): string {
  return missionApiUrl(`/v1/productions/${encodeURIComponent(productionId)}${suffix}`);
}

function postJson<T>(url: string, body: unknown, timeoutMs = 600_000): Promise<T> {
  return fetchJson<T>(url, { method: "POST", body: JSON.stringify(body), timeoutMs });
}

export async function createStudioProduction(title: string): Promise<StudioProduction> {
  return postJson<StudioProduction>(missionApiUrl("/v1/productions"), { title }, 30_000);
}

export async function getStudioProduction(productionId: string): Promise<StudioProductionDetail> {
  return fetchJson<StudioProductionDetail>(productionPath(productionId));
}

export async function sendProducerMessage(
  productionId: string,
  message: string,
  answers: Record<string, string> = {},
): Promise<StudioProducerTurn> {
  return postJson<StudioProducerTurn>(productionPath(productionId, "/producer"), { message, answers });
}

export async function reviewStudioRights(productionId: string): Promise<Record<string, unknown>> {
  return postJson(productionPath(productionId, "/rights-review"), {});
}

export async function lockStudioBrief(
  productionId: string,
  costCapUsd: number,
  rightsOverrideNote?: string,
): Promise<StudioProductionDetail> {
  return postJson(productionPath(productionId, "/lock-brief"), {
    cost_cap_usd: costCapUsd,
    ...(rightsOverrideNote ? { rights_override_note: rightsOverrideNote } : {}),
  }, 30_000);
}

export async function writeStudioScript(productionId: string): Promise<Record<string, unknown> & { status?: string }> {
  return postJson(productionPath(productionId, "/script"), {});
}

export async function approveStudioEstimate(productionId: string, costCapUsd: number): Promise<StudioProduction> {
  return postJson(productionPath(productionId, "/approve-estimate"), { cost_cap_usd: costCapUsd }, 30_000);
}

/**
 * Start or continue the run. `redoReferences` names references to make again first, and
 * `filmWithout` the ones to go without.
 */
export async function startStudioProduction(
  productionId: string,
  redoReferences: string[] = [],
  filmWithout: string[] = [],
): Promise<{ running: boolean; status: string }> {
  return postJson(
    productionPath(productionId, "/produce"),
    {
      ...(redoReferences.length > 0 ? { redo_references: redoReferences } : {}),
      ...(filmWithout.length > 0 ? { film_without: filmWithout } : {}),
    },
    30_000,
  );
}

/** Start nothing new. `now` also gives up on what was already sent. */
export async function stopStudioRun(productionId: string, now = false): Promise<StudioRunningJob> {
  return postJson(productionPath(productionId, "/stop"), { now });
}

export async function getStudioRunState(productionId: string): Promise<StudioRunState> {
  return fetchJson<StudioRunState>(productionPath(productionId, "/produce"));
}

export type StudioAssetList = { assets: StudioAsset[]; total: number };

async function readAssets(productionId: string, query: string, atMost: number): Promise<StudioAssetList> {
  const assets: StudioAsset[] = [];
  let total = 0;
  let cursor = "";
  do {
    const limit = Math.min(1000, atMost - assets.length);
    const from = cursor && `&cursor=${encodeURIComponent(cursor)}`;
    const page = await fetchJson<{ assets?: StudioAsset[]; total?: number; next_cursor?: string | null }>(
      productionPath(productionId, `/assets?limit=${limit}${query}${from}`),
    );
    assets.push(...(page.assets ?? []));
    total = page.total ?? assets.length;
    cursor = page.next_cursor ?? "";
  } while (cursor && assets.length < atMost);
  return { assets, total };
}

/** The newest `atMost` files of a production, and how many it has. */
export function listStudioAssets(productionId: string, atMost = 200): Promise<StudioAssetList> {
  return readAssets(productionId, "", atMost);
}

/** Every filmed take. A long film has more of them than one page holds. */
export async function listStudioTakes(productionId: string): Promise<StudioAsset[]> {
  return (await readAssets(productionId, "&kind=video", Number.MAX_SAFE_INTEGER)).assets;
}

export async function getStudioSpend(): Promise<StudioSpend> {
  return fetchJson<StudioSpend>(missionApiUrl("/v1/studio/spend"));
}

export async function getStudioProviders(): Promise<StudioProviders> {
  return fetchJson<StudioProviders>(missionApiUrl("/v1/studio/providers"));
}

export interface StudioBibleEntry {
  name: string;
  subject: string;
  description?: string;
  voice?: string;
  reference_asset_ids: string[];
  from_production: string;
}

export interface StudioBible {
  production_id: string;
  title: string;
  series: string;
  logline: string;
  look: string;
  characters: StudioBibleEntry[];
  locations: StudioBibleEntry[];
  chapters: string[];
  content_rules: string[];
  missing_references: string[];
}

export interface StudioReferenceHit {
  asset_id: string;
  production_id: string;
  production_title: string;
  series: string;
  subject: string;
  uri: string;
  created_at: string;
  score: number | null;
}

export interface StudioCleanupReport {
  production_id: string;
  dry_run: boolean;
  policy: StudioStoragePolicy;
  purge: Array<{ asset_id: string; kind: string; role: string; reason: string; bytes: number }>;
  purge_count: number;
  purge_bytes: number;
  kept: number;
  waiting: number;
  purged?: string[];
  errors?: Array<{ asset_id: string; error: string }>;
}

export interface StudioStatusSheet {
  production_id: string;
  title: string;
  stage: string;
  decided: string[];
  done: string[];
  open: Array<{ by: string; note: string }>;
  next: string[];
}

export async function getStudioStatusSheet(productionId: string): Promise<StudioStatusSheet> {
  return fetchJson<StudioStatusSheet>(productionPath(productionId, "/status-sheet"));
}

/** What the person decided about a film, as a text they can keep. */
export async function getStudioCreativeRecord(
  productionId: string,
): Promise<{ title: string; text: string }> {
  return fetchJson(productionPath(productionId, "/creative-record"));
}

export async function getStudioBible(productionId: string): Promise<StudioBible> {
  return fetchJson<StudioBible>(productionPath(productionId, "/bible"));
}

export async function searchStudioReferences(
  query: string,
  options: { series?: string; kind?: "character" | "location"; limit?: number } = {},
): Promise<StudioReferenceHit[]> {
  const params = new URLSearchParams();
  if (query.trim()) params.set("q", query.trim());
  if (options.series) params.set("series", options.series);
  if (options.kind) params.set("kind", options.kind);
  if (options.limit) params.set("limit", String(options.limit));
  const suffix = params.toString() ? `?${params.toString()}` : "";
  const payload = await fetchJson<{ results: StudioReferenceHit[] }>(
    missionApiUrl(`/v1/studio/references${suffix}`),
  );
  return payload.results ?? [];
}

// A preview unless dryRun is false: deleting media cannot be undone.
export async function cleanupStudioMedia(productionId: string, dryRun = true): Promise<StudioCleanupReport> {
  return postJson<StudioCleanupReport>(productionPath(productionId, "/cleanup"), { dry_run: dryRun }, 120_000);
}

// ---------------------------------------------------------------------------
// Features: per-act screenings (build-out PR 13)
// ---------------------------------------------------------------------------

export type StudioActScreening = {
  act: number;
  title: string;
  master_asset_id: string;
  decision: "pending" | "approved" | "changes";
  notes: string;
  at: string | null;
};

export type StudioActs = {
  production_id: string;
  acts: StudioActScreening[];
  waiting_on: number[];
  trailer?: { duration_s: number; acts: number[]; asset_id?: string } | null;
};

export async function getStudioActs(productionId: string): Promise<StudioActs> {
  return fetchJson<StudioActs>(productionPath(productionId, "/acts"));
}

export async function reviewStudioAct(
  productionId: string,
  act: number,
  decision: "approve" | "changes",
  notes: string,
): Promise<StudioProduction & { acts: StudioActScreening[] }> {
  return postJson(productionPath(productionId, `/acts/${act}/review`), { decision, notes }, 30_000);
}

// ---------------------------------------------------------------------------
// Changes from the screening notes
// ---------------------------------------------------------------------------

export type StudioChangeKind = "film" | "retime" | "narration" | "leave_out" | "bring_back" | "look" | "music";

export type StudioChange = {
  id: string;
  kind: StudioChangeKind;
  shot_id: string | null;
  /** The shots this change films or touches. */
  shots: string[];
  change: string;
  fields: Record<string, string | number>;
  /** What it costs besides filming shots. */
  other_usd: number;
  /** A shot coming back to the cut that has no clip yet. */
  never_filmed?: boolean;
};

export type StudioChangePlan = {
  id: string;
  read_by: string;
  items: StudioChange[];
  not_done: Array<{ note: string; reason: string }>;
  /** Shots that still need a clip whatever is chosen. */
  waiting: string[];
  shot_costs: Record<string, number>;
  total_usd: number;
};

export type StudioChanges = {
  production_id: string;
  status: string;
  open_notes: Array<{ at: string; notes: string; act?: number }>;
  plan: StudioChangePlan | null;
  budget: {
    cost_cap_usd: number | null;
    spent_usd: number;
    reserved_usd: number;
    left_usd: number | null;
    monthly_left_usd: number | null;
  };
  /** The job that holds the production now, if any. */
  busy: string | null;
};

export async function getStudioChanges(productionId: string): Promise<StudioChanges> {
  return fetchJson<StudioChanges>(productionPath(productionId, "/changes"));
}

/** Have the Director turn the open notes, and `notes` if given, into a priced plan. */
export async function planStudioChanges(productionId: string, notes = ""): Promise<StudioChanges> {
  return postJson<StudioChanges>(productionPath(productionId, "/changes"), { notes });
}

export async function applyStudioChanges(
  productionId: string,
  planId: string,
  items: string[],
): Promise<{ running: boolean }> {
  return postJson(productionPath(productionId, "/apply-changes"), { plan_id: planId, items }, 30_000);
}
