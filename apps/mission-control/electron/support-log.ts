/**
 * Turns log lines into lines that are safe to give to someone else.
 *
 * Nothing is searched for and removed: a line can hold a title, a prompt or a name that no
 * search knows. Instead a line gets through only when all of it is known, and of the others
 * only known phrases, numbers and program names are told. What is not known is counted.
 */
import { RETIRED_NAMES, isKnownSetting } from "../app/lib/settings-check";
import { SERVICE_IMAGES, STARTUP_STEPS, COMPOSE_PROJECT, DEFAULT_IMAGE_REGISTRY } from "./factory-stack";

/** The services of deploy/docker-compose.yaml. */
export const SERVICES: readonly string[] = [
  ...SERVICE_IMAGES, "redis", "postgres", "pgbouncer", "object-store", "jaeger",
];

const TIME = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:[.,]\d{1,9})?(?:Z|[+-]\d\d:?\d\d)?/;

/** A date and time, written anew from its numbers; null for anything else. */
export function safeTime(value: unknown): string | null {
  if (typeof value !== "string" || !TIME.test(value) || TIME.exec(value)![0] !== value) return null;
  const at = new Date(value.replace(",", ".").replace(/(\.\d{3})\d+/, "$1"));
  return Number.isNaN(at.getTime()) ? null : at.toISOString();
}

// --- The app's own lines ----------------------------------------------------

const any = (names: readonly string[]) => `(?:${names.map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`;
const NUMBER = "-?\\d{1,12}";
const VERSION = "\\d{1,4}\\.\\d{1,4}\\.\\d{1,4}(?:-(?:rc|beta|alpha)\\.?\\d{1,3})?";
const BUILD = `(?:${VERSION}|no version)(?: \\([0-9a-f]{7,12}\\))?`;
const SERVICE = any(SERVICES);
const IMAGE = `(?:${any([DEFAULT_IMAGE_REGISTRY])}/)?thestudio(?:-app)?-${any(SERVICE_IMAGES)}:(?:latest|v${VERSION})`;
const REASON = "(?:abnormal-exit|killed|crashed|oom|launch-failed|integrity-failure|memory-eviction|clean-exit)";
const PROCESS = "(?:GPU|Utility|Zygote|Sandbox helper|Pepper Plugin|Pepper Plugin Broker|Unknown)";

const OWN_LINES = [
  ...["Checking Docker Desktop…", "Docker Desktop is running.", "docker CLI not found on PATH",
    "docker daemon did not answer", "First run: choose an AI provider key…", "Configuration ready.",
    "the first-run window was closed; quitting", "docker compose up", "Services started.", "backend ready",
    "Waiting for services to report healthy…", "Services did not become healthy in time.",
    "Could not write the backend settings.", "ENVIRONMENT is now desktop",
    "keys in backend.env: protected", "keys in backend.env: unavailable", "keys in backend.env: replaced",
    "stopping factory (containers kept, data kept)", "start with Windows enabled", "start with Windows disabled",
    "the certificates of the database and the queue have ended or are damaged; making new ones",
    "the studio did not come back after it was told about the new certificates; going back",
    "the new certificates did not work; going back to the old ones, trying again tomorrow",
    "the old certificates did not answer either", "made a support file",
  ].map((line) => line.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")),
  `theStudio Console ${VERSION} started`,
  `embedded server exited(?: unexpectedly)? with code (?:${NUMBER}|null)`,
  `(?:Image ${NUMBER} of ${NUMBER} already present\\.|All ${NUMBER} images ready\\.)`,
  `present: ${IMAGE} ${BUILD}`,
  `not used: ${IMAGE} is ${BUILD}, the app is ${BUILD}`,
  `pulling ${IMAGE}`,
  "Status: (?:Downloaded newer image|Image is up to date) for " + IMAGE,
  "(?:Digest|digest): sha256:[0-9a-f]{64}",
  "[0-9a-f]{12}: Pull complete",
  "the running services are from another build; work in progress: (?:idle|busy|unknown)",
  `WARNING: after the start the services are ${BUILD}, the app is ${BUILD}`,
  `replacing services ${BUILD} with ${BUILD}`,
  `(?:Container|Network|Volume) ${COMPOSE_PROJECT}[-_](?:${SERVICE}(?:-\\d{1,3})?|hgr-network|render-net|internal-net) +` +
    "(?:Creating|Created|Recreate|Recreated|Starting|Started|Running|Waiting|Healthy|Unhealthy|Error|Exited|Stopping|Stopped|Removing|Removed)",
  `(?:render-process-gone: reason=${REASON}|child-process-gone: type=${PROCESS} reason=${REASON}) exitCode=${NUMBER}`,
  `renewing the certificates of the database and the queue; ${NUMBER} days left`,
  `the new certificates are in use for ${NUMBER} days`,
  `put the (?:postgres|redis) certificate back after a renewal that broke off`,
].map((line) => new RegExp(`^${line}$`));

/** Lines that name settings: only names the studio defines are told. */
const SETTING_LINES: ReadonlyArray<[RegExp, string]> = [
  [/^new settings with their default: (.+)$/, "new settings with their default"],
  [/^settings nothing reads any more, taken out: (.+)$/, "settings taken out"],
  [/^new random passwords for: (.+)$/, "new random passwords for"],
  [/^setting (\S+?)(?::| is ).*$/, "a setting has a value that can't be used"],
];

export function safeSettingName(name: string): string {
  return isKnownSetting(name) || RETIRED_NAMES.includes(name) ? name : "a name theStudio does not know";
}

// --- Phrases of other programs ----------------------------------------------

/** What Docker, Windows, the databases and Node say when something is wrong. */
export const PHRASES: readonly string[] = [
  "port is already allocated", "address already in use", "no space left on device", "not enough space",
  "permission denied", "access is denied", "connection refused", "connection reset", "connection timed out",
  "context deadline exceeded", "i/o timeout", "no such host", "network is unreachable", "tls handshake timeout",
  "certificate verify failed", "certificate has expired", "certificate is not yet valid", "unknown ca",
  "manifest unknown", "pull access denied", "unauthorized", "toomanyrequests", "is unhealthy", "is not running",
  "dependency failed to start", "failed to start", "error response from daemon", "cannot connect to the docker daemon",
  "docker desktop is unable to start", "wsl", "virtualization", "mounts denied", "invalid mount config",
  "no such file or directory", "no such container", "no such image", "out of memory", "oomkilled", "killed", "cannot allocate memory",
  "read-only file system", "input/output error", "disk quota exceeded", "database or disk is full",
  "password authentication failed", "no pg_hba.conf entry", "too many connections", "remaining connection slots",
  "database system is ready to accept connections", "database system is shut down", "database system was interrupted",
  "the database system is starting up", "could not connect to server", "server closed the connection unexpectedly",
  "deadlock detected", "statement timeout", "query_wait_timeout", "server_login_retry", "could not write to file",
  "ready to accept connections", "background saving error", "misconf", "wrongpass", "noauth", "loading redis is loading",
  "application startup complete", "application startup failed", "shutting down", "traceback", "unhandled exception",
  "econnrefused", "econnreset", "etimedout", "enotfound", "enospc", "eacces", "eperm", "ebusy", "enoent", "eaddrinuse", "epipe", "emfile",
  "err_connection_refused", "err_connection_reset", "err_empty_response", "err_timed_out", "err_failed",
  "rate limit", "quota", "timed out", "timeout", "could not", "failed", "error", "warning", "fatal", "panic",
];
const PHRASE = new RegExp(`(?<![a-z0-9_])${any(PHRASES)}(?![a-z0-9_])`, "g");

/** The known phrases in a text, each once; "" when there are none. */
export function knownPhrases(text: string): string {
  const seen = new Set(text.slice(0, 20_000).toLowerCase().match(PHRASE) ?? []);
  return [...seen].slice(0, 8).join("; ");
}

export function safeOwnLine(line: string): string | null {
  const space = line.indexOf(" ");
  const time = safeTime(line.slice(0, space));
  if (!time) return null;
  const text = line.slice(space + 1).trim();
  if (OWN_LINES.some((known) => known.test(text)) || STARTUP_STEPS.some(({ label }) => label === text)) return `${time} ${text}`;
  for (const [pattern, words] of SETTING_LINES) {
    const names = pattern.exec(text)?.[1];
    if (names) return `${time} ${words}: ${[...new Set(names.split(", ").map(safeSettingName))].join(", ")}`;
  }
  const phrases = knownPhrases(text);
  return phrases ? `${time} (part of a line) ${phrases}` : null;
}

// --- The services' lines ----------------------------------------------------

const LEVEL = /^(?:DEBUG|INFO|WARNING|ERROR|CRITICAL)$/;
/** Our own packages and the libraries under them. */
const LOGGER = /^(?:orchestrator|api_gateway|protocol_bus|render_worker|dashboard|shared_runtime|thestudio|uvicorn|fastapi|httpx|psycopg|redis|asyncio)(?:\.[a-z][a-z0-9_]{0,30}){0,4}$/;
const EXCEPTION = /^(?:[a-z_][a-z0-9_]{0,30}\.){0,5}([A-Z][A-Za-z]{2,50}(?:Error|Exception|Timeout|Exit|Interrupt|Failure|Warning))(?::|$)/;
const FRAME = /^\s*File "(?:\/[^"]*\/)?((?:orchestrator|api_gateway|protocol_bus|render_worker|dashboard|shared_runtime)\/[a-z0-9_/]{1,80}\.py)", line (\d{1,6})/;
const METHOD = /^(?:GET|POST|PUT|PATCH|DELETE)$/;
/** The one number that people quote, such as k7f3-92qd-4m8x. Older releases made long ones. */
const REFERENCE = /^(?:[2-9a-hjkmnp-tv-z]{4}(?:-[2-9a-hjkmnp-tv-z]{4}){2}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/;

/** A text of the expected form, or an empty one. */
const matching = (value: unknown, form: RegExp): string => (typeof value === "string" && form.test(value) ? value : "");

/** The kind of a Python error and where in our code it happened, never its message. */
function exceptionOf(text: string): string {
  const lines = text.split("\n");
  const lastFrame = lines.reduce((last, line, index) => (/^\s+File "/.test(line) ? index : last), -1);
  const verdict = lines.slice(lastFrame + 1).find((line) => /^\S/.test(line)) ?? "";
  const frames = lines.map((line) => FRAME.exec(line)).filter((found) => found !== null).slice(-4);
  return [EXCEPTION.exec(verdict)?.[1], ...frames.map(([, file, at]) => `${file}:${at}`)].filter(Boolean).join(" < ");
}

function safeJsonLine(entry: Record<string, unknown>): string | null {
  const time = safeTime(entry.ts);
  if (!time) return null;
  const level = matching(entry.level, LEVEL);
  const reference = matching(entry.request_id, REFERENCE);
  const { status } = entry;
  const failed = !["", "DEBUG", "INFO"].includes(level);
  const parts = [
    level,
    matching(entry.logger, LOGGER),
    matching(entry.method, METHOD),
    typeof status === "number" && status >= 100 && status < 600 ? String(status) : "",
    typeof entry.exc === "string" ? exceptionOf(entry.exc) : "",
    failed && typeof entry.message === "string" ? knownPhrases(entry.message) : "",
    reference && `reference ${reference}`,
  ].filter(Boolean);
  // A quiet line that says only which part of the program spoke is of no use.
  return parts.length > 2 || failed ? `${time} ${parts.join(" ")}` : null;
}

/** One line of `docker compose logs`: "orchestrator-1  | {...}". */
export function safeServiceLine(line: string): string | null {
  const [, name, text] = /^([a-z-]+)-\d+\s+\|\s?(.*)$/.exec(line) ?? [];
  if (!name || !SERVICES.includes(name)) return null;
  try {
    const entry: unknown = JSON.parse(text);
    if (typeof entry === "object" && entry !== null) {
      const safe = safeJsonLine(entry as Record<string, unknown>);
      return safe && `${name}: ${safe}`;
    }
  } catch {
    // Not one of our services: PostgreSQL, Redis and the like write plain text.
  }
  const phrases = knownPhrases(text);
  if (!phrases) return null;
  const [day, hour] = text.split(" ", 2);
  const time = safeTime(text.split(" ", 1)[0]) ?? safeTime(`${day}T${hour}Z`);
  return `${name}: ${time ? `${time} ` : ""}${phrases}`;
}

/** The lines that are safe, and how many were left out. */
export function safeLines(lines: string[], safe: (line: string) => string | null): string {
  const kept = lines.map(safe).filter((line) => line !== null);
  const left = lines.length - kept.length;
  if (left) kept.push(`(${left} other lines were left out, because they can hold private words.)`);
  return kept.map((line) => `${line}\n`).join("");
}
