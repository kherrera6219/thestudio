import { REFERENCE_HEADER } from "../../../lib/reference";
import { text } from "../../../lib/server/config";
import { gatewayFetch, gaveUpWaiting } from "../../../lib/server/gateway-fetch";
import { currentReference, kindOf, logLine, traced } from "../../../lib/server/log";
import { readLimitedBody } from "../../../lib/server/limited-body";
import { requireOperatorRequestSession } from "../../../lib/server/operator-session";
import { getMissionVaultContext, getVaultSecret } from "../../../lib/server/vault";

const gatewayBase = text("MISSION_API_BASE_URL");

// Server-side internal service key — used for /internal/* routes that require
// orchestrator-level auth rather than a user-facing operator key.
const INTERNAL_SERVICE_API_KEY = text("INTERNAL_SERVICE_API_KEY");

type RouteContext = {
  params: Promise<{ path?: string[] }>;
};

function targetUrl(segments: string[], requestUrl: string): string {
  const baseUrl = new URL(gatewayBase.endsWith("/") ? gatewayBase : `${gatewayBase}/`);
  if (
    segments.some(
      (segment) =>
        segment === "" ||
        segment === "." ||
        segment === ".." ||
        segment.includes("\\") ||
        segment.includes("\0") ||
        segment.startsWith("/"),
    )
  ) {
    throw new Error("Invalid gateway proxy path segment.");
  }
  const joined = segments.join("/");
  const request = new URL(requestUrl);
  const target = new URL(joined, baseUrl);
  if (target.origin !== baseUrl.origin) {
    throw new Error("Gateway proxy target origin mismatch.");
  }
  target.search = request.search;
  return target.toString();
}

const STUDIO_VAULT_STEPS = new Set([
  "producer",
  "rights-review",
  "script",
  "edit-shot",
  "storyboard/generate",
  "own-picture",
  "repair-shot",
  "language",
  "produce",
  "fix-plan",
  "changes",
  "apply-changes",
]);

/** Production steps that call models and so need the operator's provider keys. */
function isStudioVaultRoute(path: string[]): boolean {
  if (path[0] !== "v1") {
    return false;
  }
  if (path.length === 3 && path[1] === "studio" && path[2] === "benchmark") {
    return true;
  }
  return path[1] === "productions" && STUDIO_VAULT_STEPS.has(path.slice(3).join("/"));
}

function forwardedHeaders(request: Request): Headers {
  const headers = new Headers(request.headers);
  headers.delete("host");
  headers.delete("connection");
  headers.delete("content-length");
  headers.set(REFERENCE_HEADER, currentReference());
  return headers;
}

/** The console's own answer when the gateway was not asked, or did not answer. */
function refused(status: number, detail: string): Response {
  return Response.json({ detail, request_id: currentReference() }, { status });
}

/** The key to send, and the one to try when the gateway does not know the first. */
async function chooseKey(path: string[]): Promise<{ key?: string; spare?: string }> {
  const adminApiKey = text("ORCHESTRATOR_ADMIN_API_KEY");
  if (path[0] === "v1" && path[1] === "maintenance" && adminApiKey) {
    return { key: adminApiKey };
  }
  // Hard requirement: orchestrator-internal routes MUST use the internal key.
  if (path[0] === "internal" && INTERNAL_SERVICE_API_KEY) {
    return { key: INTERNAL_SERVICE_API_KEY };
  }
  const operatorKey = await getVaultSecret("OPERATOR-API-KEY");
  if (!operatorKey) {
    // Local unlocked mode: no vault key, fallback to internal key for everything.
    return { key: INTERNAL_SERVICE_API_KEY || undefined };
  }
  // A stale OPERATOR-API-KEY left in the local vault from a prior session (after
  // backend keys are rotated) would otherwise break every operator route.
  return {
    key: operatorKey,
    spare: operatorKey === INTERNAL_SERVICE_API_KEY ? undefined : INTERNAL_SERVICE_API_KEY || undefined,
  };
}

/**
 * The body with the operator's provider keys from the local vault, for this one call.
 * The orchestrator uses them in memory and never stores them.
 */
async function withProviderKeys(body: ArrayBuffer): Promise<ArrayBuffer | Response> {
  try {
    const payload: unknown = JSON.parse(new TextDecoder("utf-8").decode(body));
    if (typeof payload !== "object" || payload === null || Array.isArray(payload)) {
      return refused(400, "Invalid JSON payload.");
    }
    return new TextEncoder().encode(JSON.stringify({ ...payload, vault: await getMissionVaultContext() })).buffer;
  } catch {
    return refused(400, "Invalid JSON payload.");
  }
}

async function askGateway(url: string, method: string, headers: Headers, body: ArrayBuffer | undefined, spare?: string) {
  const upstream = await gatewayFetch(url, { method, headers, body });
  // Self-heal: if the gateway does not know the operator key from the local
  // vault (401), retry once with the internal service key, which is always
  // valid in local mode. Prevents a leftover OPERATOR-API-KEY from silently
  // breaking the operations/databases views after backend keys rotate.
  // A 403 is an answer about a known key: a read-only key must stay read-only.
  if (upstream.status !== 401 || !spare) {
    return upstream;
  }
  const retryHeaders = new Headers(headers);
  retryHeaders.set("x-api-key", spare);
  return gatewayFetch(url, { method, headers: retryHeaders, body });
}

/**
 * The upstream response verbatim, with its HTTP status code, so callers can branch on it.
 * The body is streamed through unchanged for both success and error responses.
 */
function passedOn(upstream: Response): Response {
  const headers = new Headers(upstream.headers);
  headers.delete("content-encoding");
  headers.delete("content-length");
  return new Response(upstream.body, { status: upstream.status, statusText: upstream.statusText, headers });
}

function gatewayFailed(error: unknown): Response {
  logLine("ERROR", "gateway_failed", { error: kindOf(error) });
  if (gaveUpWaiting(error)) {
    // The gateway took the request, so the step goes on without us.
    return refused(
      504,
      "This step is taking longer than the console waits. The studio is still working on it: reload the page in a few minutes before you start it again.",
    );
  }
  // The backend is unreachable (connection refused, DNS failure, timeout).
  // Report it as a genuine 503 so the client treats it as a service outage.
  return refused(
    503,
    "Local runtime gateway is unavailable. Start the runtime or update MISSION_API_BASE_URL to enable live data.",
  );
}

/**
 * The browser's way to nearly all of the studio (see lib/api/request.ts). It adds the studio's
 * own keys to what it passes on, so only a signed-in operator may use it.
 */
async function proxy(request: Request, context: RouteContext): Promise<Response> {
  const unauthorized = requireOperatorRequestSession(request);
  if (unauthorized) {
    return unauthorized;
  }

  const { path = [] } = await context.params;
  const method = request.method.toUpperCase();
  let body = method === "GET" || method === "HEAD" ? undefined : await readLimitedBody(request);
  const headers = forwardedHeaders(request);
  const { key, spare } = headers.has("x-api-key") ? {} : await chooseKey(path);
  if (key) {
    headers.set("x-api-key", key);
  }
  if (method === "POST" && isStudioVaultRoute(path) && body && !(body instanceof Response)) {
    body = await withProviderKeys(body);
  }
  if (body instanceof Response) {
    return body;
  }

  let resolvedUrl: string;
  try {
    resolvedUrl = targetUrl(path, request.url);
  } catch (error) {
    return refused(400, error instanceof Error ? error.message : "Invalid gateway proxy path.");
  }
  try {
    return passedOn(await askGateway(resolvedUrl, method, headers, body, spare));
  } catch (error) {
    return gatewayFailed(error);
  }
}

export const GET = traced(proxy);
export const POST = traced(proxy);
export const PUT = traced(proxy);
export const PATCH = traced(proxy);
export const DELETE = traced(proxy);
