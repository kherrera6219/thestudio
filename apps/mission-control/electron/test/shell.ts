/**
 * A stand-in for Electron, Docker and the network, to run main.ts in a test.
 *
 * `launch()` starts a fresh copy of the main process. The files it writes are real, in a
 * temporary folder; windows, dialogs, processes and web requests are recorded instead.
 */
import { EventEmitter } from "events";
import fs from "fs";
import os from "os";
import path from "path";

import { vi } from "vitest";

import { createHash } from "crypto";
import type { RunOptions, RunResult } from "../run-command";
import type { ServiceStates } from "../health-source";
import type { TrayActions } from "../tray";

export const VERSION = "2.4.0";
export const COMMIT = "abcdef1234567890";
/** The gateway's answer of a studio from this build. */
export const SAME_BUILD = { version: VERSION, build: "unknown" };

type Dialog = { title: string; message?: string; detail?: string; buttons?: string[] };
export type Options = {
  packaged?: boolean;
  platform?: NodeJS.Platform;
  env?: Record<string, string>;
  hidden?: boolean;
  /** The answer of /readyz; null while the services are down. */
  gateway?: () => unknown;
  /** The services run, but their database is away: /readyz answers 503. */
  waiting?: () => boolean;
  /** The answer of /v1/operations/agents. */
  agents?: unknown;
  /** The items of /v1/operations/health; without them it does not answer. */
  health?: () => unknown[];
  /** What Docker says about the containers. */
  services?: () => ServiceStates | null;
  docker?: (args: string[]) => Partial<RunResult> | undefined;
  /** Lines that `docker pull` prints. */
  pullLines?: string[];
  /** Which button the person presses in each window, by title. */
  answer?: (dialog: Dialog) => number;
  /** backend.env as an earlier start left it. */
  configured?: string;
  secondCopy?: boolean;
  /** Writes files of an earlier start to the app's data folder. */
  before?: (data: string) => void;
  /** The app is a release with this list of images (image-manifest.ts). */
  manifest?: object;
  /** Its list was changed after the app was built. */
  damaged?: boolean;
};

export class FakeWindow extends EventEmitter {
  static all: FakeWindow[] = [];
  static getAllWindows = () => FakeWindow.all;
  visible: boolean;
  minimized = false;
  maximized = false;
  gone = false;
  url = "";
  sent: unknown[][] = [];
  loads: string[] = [];
  loading = false;
  webContents = Object.assign(new EventEmitter(), {
    send: (...message: unknown[]) => this.sent.push(message),
    openDevTools: () => undefined,
    getURL: () => this.url,
    isLoading: () => this.loading,
  });

  constructor(public options: { show?: boolean; webPreferences: Record<string, unknown> }) {
    super();
    this.visible = options.show !== false;
    FakeWindow.all.push(this);
  }
  loadURL(url: string) {
    this.url = url;
    this.loads.push(url);
    return Promise.resolve();
  }
  loadFile(file: string) {
    return this.loadURL(path.basename(file));
  }
  show() { this.visible = true; }
  hide() { this.visible = false; }
  focus() { this.emit("focus"); }
  minimize() { this.minimized = true; }
  restore() { this.minimized = false; }
  isMinimized() { return this.minimized; }
  maximize() { this.maximized = true; this.emit("maximize"); }
  unmaximize() { this.maximized = false; this.emit("unmaximize"); }
  isMaximized() { return this.maximized; }
  isDestroyed() { return this.gone; }
  close() {
    let stopped = false;
    this.emit("close", { preventDefault: () => { stopped = true; } });
    if (stopped) return;
    this.gone = true;
    FakeWindow.all = FakeWindow.all.filter((window) => window !== this);
    this.emit("closed");
  }
}

/** What the database says before and after an update (upgrade.ts). */
function databaseAnswer(args: string[]): Partial<RunResult> {
  const asked = args.at(-1) ?? "";
  if (asked.includes("FROM pg_database ")) return { output: "~ulr" };
  if (asked.includes("pg_database_size")) return { output: "~1000" };
  if (asked.includes("df -Pk")) return { output: "~99999999" };
  return {};
}

const folders: string[] = [];
const processListeners = { uncaughtException: [] as unknown[], unhandledRejection: [] as unknown[] };
const originalPlatform = process.platform;
const originalArgv = process.argv;

export async function launch(options: Options = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "desktop-shell-"));
  folders.push(root);
  const resources = path.join(root, "resources");
  const appPath = path.join(resources, "app");
  const server = path.join(appPath, ".next", "standalone", "server.js");
  const paths: Record<string, string> = {};
  for (const name of ["appData", "downloads", "documents", "temp", "videos"]) {
    paths[name] = path.join(root, name);
    fs.mkdirSync(paths[name], { recursive: true });
  }
  fs.mkdirSync(path.join(resources, "deploy"), { recursive: true });
  fs.mkdirSync(path.dirname(server), { recursive: true });
  fs.writeFileSync(server, "");
  fs.copyFileSync(path.join(__dirname, "..", "..", "..", "..", ".env.example"), path.join(resources, ".env.example"));
  const buildInfo = path.join(__dirname, "..", "build-info.json");
  if (options.manifest) {
    const list = JSON.stringify(options.manifest);
    fs.writeFileSync(path.join(resources, "deploy", "image-manifest.json"), options.damaged ? `${list} ` : list);
    const manifest = createHash("sha256").update(list).digest("hex");
    const read = fs.readFileSync.bind(fs);
    vi.spyOn(fs, "readFileSync").mockImplementation(((file: fs.PathOrFileDescriptor, how: BufferEncoding) =>
      file === buildInfo ? JSON.stringify({ commit: COMMIT, manifest }) : read(file, how)) as typeof fs.readFileSync);
  }
  const data = path.join(paths.appData, "theStudio Console");
  options.before?.(data);
  if (options.configured !== undefined) {
    fs.mkdirSync(data, { recursive: true });
    fs.writeFileSync(path.join(data, "backend.env"), options.configured);
  }

  options.before?.(data);

  Object.defineProperty(process, "platform", { value: options.platform ?? "win32", configurable: true });
  Object.defineProperty(process, "resourcesPath", { value: resources, configurable: true });
  process.argv = ["app", ...(options.hidden ? ["--hidden"] : [])];
  for (const [name, value] of Object.entries(options.env ?? {})) vi.stubEnv(name, value);
  for (const name of ["uncaughtException", "unhandledRejection"] as const) {
    processListeners[name] = process.listeners(name as "uncaughtException");
  }

  FakeWindow.all = [];
  const dialogs: Dialog[] = [];
  const dockerCalls: string[][] = [];
  const invokable = new Map<string, (event: unknown, ...args: unknown[]) => unknown>();
  const ipcMain = Object.assign(new EventEmitter(), {
    handle: (channel: string, handler: (event: unknown, ...args: unknown[]) => unknown) => {
      invokable.set(channel, handler);
    },
  });
  const permissions: {
    request?: (contents: unknown, permission: string, callback: (allowed: boolean) => void) => void;
    check?: (contents: unknown, permission: string, origin: string) => boolean;
    header?: (details: unknown, callback: (answer: { requestHeaders: Record<string, string> }) => void) => void;
  } = {};
  const login = { openAtLogin: false };
  const app = Object.assign(new EventEmitter(), {
    isPackaged: options.packaged ?? false,
    setName: vi.fn(),
    setAppUserModelId: vi.fn(),
    setPath: (name: string, value: string) => { paths[name] = value; },
    getPath: (name: string) => paths[name],
    getAppPath: () => appPath,
    getVersion: () => VERSION,
    requestSingleInstanceLock: () => !options.secondCopy,
    whenReady: () => Promise.resolve(),
    quit: vi.fn(() => { app.emit("before-quit"); }),
    exit: vi.fn(),
    relaunch: vi.fn(),
    getLoginItemSettings: () => login,
    setLoginItemSettings: vi.fn((next: { openAtLogin: boolean }) => { login.openAtLogin = next.openAtLogin; }),
  });
  const shell = {
    openExternal: vi.fn(async () => undefined),
    openPath: vi.fn<(path: string) => Promise<string>>(async () => ""),
  };
  const dialog = {
    showMessageBox: vi.fn(async (...args: unknown[]) => {
      const shown = args.at(-1) as Dialog;
      dialogs.push(shown);
      return { response: options.answer?.(shown) ?? 0 };
    }),
    showErrorBox: vi.fn(),
    showOpenDialog: vi.fn<(...args: unknown[]) => Promise<{ canceled: boolean; filePaths: string[] }>>(async () => ({ canceled: false, filePaths: ["/picked"] })),
    showSaveDialog: vi.fn<(...args: unknown[]) => Promise<{ canceled: boolean; filePath: string }>>(async () => ({ canceled: true, filePath: "" })),
  };
  const videoAnswer = vi.fn<(url: string) => Promise<Response>>(async () => new Response("frames", { headers: { "content-type": "video/mp4" } }));
  const notices: { title: string; body: string; click: () => void }[] = [];
  const trayState = { health: "starting", busy: null as string | null, destroyed: false };
  let actions: TrayActions | undefined;

  vi.resetModules();
  vi.doMock("electron", () => ({
    app,
    BrowserWindow: FakeWindow,
    dialog,
    ipcMain,
    shell,
    Notification: class {
      static isSupported = () => true;
      private click: () => void = () => undefined;
      constructor(private notice: { title: string; body: string }) {}
      on(_event: "click", listener: () => void) { this.click = listener; }
      show() { notices.push({ ...this.notice, click: this.click }); }
    },
    safeStorage: {
      isEncryptionAvailable: () => true,
      encryptString: (text: string) => Buffer.from(`locked:${text}`),
      decryptString: (locked: Buffer) => locked.toString().replace("locked:", ""),
    },
    session: {
      defaultSession: {
        fetch: videoAnswer,
        webRequest: { onBeforeSendHeaders: (_filter: unknown, handler: typeof permissions.header) => { permissions.header = handler; } },
        setPermissionRequestHandler: (handler: typeof permissions.request) => { permissions.request = handler; },
        setPermissionCheckHandler: (handler: typeof permissions.check) => { permissions.check = handler; },
      },
    },
  }));
  vi.doMock("../tray", () => ({
    setupTray: (given: TrayActions) => {
      actions = given;
      return {
        setHealth: (health: string) => { trayState.health = health; },
        setBusy: (busy: string | null) => { trayState.busy = busy; },
        isBusy: () => trayState.busy !== null,
        refresh: () => undefined,
        destroy: () => { trayState.destroyed = true; },
      };
    },
  }));

  const { services } = options;
  if (services) {
    vi.doMock("../service-health", async (original) => ({ ...(await original<object>()), readServiceStates: async () => services() }));
  } else vi.doUnmock("../service-health");

  let started = false;
  vi.doMock("../run-command", () => ({
    runCommand: async (_command: string, args: string[], run: RunOptions = {}): Promise<RunResult> => {
      dockerCalls.push(args);
      if (args[0] === "pull") options.pullLines?.forEach((line) => run.onLine?.(line));
      if (args.includes("up")) started = true;
      const missingImage = args[1] === "inspect" ? { code: 1 } : {};
      return { code: 0, output: "", missing: false, timedOut: false, ...missingImage, ...databaseAnswer(args), ...options.docker?.(args) };
    },
  }));

  const servers: (EventEmitter & { killed: boolean; env: Record<string, string> })[] = [];
  vi.doMock("child_process", () => ({
    execSync: vi.fn(),
    spawn: (_program: string, _args: string[], given: { env: Record<string, string> }) => {
      const child = Object.assign(new EventEmitter(), {
        stdout: new EventEmitter(),
        stderr: new EventEmitter(),
        killed: false,
        env: given.env,
        kill: () => { child.killed = true; },
      });
      servers.push(child);
      return child;
    },
  }));
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.endsWith("/readyz")) {
      const answer = options.gateway ? options.gateway() : started ? SAME_BUILD : null;
      if (answer === null) throw new Error("connection refused");
      if (options.waiting?.()) return Response.json({ detail: { ready: false, ...(answer as object) } }, { status: 503 });
      return Response.json(answer);
    }
    if (url.endsWith("/v1/operations/agents")) {
      return options.agents ? Response.json(options.agents) : new Response("", { status: 503 });
    }
    if (url.endsWith("/v1/operations/health")) {
      return options.health ? Response.json({ checked_at: "", items: options.health() }) : new Response("", { status: 503 });
    }
    if (url.includes("/v1/maintenance/")) return new Response("", { status: 503 });
    return new Response("console");
  });
  vi.spyOn(console, "log").mockImplementation(() => undefined);
  vi.spyOn(console, "error").mockImplementation(() => undefined);

  await import("../main");

  const consoleWindow = () => FakeWindow.all.find((window) => window.options.webPreferences.preload?.toString().endsWith(`${path.sep}preload.js`));
  const windowShowing = (page: string) => FakeWindow.all.find((window) => window.url === page);
  /** Asks the desktop app something, as the page at `from` would. */
  const event = (from?: string) => ({ senderFrame: { url: from ?? `${consoleWindow()?.url}/settings` } });
  return {
    app, shell, dialog, dialogs, dockerCalls, servers, permissions, notices, trayState, videoAnswer, data, paths, ipcMain, login,
    consoleWindow,
    statusWindow: () => windowShowing("starting.html"),
    wizard: () => windowShowing("setup-wizard.html"),
    tray: () => {
      if (!actions) throw new Error("there is no tray");
      return actions;
    },
    send: (channel: string, from?: string) => ipcMain.emit(channel, event(from)),
    invoke: async (channel: string, argument?: unknown, from?: string) => {
      const handler = invokable.get(channel);
      if (!handler) throw new Error(`nothing answers ${channel}`);
      return handler(event(from), argument);
    },
    envFile: () => fs.readFileSync(path.join(data, "backend.env"), "utf-8"),
    log: (name = "factory") => fs.readFileSync(path.join(data, "Logs", `${name}.log`), "utf-8"),
    crash: () => JSON.parse(fs.readFileSync(path.join(data, "Diagnostics", "crash-report.json"), "utf-8")) as Record<string, unknown>,
  };
}

/** Undoes what `launch()` changed in this process. */
export function shutDown(): void {
  for (const name of ["uncaughtException", "unhandledRejection"] as const) {
    for (const listener of process.listeners(name as "uncaughtException")) {
      if (!processListeners[name].includes(listener)) process.off(name, listener);
    }
  }
  Object.defineProperty(process, "platform", { value: originalPlatform, configurable: true });
  process.argv = originalArgv;
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  vi.doUnmock("electron");
  for (const folder of folders.splice(0)) fs.rmSync(folder, { recursive: true, force: true });
}
