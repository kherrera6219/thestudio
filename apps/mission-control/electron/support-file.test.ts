// @vitest-environment node
/**
 * Plants private things in every place the support file is made from, in every form they
 * could have there, then opens the finished zip and looks for them.
 */
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { HealthAnswer, ServiceStates } from "./health-source";
import { makeSupportFile, type SupportSources } from "./support-file";
import { safeOwnLine, safeServiceLine, safeTime } from "./support-log";
import { unzipTexts } from "./test/unzip";

const AT = "2026-12-26T10:00:00.000Z";
const PRIVATE = {
  key: `sk-${"ant"}-${"Vq8x".repeat(8)}`,
  googleKey: `${"AI"}za${"Vq8x".repeat(9)}`,
  password: "correct-horse-battery",
  token: "9f8e7d6c".repeat(8),
  prompt: "Wide shot of a lighthouse at dusk, slow dolly in",
  script: "INT. KITCHEN - NIGHT. MARLOWE pours the coffee.",
  title: "The Lantern Keeper",
  titleAsName: "the_lantern_keeper",
  user: "Marisol Vantongeren",
  email: "marisol@example-mail.org",
};
const ALL = Object.values(PRIVATE);
const FOLDER = String.raw`C:\Users\Marisol Vantongeren\AppData\Roaming\theStudio Console`;
const everything = ALL.join(" ");
/** What must not be in the file: also parts, in any case. */
const TRACES = [
  ...ALL, "marisol", "vantongeren", "lantern", "keeper", "lighthouse", "dolly", "kitchen", "marlowe", "battery", "Vq8xVq8x", "9f8e7d6c", "example-mail",
];

const planted = (value: unknown): unknown => (typeof value === "string" ? `${value} ${everything}` : everything);

const service = (name: string, entry: Record<string, unknown>) => `${name}-1  | ${JSON.stringify(entry)}`;
const TRACE = [
  "Traceback (most recent call last):",
  '  File "/app/orchestrator/studio_shoot.py", line 88, in the_lantern_keeper',
  `    raise ValueError("${PRIVATE.prompt}")`,
  `ValueError: ${everything}`,
  `LanternKeeperError: ${PRIVATE.title}`,
].join("\n");

const APP_LINES = [
  `${AT} Docker Desktop is running.`,
  `${AT} present: thestudio-orchestrator:latest 2.4.0 (abcdef123456)`,
  `${AT} present: ${PRIVATE.titleAsName}:latest 2.4.0`,
  `${AT} setting STUDIO_COMPARE_TAKES is "${PRIVATE.key}": it must be one of off, sample, all. The default is used (off).`,
  `${AT} setting STUDIO_THE_LANTERN_KEEPER: theStudio has no setting of this name. It has no effect.`,
  `${AT} new settings with their default: STUDIO_TRASH_DAYS, STUDIO_THE_LANTERN_KEEPER`,
  `${AT} save video failed: ENOSPC: no space left on device, open '${FOLDER}\\${PRIVATE.title}.mp4'`,
  `${AT} renderer did-fail-load (-102): ERR_CONNECTION_REFUSED [http://localhost/?q=${PRIVATE.title}]`,
  `${AT} Container thestudio-app-redis-1  Started`,
  `${AT} Container thestudio-app-${PRIVATE.titleAsName}-1  Started`,
  `${AT} ${everything}`,
  `${PRIVATE.title} ${AT} Docker Desktop is running.`,
  everything,
];
const SERVICE_LINES = [
  service("orchestrator", { ts: AT, level: "ERROR", logger: "orchestrator.studio_shoot", message: `timeout ${everything}`, exc: TRACE, status: 503, method: "POST", request_id: "6f1f7a52-6d0e-4b0e-9d54-1f0e8f9f1a11" }),
  service("api-gateway", { ts: AT, level: "ERROR", logger: "api_gateway", message: "timeout", request_id: "k7f3-92qd-4m8x" }),
  service("api-gateway", Object.fromEntries(["ts", "level", "logger", "service", "trace_id", "message", "exc", "status", "method", "request_id", "title", "prompt"].map((name) => [name, everything]))),
  service("api-gateway", { ts: AT, level: PRIVATE.title, logger: `orchestrator.${PRIVATE.title}`, message: everything, status: PRIVATE.token, method: PRIVATE.title, request_id: PRIVATE.token, [PRIVATE.title]: 1 }),
  service(PRIVATE.titleAsName, { ts: AT, level: "ERROR", logger: "orchestrator", message: "x" }),
  `postgres-1  | 2026-12-26 10:00:01.123 UTC [1] FATAL:  password authentication failed for user "${PRIVATE.user}"`,
  `redis-1  | 1:M 26 Dec 2026 10:00:00.000 # Out Of Memory allocating ${everything}`,
  `pgbouncer-1  | ${everything}`,
  everything,
];

const services = {
  docker: "running",
  services: [
    { service: "redis", label: PRIVATE.title, state: "stopped", detail: everything },
    { service: PRIVATE.titleAsName, label: everything, state: "running", detail: null },
    { service: "postgres", label: "x", state: PRIVATE.title, detail: null },
  ],
} as unknown as ServiceStates;
const health = {
  checked_at: planted(AT),
  items: [
    { id: "service:redis", state: "critical", since: AT },
    { id: `service:${PRIVATE.title}`, state: "critical", since: everything },
    { id: `job:${PRIVATE.title}`, state: "warning", since: AT },
    { id: `spend:${PRIVATE.titleAsName}`, state: "warning", since: null },
    { id: "disk", state: "ok", since: null },
    { id: everything, state: "ok", since: null },
  ].map((item) => ({ ...item, area: everything, title: everything, detail: everything, fix: everything })),
} as unknown as HealthAnswer;

/** The backend's report, with something private in every place, also in the names. */
const backend = {
  name: everything, created_at: everything, system: everything, python: "3.14.2", environment: "desktop",
  settings: { OPENAI_BASE_URL: everything, [PRIVATE.title]: everything },
  settings_problems: [everything], problems: [everything],
  database: {
    pool: { initialized: true, pool_size: 4, pool_available: everything, [PRIVATE.title]: 1 },
    latest_migration_version: "028", migration_count: 28, table_counts: { [PRIVATE.titleAsName]: 3 },
  },
  providers: {
    providers: {
      gemini: { call_count: 5, error_count: 1, avg_latency_ms: 812.4, circuit_state: "closed", models: { [PRIVATE.title]: 5 } },
      openai: { call_count: everything, circuit_state: everything },
      [PRIVATE.title]: { call_count: 1 },
    },
  },
};
const settings: Record<string, string> = {
  ENVIRONMENT: "desktop",
  ANTHROPIC_API_KEY: PRIVATE.key,
  POSTGRES_PASSWORD: PRIVATE.password,
  REDIS_URL: `rediss://:${PRIVATE.password}@redis:6380/0`,
  MISSION_OUTPUT_HOST_ROOT: `${FOLDER}\\output`,
  OPENAI_BASE_URL: `https://${PRIVATE.email}/v1`,
  GEMINI_MODEL: PRIVATE.title,
  STUDIO_COMPARE_TAKES: PRIVATE.token,
  STUDIO_RATES_JSON: PRIVATE.script,
  STUDIO_TRASH_DAYS: "12",
  STUDIO_THE_LANTERN_KEEPER: everything,
  STUDIO_MONTLY_CAP_USD: PRIVATE.password,
  [PRIVATE.title]: everything,
};
const crash = JSON.stringify({
  crash_kind: "uncaughtException", generated_at: AT, app_version: "2.4.0", error_name: "TypeError",
  error_message: `ENOENT ${everything}`, errorDescription: everything, reason: everything, exitCode: 5, [PRIVATE.title]: 1,
  stack: [`TypeError: ${everything}`, `    at lanternKeeper (${FOLDER}\\resources\\app.asar\\main.js:12:5)`, `    at ${everything}`, `    at x (${PRIVATE.title}.js:1:1)`],
});

function sources(changes: Partial<SupportSources> = {}): SupportSources {
  return {
    versions: {
      app: "2.4.0", commit: "abcdef1234567890", electron: "45.8.2", chrome: planted("1.2.3"), node: "26.1.0",
      system: "win32", system_version: "10.0.26100", processor: everything, memory_gb: 15.87654, free_disk_gb: everything, [PRIVATE.title]: 1,
    },
    gateway: async () => ({ version: "2.4.0", build: everything, [PRIVATE.title]: everything }),
    dockerVersion: async () => "29.1.3",
    services: async () => services,
    health: async () => health,
    backend: async () => backend,
    settings: () => settings,
    appLog: () => APP_LINES,
    consoleLog: () => [`${AT} Error: connect ECONNREFUSED ${everything}`, `${AT} ${PRIVATE.script}`],
    serviceLogs: async () => SERVICE_LINES,
    crash: () => crash,
    daysOfCertificates: () => 800,
    ...changes,
  };
}

let folder = "";
beforeEach(() => { folder = fs.mkdtempSync(path.join(os.tmpdir(), "support-")); });
afterEach(() => fs.rmSync(folder, { recursive: true, force: true }));

async function open(from: SupportSources, options = {}) {
  const made = await makeSupportFile(from, folder, { now: new Date(AT), ...options });
  const bytes = fs.readFileSync(made.path);
  return { made, files: await unzipTexts(bytes), bytes };
}

describe("the support file", () => {
  it("holds nothing private, whatever was planted in its sources", async () => {
    const { files, bytes, made } = await open(sources());
    const text = Object.entries(files).flat().join("\n").toLowerCase();
    expect(TRACES.filter((trace) => text.includes(trace.toLowerCase()))).toEqual([]);
    expect(TRACES.filter((trace) => bytes.includes(trace))).toEqual([]);
    expect(path.basename(made.path)).toBe("theStudio support 2026-12-26 10-00-00.zip");
    expect(fs.readdirSync(folder)).toHaveLength(1);
  });

  it("still says what a helper needs", async () => {
    const { files, made } = await open(sources());
    const read = (name: string) => JSON.parse(files[name]) as Record<string, unknown>;
    expect(read("versions.json")).toMatchObject({
      app: "2.4.0", electron: "45.8.2", chrome: null, system_version: "10.0.26100", memory_gb: 15.877,
      services: { version: "2.4.0", commit: null }, docker: "29.1.3", certificate_days_left: 800,
    });
    expect(read("services.json")).toEqual({
      docker: "running", services: [{ service: "redis", state: "stopped" }, { service: "postgres", state: null }],
    });
    expect((read("health.json").items as { item: string }[]).map(({ item }) => item)).toEqual([
      "service redis", "service with another name", "job 1", "spend 1", "disk", "something else",
    ]);
    expect(read("settings.json")).toMatchObject({
      environment: "desktop",
      settings: { ANTHROPIC_API_KEY: "set", GEMINI_MODEL: "set", STUDIO_TRASH_DAYS: "12", STUDIO_COMPARE_TAKES: "a value that can't be used" },
    });
    const problems = (read("settings.json").problems as string[]).join("\n");
    expect(problems).toContain("STUDIO_COMPARE_TAKES: it must be one of off, sample, all");
    expect(problems).toContain("a name theStudio does not know: perhaps STUDIO_MONTHLY_CAP_USD was meant");
    expect(read("studio.json")).toMatchObject({
      python: "3.14.2", database: { migration: "028", pool_size: 4, pool_available: null },
      providers: [{ provider: "gemini", calls: 5, errors: 1, circuit: "closed" }, { provider: "openai", calls: null }],
    });
    expect(read("last-crash.json")).toMatchObject({
      kind: "uncaughtException", error: "TypeError", phrases: "enoent", exit_code: 5, where: ["main.js:12:5"],
    });
    expect(files["app-log.txt"]).toContain("present: thestudio-orchestrator:latest 2.4.0 (abcdef123456)");
    expect(files["app-log.txt"]).toContain("enospc; no space left on device");
    expect(files["app-log.txt"]).toContain("new settings with their default: STUDIO_TRASH_DAYS, a name theStudio does not know");
    expect(files["app-log.txt"]).toContain("Container thestudio-app-redis-1  Started");
    expect(files["app-log.txt"]).toMatch(/\(\d other lines were left out/);
    expect(files["service-logs.txt"]).toContain(
      `orchestrator: ${AT} ERROR orchestrator.studio_shoot POST 503 ValueError < orchestrator/studio_shoot.py:88 timeout reference 6f1f7a52-6d0e-4b0e-9d54-1f0e8f9f1a11`,
    );
    // The number that every error on screen shows.
    expect(files["service-logs.txt"]).toContain("reference k7f3-92qd-4m8x");
    expect(files["service-logs.txt"]).toContain("postgres: 2026-12-26T10:00:01.123Z fatal; password authentication failed");
    expect(files["READ ME.txt"]).toContain("theStudio sends it nowhere");
    expect(made.contents.map(({ name }) => name).every((name) => files["READ ME.txt"].includes(name))).toBe(true);
    expect(made.contents.every(({ missing }) => missing === null)).toBe(true);
  });

  it("is made with the backend and Docker away, and says what is not in it", async () => {
    const away = async () => { throw new Error(everything); };
    const { files, made } = await open(
      sources({
        gateway: away, dockerVersion: away, services: async () => null, health: away, backend: () => new Promise(() => undefined),
        serviceLogs: async () => null, crash: () => null,
      }),
      { patience: 100 },
    );
    expect(Object.keys(files)).toEqual(["READ ME.txt", "versions.json", "settings.json", "last-crash.json", "app-log.txt"]);
    expect(made.contents.filter(({ missing }) => missing).map(({ name }) => name)).toEqual([
      "services.json", "health.json", "studio.json", "service-logs.txt",
    ]);
    expect(files["READ ME.txt"]).toContain("health.json: not in here. The studio's services did not answer.");
    expect(files["last-crash.json"]).toContain("The app has not crashed.");
    expect(files["READ ME.txt"]).not.toContain(PRIVATE.title);
  });

  it("is not made at all when one of the studio's passwords is in it after all", async () => {
    await expect(open(sources(), { holdsSecret: (text: string) => text.includes("abcdef123456") })).rejects.toThrow("was not made");
    expect(fs.readdirSync(folder)).toEqual([]);
  });

  it("copes with a crash report that is no JSON", async () => {
    const { files } = await open(sources({ crash: () => everything }));
    expect(files["last-crash.json"]).toContain("could not be read");
  });
});

describe("the lines that may be told", () => {
  it("needs all of a line to be known", () => {
    expect(safeOwnLine(`${AT} backend ready`)).toBe(`${AT} backend ready`);
    expect(safeOwnLine(`${AT} backend ready for ${PRIVATE.title}`)).toBeNull();
    expect(safeOwnLine("backend ready")).toBeNull();
    expect(safeOwnLine(`${AT} embedded server exited unexpectedly with code 1`)).toContain("code 1");
  });

  it("leaves out quiet lines of the services and knows times in both forms", () => {
    expect(safeServiceLine(service("dashboard", { ts: AT, level: "INFO", logger: "dashboard" }))).toBeNull();
    expect(safeServiceLine(service("dashboard", { level: "ERROR", logger: "dashboard" }))).toBeNull();
    expect(safeServiceLine('redis-1  | "error"')).toBe("redis: error");
    expect(safeTime("2026-12-26T10:00:00,123456+0000")).toBe("2026-12-26T10:00:00.123Z");
    expect(safeTime(`${AT} x`)).toBeNull();
    expect(safeTime(5)).toBeNull();
  });
});
