import { keyFor, settle, stillRunning } from "./action-keys";
import type { SettingProblem } from "./settings-check";
import { plainName } from "./producer";
import { cleanReference, newReference, REFERENCE_HEADER, withReference } from "./reference";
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
  ApiSchemas,
  ErrorInfo,
  ErrorResponseBody,
  FactoryErrorPayload,
} from "./types/api";

const DEFAULT_TIMEOUT_MS = 10_000;
// A lost connection is tried once more by itself; after that the person decides.
const RECONNECT_MS = 500;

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
  // From the answer's `error` (docs/ERROR_CODES.md), or from what the console itself knows.
  errorCode?: string;
  recoveryAction?: string;
  /** Finds the request in the logs of the services. */
  requestId?: string;

  constructor(
    message: string,
    statusCode: number,
    extra?: Omit<ParsedError, "message">,
  ) {
    super(message);
    this.statusCode = statusCode;
    this.errorCode = extra?.errorCode;
    this.recoveryAction = extra?.recoveryAction;
    this.requestId = extra?.requestId;
  }
}

type ParsedError = {
  message: string;
  errorCode?: string;
  recoveryAction?: string;
  requestId?: string;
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

/** The words that belong to one error: its own, or better ones that the console has. */
function wordsOf(detail: unknown, info: ErrorInfo | null): ParsedError | null {
  const known = _extractFactoryUserPayload(detail) ?? _extractFastApiValidationErrors(detail);
  if (known) {
    return known;
  }
  if (typeof detail === "string" && detail.trim().length > 0) {
    // What the console says about this text goes before the general words of the answer.
    const own = normalizeApiErrorMessage(detail);
    // Other errors can speak of an API key too, such as one a media provider needs.
    const aboutOurKey = !info || info.code.startsWith("key_") || own.errorCode !== "MISSION_CONTROL_API_KEY_REQUIRED";
    return !info || (own.errorCode && aboutOurKey) ? own : { message: info.message };
  }
  if (detail && typeof detail === "object") {
    const { message, brief_issues, rights_issues } = detail as Record<string, unknown>;
    if (typeof message === "string") {
      // A refused brief lists what to fix next to its message.
      const issues = [brief_issues, rights_issues]
        .flatMap((list) => (Array.isArray(list) ? list : []))
        .filter((issue): issue is string => typeof issue === "string");
      return normalizeApiErrorMessage(issues.length > 0 ? `${message}: ${issues.join("; ")}` : message);
    }
  }
  return info && { message: info.message };
}

async function parseError(response: Response): Promise<ParsedError> {
  try {
    const payload = (await response.json()) as ErrorResponseBody;
    const info = typeof payload.error?.message === "string" ? payload.error : null;
    const words = _extractFactoryUserPayload(payload) ?? wordsOf(payload.detail, info);
    if (words) {
      return {
        message: words.message,
        errorCode: words.errorCode ?? info?.code,
        recoveryAction: words.recoveryAction ?? info?.next_step,
        requestId: info?.request_id,
      };
    }
  } catch {
    // Not JSON: something other than the studio answered.
  }

  if (response.status === 429) {
    return { message: "Rate limit exceeded. Retry shortly." };
  }
  if (response.status >= 500) {
    return { message: "Service is temporarily unavailable." };
  }
  return { message: `Request failed with status ${response.status}` };
}

async function apiError(response: Response, sent: string): Promise<ApiError> {
  const { message, ...extra } = await parseError(response);
  const requestId = extra.requestId || cleanReference(response.headers.get("X-Correlation-Id")) || sent;
  return new ApiError(message, response.status, { ...extra, requestId });
}

/** Give an error that is not an answer, such as a lost connection, the number of its request. */
function numbered(error: unknown, requestId: string): unknown {
  return error instanceof Error ? Object.assign(error, { requestId }) : error;
}

function isAbortOrTimeoutError(error: unknown): boolean {
  if (!error || typeof error !== "object") {
    return false;
  }
  const candidate = error as { name?: unknown; message?: unknown };
  const marker = `${String(candidate.name ?? "")} ${String(candidate.message ?? "")}`.toLowerCase();
  return marker.includes("abort") || marker.includes("timeout") || marker.includes("timed out");
}

function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(new DOMException("aborted", "AbortError"));
    });
  });
}

/** Send a request that changes something, with its key, until its answer is known. */
async function fetchOnce(input: string, init: RequestInit & { signal: AbortSignal }): Promise<Response> {
  const action = `${init.method} ${input} ${String(init.body ?? "")}`;
  const key = keyFor(action);
  const send = () => fetch(input, { ...init, headers: { ...init.headers, "Idempotency-Key": key } });
  let response: Response;
  try {
    response = await send();
  } catch (error) {
    if (isAbortOrTimeoutError(error)) throw error;
    await pause(RECONNECT_MS, init.signal);
    response = await send();
  }
  while (stillRunning(response)) {
    await pause((Number(response.headers.get("Retry-After")) || 1) * 1000, init.signal);
    response = await send();
  }
  settle(action, key, response);
  return response;
}

export async function fetchJson<T>(input: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, ...requestInit } = init ?? {};
  const { signal, cleanup } = withTimeout(timeoutMs);
  // One number for the action, also when it has to be sent again.
  const reference = newReference();
  try {
    const request = {
      ...requestInit,
      cache: "no-store" as const,
      signal: requestInit.signal ?? signal,
      headers: {
        "Content-Type": "application/json",
        [REFERENCE_HEADER]: reference,
        ...(requestInit.headers ?? {}),
      },
    };
    const reads = (requestInit.method ?? "GET") === "GET";
    const response = await (reads ? fetch(input, request) : fetchOnce(input, request));

    if (!response.ok) {
      throw await apiError(response, reference);
    }
    return (await response.json()) as T;
  } catch (error) {
    if (isAbortOrTimeoutError(error)) {
      throw new ApiError("The local runtime took too long to respond.", 408, {
        errorCode: "LOCAL_RUNTIME_REQUEST_TIMEOUT",
        recoveryAction: "Wait for the runtime to finish warming up, then retry the request.",
        requestId: reference,
      });
    }
    throw error instanceof ApiError ? error : numbered(error, reference);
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
  reference?: string;
};

function referenceOf(error: Error): string | undefined {
  return (error as { requestId?: string }).requestId;
}

export function toDisplayError(err: unknown): DisplayError {
  if (err instanceof ApiError) {
    return {
      whatHappened: err.message,
      whatYouCanDo: err.recoveryAction ?? "Try again. If the problem persists, retry shortly.",
      errorCode: err.errorCode,
      reference: err.requestId,
    };
  }
  if (err instanceof Error) {
    return {
      whatHappened: err.message || "An unexpected error occurred.",
      whatYouCanDo: "Try again. If the problem persists, retry shortly.",
      reference: referenceOf(err),
    };
  }
  return {
    whatHappened: typeof err === "string" && err ? err : "An unexpected error occurred.",
    whatYouCanDo: "Try again. If the problem persists, retry shortly.",
  };
}

/** An error for the place it is shown: what happened, what to do, and its reference number. */
export function errorWords(error: unknown, fallback: string): string {
  if (!(error instanceof Error)) {
    return fallback;
  }
  const next = error instanceof ApiError ? error.recoveryAction : undefined;
  const words =
    !next || error.message.includes(next)
      ? error.message
      : `${/[.!?…]$/.test(error.message) ? error.message : `${error.message}.`} ${next}`;
  return withReference(words, referenceOf(error));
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

export type HealthItem = ApiSchemas["HealthItem"];

/** Asked every few seconds, also while the studio is down. */
export async function getStudioHealth(): Promise<ApiSchemas["StudioHealth"]> {
  return fetchJson(missionApiUrl("/v1/operations/health"));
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
): Promise<ApiSchemas["AlertState"]> {
  return fetchJson<ApiSchemas["AlertState"]>(
    missionApiUrl(`/v1/operations/alerts/${encodeURIComponent(alertId)}/state`),
    {
      method: "POST",
      body: JSON.stringify({ state }),
    },
  );
}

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

/** Whether the log of decisions is whole and unchanged. */
export type DecisionCheck = ApiSchemas["DecisionCheck"];

export async function listDecisions(
  given: { productionId?: string; before?: number } = {},
): Promise<ApiSchemas["DecisionPage"]> {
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
  const reference = newReference();
  const headers = { [REFERENCE_HEADER]: reference };
  const response = await fetch(missionApiUrl("/v1/audit/export"), { cache: "no-store", headers });
  if (!response.ok) throw await apiError(response, reference);
  return response.blob();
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

// ---------------------------------------------------------------------------
// Studio productions: screening (build-out PR 7)
// ---------------------------------------------------------------------------

export type StudioProduction = ApiSchemas["Production"];

export type StudioMaster = ApiSchemas["Asset"];

export type StudioMasters = ApiSchemas["Masters"];

export type StudioFinalReview = ApiSchemas["FinalReview"];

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
export type StudioProductionEntry = ApiSchemas["ProductionEntry"];

export type ProductionPage = Omit<ApiSchemas["ProductionPage"], "count">;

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
export async function trashStudioProduction(productionId: string): Promise<ApiSchemas["TrashedProduction"]> {
  return fetchJson<ApiSchemas["TrashedProduction"]>(productionPath(productionId), { method: "DELETE" });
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

export type StudioShot = ApiSchemas["Shot"];

export type StudioScene = ApiSchemas["Scene"];

/** What one slow step was asked, in the person's words. */
export type StudioAsked = ApiSchemas["Asked"];

/** The last slow step did not get to its end, and nothing has run since. */
export type StudioStepProblem = ApiSchemas["StepProblem"];

/** The last run broke off because the studio stopped, and nothing has run since. */
export type StudioInterruptedRun = ApiSchemas["InterruptedRun"];

/** The last run ended because a person pressed Stop, and nothing has run since. */
export type StudioStoppedRun = ApiSchemas["StoppedRun"];

export type StudioRunningJob = ApiSchemas["RunningJob"];

export type StudioProductionDetail = ApiSchemas["ProductionDetail"];

/** One decision the Producer asks for, shown as a card with options to pick. */
export type StudioProducerQuestion = ApiSchemas["ProducerQuestion"];

/** The conversation saved on the production: `metadata.producer`. */
export type StudioProducerConversation = ApiSchemas["ProducerConversation"];

export type StudioAsset = ApiSchemas["Asset"];

/** The plan made before the script: `metadata.direction`. */
export type StudioCreativePlan = ApiSchemas["Direction"];

/** A reference image the Art Reviewer rejected twice; the shoot waits for a person. */
export type StudioArtDecision = ApiSchemas["ShootDecision"] & {
  reference: string;
  asset_id: string;
  art_review: true;
  issues: string[];
};

/** A reference with no picture, after trying; nothing is filmed until a person decides. */
export type StudioMissingReference = ApiSchemas["ShootDecision"] & { reference: string; missing: true };

export type StudioRunState = ApiSchemas["RunState"];

export type StudioSpend = ApiSchemas["Spend"];

export type StudioProviders = ApiSchemas["Providers"];

function productionPath(productionId: string, suffix = ""): string {
  return missionApiUrl(`/v1/productions/${encodeURIComponent(productionId)}${suffix}`);
}

function postJson<T>(url: string, body: unknown, timeoutMs = 600_000): Promise<T> {
  return fetchJson<T>(url, { method: "POST", body: JSON.stringify(body), timeoutMs });
}

/** The studio took a slow step on. It goes on when the page is closed; the production shows how it goes. */
export type StudioStepStarted = ApiSchemas["StepStarted"];

function startStep(productionId: string, suffix: string, body: unknown): Promise<StudioStepStarted> {
  return fetchJson<StudioStepStarted>(productionPath(productionId, suffix), {
    method: "POST",
    body: JSON.stringify(body),
    headers: { Prefer: "respond-async" },
    // It reaches the studio also when the page is closed right after the press.
    keepalive: true,
    timeoutMs: 30_000,
  });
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
): Promise<StudioStepStarted> {
  return startStep(productionId, "/producer", { message, answers });
}

export async function reviewStudioRights(productionId: string): Promise<StudioStepStarted> {
  return startStep(productionId, "/rights-review", {});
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

export async function writeStudioScript(productionId: string): Promise<StudioStepStarted> {
  return startStep(productionId, "/script", {});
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
): Promise<ApiSchemas["RunStarted"]> {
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
export async function stopStudioRun(productionId: string, now = false): Promise<ApiSchemas["StopAccepted"]> {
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
    const page = await fetchJson<ApiSchemas["AssetPage"]>(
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

export type StudioBible = ApiSchemas["StoryBible"];

export type StudioReferenceHit = ApiSchemas["ReferenceHit"];

export type StudioCleanupReport = ApiSchemas["CleanupReport"];

export type StudioStatusSheet = ApiSchemas["StatusSheet"];

export async function getStudioStatusSheet(productionId: string): Promise<StudioStatusSheet> {
  return fetchJson<StudioStatusSheet>(productionPath(productionId, "/status-sheet"));
}

/** What the person decided about a film, as a text they can keep. */
export async function getStudioCreativeRecord(
  productionId: string,
): Promise<ApiSchemas["CreativeRecord"]> {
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
  const payload = await fetchJson<ApiSchemas["ReferenceResults"]>(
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

export type StudioActs = ApiSchemas["ActScreenings"];

export async function getStudioActs(productionId: string): Promise<StudioActs> {
  return fetchJson<StudioActs>(productionPath(productionId, "/acts"));
}

export async function reviewStudioAct(
  productionId: string,
  act: number,
  decision: "approve" | "changes",
  notes: string,
): Promise<ApiSchemas["ReviewedProduction"]> {
  return postJson(productionPath(productionId, `/acts/${act}/review`), { decision, notes }, 30_000);
}

// ---------------------------------------------------------------------------
// Changes from the screening notes
// ---------------------------------------------------------------------------

export type StudioChangeKind = StudioChange["kind"];

export type StudioChange = ApiSchemas["ChangeItem"];

export type StudioChangePlan = ApiSchemas["ChangePlan"];

export type StudioChanges = ApiSchemas["ChangeState"];

export async function getStudioChanges(productionId: string): Promise<StudioChanges> {
  return fetchJson<StudioChanges>(productionPath(productionId, "/changes"));
}

/** Have the Director turn the open notes, and `notes` if given, into a priced plan. */
export async function planStudioChanges(productionId: string, notes = ""): Promise<StudioStepStarted> {
  return startStep(productionId, "/changes", { notes });
}

export async function applyStudioChanges(
  productionId: string,
  planId: string,
  items: string[],
): Promise<ApiSchemas["ChangesStarted"]> {
  return postJson(productionPath(productionId, "/apply-changes"), { plan_id: planId, items }, 30_000);
}
