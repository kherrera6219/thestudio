/**
 * The support file: one zip that says how this studio is doing, for someone who helps.
 *
 * It holds no keys, passwords, film titles, scripts, prompts, names or addresses. That is
 * done by building every part from what is known to be harmless (numbers, versions, states,
 * names that theStudio itself defines) instead of searching for what is not. A source that
 * does not answer is named in the file, so it also works with the backend or Docker away.
 * The file is saved on this PC. Nothing is ever sent.
 */
import fs from "fs";
import path from "path";

import { describeValue, isKnownSetting, settingProblems, environmentOf } from "../app/lib/settings-check";
import type { SupportFileResult } from "../app/lib/electron-bridge";
import type { HealthAnswer, ServiceStates } from "./health-source";
import { SERVICES, knownPhrases, safeLines, safeOwnLine, safeServiceLine, safeSettingName, safeTime } from "./support-log";
import { zipTexts } from "./zip";

export type SupportSources = {
  /** What Electron says about the app and the PC. */
  versions: Record<string, unknown>;
  /** The answer of /readyz: the build of the services. */
  gateway: () => Promise<unknown>;
  dockerVersion: () => Promise<unknown>;
  services: () => Promise<ServiceStates | null>;
  health: () => Promise<HealthAnswer | null>;
  /** The answer of POST /v1/maintenance/diagnostics. */
  backend: () => Promise<unknown>;
  /** backend.env with the keys in it. */
  settings: () => Record<string, string>;
  appLog: () => string[];
  consoleLog: () => string[];
  /** The output of `docker compose logs`. */
  serviceLogs: () => Promise<string[] | null>;
  /** The text of crash-report.json. */
  crash: () => string | null;
  daysOfCertificates: () => number;
};

/** A source may be away, hang or answer nonsense; the file is made all the same. */
const PATIENCE_MS = 45_000;

type Fields = Record<string, unknown>;
const fields = (value: unknown): Fields => (typeof value === "object" && value !== null ? (value as Fields) : {});
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

// --- What may pass ----------------------------------------------------------

const matching = (pattern: RegExp) => (value: unknown) =>
  typeof value === "string" && pattern.test(value) ? value : null;
const version = matching(/^v?\d{1,4}(?:\.\d{1,5}){0,3}(?:-(?:rc|beta|alpha|desktop)\.?\d{0,3})?$/);
const commit = matching(/^[0-9a-f]{7,40}$/);
const oneOf = (...known: string[]) => (value: unknown) => known.find((one) => one === value) ?? null;
const count = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? Math.round(value * 1000) / 1000 : null);

function safeVersions(given: Fields): Fields {
  return {
    app: version(given.app),
    commit: commit(given.commit),
    electron: version(given.electron),
    chrome: version(given.chrome),
    node: version(given.node),
    system: oneOf("win32", "darwin", "linux")(given.system),
    system_version: matching(/^\d{1,3}(?:\.\d{1,6}){1,3}/)(given.system_version)?.match(/^[\d.]+/)?.[0] ?? null,
    processor: oneOf("x64", "arm64", "ia32")(given.processor),
    memory_gb: count(given.memory_gb),
    free_disk_gb: count(given.free_disk_gb),
  };
}

const HEALTH_KINDS = ["service", "disk", "backup", "restore_test", "job", "spend", "errors"];

/** Items without their words: a title or detail can name a film. */
function safeHealth(answer: HealthAnswer): Fields {
  const numbers = new Map<string, number>();
  const items = answer.items.map(({ id, state, since }) => {
    const [kind, name = ""] = id.split(":", 2);
    if (!HEALTH_KINDS.includes(kind)) return { item: "something else", state, since: safeTime(since) };
    if (kind === "service") return { item: `service ${SERVICES.includes(name) ? name : "with another name"}`, state, since: safeTime(since) };
    if (!name) return { item: kind, state, since: safeTime(since) };
    numbers.set(kind, (numbers.get(kind) ?? 0) + 1);
    return { item: `${kind} ${numbers.get(kind)}`, state, since: safeTime(since) };
  });
  return { checked_at: safeTime(answer.checked_at), items };
}

const serviceState = oneOf("running", "starting", "unhealthy", "stopped", "missing");

function safeServices(found: ServiceStates): Fields {
  return {
    docker: serviceState(found.docker),
    services: found.services
      .filter(({ service }) => SERVICES.includes(service))
      .map(({ service, state }) => ({ service, state: serviceState(state) })),
  };
}

function safeSettings(settings: Record<string, string>): Fields {
  const used = Object.fromEntries(
    Object.entries(settings)
      .map(([name, value]) => [name, describeValue(name, value)] as const)
      .filter(([, words]) => words !== null),
  );
  const problems = settingProblems(settings).map(({ name, problem, used: instead }) => {
    // Of a name that is not ours, only the setting that was probably meant is told.
    if (isKnownSetting(name)) return `${name}: ${problem}. ${instead}.`;
    const meant = /did you mean (\w+)\?/.exec(instead)?.[1];
    return `${safeSettingName(name)}: ${meant ? `perhaps ${safeSettingName(meant)} was meant` : problem}.`;
  });
  return { environment: environmentOf(settings.ENVIRONMENT), settings: used, problems };
}

const PROVIDERS = ["gemini", "openai", "anthropic", "xai", "seedance", "elevenlabs", "ollama"];

function safeBackend(answer: unknown): Fields {
  const { python, environment, database, providers } = fields(answer);
  const { pool, latest_migration_version: migration, migration_count: migrations } = fields(database);
  const { initialized, pool_size: size, pool_available: free, requests_waiting: waiting } = fields(pool);
  // Older answers have the providers themselves, newer ones put them under "providers".
  const known = { ...fields(providers), ...fields(fields(providers).providers) };
  return {
    python: version(python),
    environment: oneOf("development", "desktop", "staging", "production")(environment),
    database: {
      pool_ready: initialized === true,
      pool_size: count(size),
      pool_available: count(free),
      requests_waiting: count(waiting),
      migration: matching(/^\d{1,4}$/)(migration),
      migrations: count(migrations),
    },
    providers: PROVIDERS.filter((name) => name in known).map((name) => {
      const one = fields(known[name]);
      return {
        provider: name,
        calls: count(one.call_count),
        errors: count(one.error_count),
        average_ms: count(one.avg_latency_ms),
        circuit: oneOf("closed", "open", "half_open", "half-open")(one.circuit_state),
      };
    }),
  };
}

const CRASHES = ["uncaughtException", "unhandledRejection", "render-process-gone", "child-process-gone", "did-fail-load", "embedded-server-exit"];

function safeCrash(text: string | null): Fields {
  let report: Fields = {};
  try {
    report = fields(JSON.parse(text ?? "{}"));
  } catch {
    return { note: "The last crash report could not be read." };
  }
  const kind = oneOf(...CRASHES)(report.crash_kind);
  if (!kind) return { note: "The app has not crashed." };
  const frames = list(report.stack).map((line) => /[\\/(]([a-z][a-z0-9-]{1,40}\.js):(\d{1,7}):(\d{1,7})\)?$/.exec(String(line)));
  return {
    kind,
    at: safeTime(report.generated_at),
    app: version(report.app_version),
    error: oneOf("Error", "TypeError", "RangeError", "ReferenceError", "SyntaxError", "URIError", "AggregateError")(report.error_name),
    phrases: knownPhrases(`${String(report.error_message ?? "")} ${String(report.errorDescription ?? "")} ${String(report.reason ?? "")}`),
    exit_code: count(report.exitCode),
    error_code: count(report.errorCode),
    where: frames.filter((found) => found !== null).map(([, file, line, column]) => `${file}:${line}:${column}`),
  };
}

// --- The file ---------------------------------------------------------------

type Part = { name: string; about: string; away: string; text: () => Promise<string | null> };

const json = (value: unknown) => `${JSON.stringify(value, null, 2)}\n`;

async function inTime<T>(work: () => Promise<T>, patience: number): Promise<T | null> {
  let timer: NodeJS.Timeout | undefined;
  try {
    return await Promise.race([
      work(),
      new Promise<null>((resolve) => { timer = setTimeout(() => resolve(null), patience); }),
    ]);
  } catch {
    // Not its message: that could hold anything.
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function parts(from: SupportSources): Part[] {
  const NO_ANSWER = "The studio's services did not answer.";
  const NO_DOCKER = "Docker did not answer.";
  return [
    {
      name: "versions.json",
      about: "The versions of the app, its services, Docker and Windows, with the memory and free space of this PC",
      away: "The versions could not be read.",
      text: async () => {
        const [gateway, docker] = await Promise.all([
          inTime(from.gateway, PATIENCE_MS / 3).then(fields),
          inTime(from.dockerVersion, PATIENCE_MS / 3),
        ]);
        return json({
          ...safeVersions(from.versions),
          services: { version: version(gateway.version), commit: commit(gateway.build) },
          docker: version(docker),
          certificate_days_left: count(from.daysOfCertificates()),
        });
      },
    },
    {
      name: "services.json",
      about: "Which of the studio's services run",
      away: NO_DOCKER,
      text: async () => from.services().then((found) => found && json(safeServices(found))),
    },
    {
      name: "health.json",
      about: "The health checks: which are good and which are not, without the names of films",
      away: NO_ANSWER,
      text: async () => from.health().then((found) => found && json(safeHealth(found))),
    },
    {
      name: "studio.json",
      about: "The state of the database and of the AI providers, in numbers",
      away: NO_ANSWER,
      text: async () => from.backend().then((found) => (found ? json(safeBackend(found)) : null)),
    },
    {
      name: "settings.json",
      about: "Which settings are changed and which can't be used. Keys, passwords, folders and addresses only say that they are set",
      away: "The settings file could not be read.",
      text: async () => json(safeSettings(from.settings())),
    },
    {
      name: "last-crash.json",
      about: "What kind of crash the app had last, if it had one",
      away: "The last crash report could not be read.",
      text: async () => json(safeCrash(from.crash())),
    },
    {
      name: "app-log.txt",
      about: "What the app did lately. Only lines and phrases that theStudio knows",
      away: "The app's log could not be read.",
      text: async () =>
        `The app:\n${safeLines(from.appLog(), safeOwnLine)}\nThe console's own server:\n${safeLines(from.consoleLog(), safeOwnLine)}`,
    },
    {
      name: "service-logs.txt",
      about: "What the services reported lately: times, kinds of errors and places in the program, not their messages",
      away: NO_DOCKER,
      text: async () => from.serviceLogs().then((lines) => lines && safeLines(lines, safeServiceLine)),
    },
  ];
}

const HEAD = [
  "theStudio support file",
  "",
  "This file says how the studio on this PC is doing. It was made because somebody pressed the",
  "button for it, and it was only saved: theStudio sends it nowhere. Give it to the person who",
  "helps you, if you want to.",
  "",
  "It holds no keys, passwords, film titles, scripts, prompts, names or email addresses.",
  "",
];

/**
 * Makes the file in `folder`. `holdsSecret` is asked about the finished texts: should one of
 * this studio's own passwords be in there after all, no file is made.
 */
export async function makeSupportFile(
  from: SupportSources,
  folder: string,
  options: { now?: Date; holdsSecret?: (text: string) => boolean; patience?: number } = {},
): Promise<SupportFileResult> {
  const now = options.now ?? new Date();
  const made = await Promise.all(
    parts(from).map(async (part) => ({ ...part, content: await inTime(part.text, options.patience ?? PATIENCE_MS) })),
  );
  const contents = made.map(({ name, about, away, content }) => ({
    name,
    about,
    missing: content ? null : away,
  }));
  const readme = [
    ...HEAD,
    ...contents.map(({ name, about, missing }) => `- ${name}: ${missing ? `not in here. ${missing}` : `${about}.`}`),
    "",
  ].join("\r\n");
  const entries = [
    { name: "READ ME.txt", text: readme },
    ...made.filter(({ content }) => content).map(({ name, content }) => ({ name, text: content! })),
  ];
  if (entries.some(({ text }) => options.holdsSecret?.(text))) {
    throw new Error("The support file was not made, because a password of this studio would have been in it.");
  }
  const stamp = now.toISOString().slice(0, 19).replace("T", " ").replaceAll(":", "-");
  const file = path.join(folder, `theStudio support ${stamp}.zip`);
  fs.mkdirSync(folder, { recursive: true });
  fs.writeFileSync(`${file}.partial`, zipTexts(entries, now), { flush: true });
  fs.renameSync(`${file}.partial`, file);
  return { path: file, contents };
}
