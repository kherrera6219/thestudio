/** Sends the console's requests, and turns what goes wrong into words. */
import { keyFor, settle, stillRunning } from "../action-keys";
import { cleanReference, newReference, REFERENCE_HEADER, withReference } from "../reference";
import type { ErrorInfo, ErrorResponseBody, FactoryErrorPayload } from "../types/api";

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

export async function apiError(response: Response, sent: string): Promise<ApiError> {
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

export function postJson<T>(url: string, body: unknown, timeoutMs = 600_000): Promise<T> {
  return fetchJson<T>(url, { method: "POST", body: JSON.stringify(body), timeoutMs });
}
