import { spawn, type ChildProcess } from "child_process";
import { randomBytes } from "crypto";
import fs from "fs";
import { createServer } from "net";
import os from "os";
import path from "path";
import { app, BrowserWindow, dialog, ipcMain, Notification, safeStorage, session, shell } from "electron";
import { setupTray, type TrayController } from "./tray";
import { installCrashHandlers, lastCrashReport, recordProcessIncident } from "./diagnostics";
import { LineSplitter, RotatingLog, tidyLogs } from "./app-log";
import { healthAnswer, type HealthAnswer, type HealthItem } from "./health-source";
import { Notifier } from "./notifier";
import { Masker, secretValues } from "./redact";
import { makeSupportFile } from "./support-file";
import { TlsRenewal, daysLeft } from "./tls-renewal";
import { BackupMirror } from "./backup-mirror";
import { IPC_CHANNELS, UPDATE_ACTIONS, type SecondCopyAction, type UpdateAction, type VideoFileResult } from "../app/lib/electron-bridge";
import { isConsolePage, isWebLink } from "./links";
import { desktopC2paMount } from "./c2pa-certs";
import { ManifestProblem, exactRef, manifestOverlay, readManifest, type ImageManifest } from "./image-manifest";
import { desktopTlsMounts, tlsRoot } from "./tls-certs";
import { runCommand, type RunOptions, type RunResult } from "./run-command";
import { composeSecrets, protectSecrets, readBackendEnv, type SecretCipher } from "./secrets";
import { readDrive, readServiceStates } from "./service-health";
import { replaceKnownPasswords } from "./service-passwords";
import { upgradeSettings } from "./settings-upgrade";
import { Updater } from "./updater";
import updateKeys from "./update-keys.json";
import { Upgrade, outcomeWords } from "./upgrade";
import { sentence, settingProblems } from "../app/lib/settings-check";
import { clearPlaybackCopies, exportSource, playbackCopy, saveExport, saveVideo, videoSource } from "./video-files";
import { generateEnvFile, releaseModelDefaults, upsertEnvValues, type LlmProviderKeys } from "./env-generator";
import {
  SETUP_WIZARD_CHANNELS,
  STARTING_WINDOW_ACTIONS,
  STARTING_WINDOW_CHANNEL,
} from "./wizard-ipc-channels";
import {
  STARTUP_STEPS,
  imageTagForVersion,
  imagesToPull,
  overallProgress,
  standaloneServerCandidates,
  embeddedServerEnv,
  gatewayBaseUrl,
  parseEnvText,
  composeBase,
  stackCommands,
  localImageCandidates,
  parsePullProgress,
  formatBytes,
  formatThroughput,
  type StackPaths,
  type StartupStepId,
} from "./factory-stack";
import {
  IMAGE_INSPECT_FORMAT,
  LOCAL_IMAGES_SWITCH,
  chooseImage,
  describeBuild,
  gatewayBuild,
  makeBuild,
  parseImage,
  shouldReplaceStack,
  studioWork,
  localImagesForced,
  type Build,
  type LocalImage,
  type StudioWork,
} from "./stack-version";
import type { StatusUpdate } from "./starting-preload";

/**
 * Product name, and therefore the user-data folder. Electron otherwise names
 * the folder after package.json "name" (mission-control), which is not where
 * the docs point operators for logs, nor where the uninstaller's "Remove
 * everything" deletes app data ($APPDATA\${PRODUCT_NAME} in installer.nsh).
 * Must run before anything calls app.getPath("userData").
 */
export const PRODUCT_NAME = "theStudio Console";
app.setName(PRODUCT_NAME);
app.setPath("userData", path.join(app.getPath("appData"), PRODUCT_NAME));

// ── Logging ─────────────────────────────────────────────────────────────────
const LOGS_DIR = path.join(app.getPath("userData"), "Logs");
const masker = new Masker();
const mask = (text: string) => masker.mask(text);
const appLog = new RotatingLog({ dir: LOGS_DIR, name: "factory", mask });
/** What the console's own server prints. A busy one must not push the app's lines out. */
const consoleLog = new RotatingLog({ dir: LOGS_DIR, name: "console-server", mask });

function logLine(line: string): void {
  console.log(appLog.write(line));
}

function openLogs(): void {
  fs.mkdirSync(LOGS_DIR, { recursive: true });
  void shell.openPath(LOGS_DIR);
}

// A8 — install application-boundary crash handlers before anything else can throw.
installCrashHandlers({ mask, log: logLine });

const isDev = process.env.ELECTRON_DEV === "1";
const isE2E = process.env.ELECTRON_E2E === "1";
/** Launched by "Start with Windows": come up in the tray, no window. */
const startHidden = process.argv.includes("--hidden");
const NEXT_DEV_PORT = 3200; // Match next dev --port in package.json
const GATEWAY_READYZ_URL =
  process.env.MISSION_CONTROL_GATEWAY_READYZ_URL?.trim() || "http://localhost:8200/readyz";
// A first start downloads ~15 images; give services this long to turn healthy
// once they are running before offering the manual retry/quit dialog.
const BACKEND_STARTUP_TIMEOUT_MS = 20 * 60 * 1000;
const HEALTH_POLL_MS = 15_000;
const SECOND_COPY_POLL_MS = 60_000;
/** The updater itself looks for a new version once a day at most. */
const UPDATE_POLL_MS = 10 * 60_000;
/** A missing second copy is brought up once a week, not every day. */
const REMIND_MS = 7 * 24 * 60 * 60_000;
/**
 * Registry value name for "Start with Windows". Must match the value the NSIS
 * finish page writes (build/installer.nsh) and the appId electron-builder uses
 * as the AppUserModelID, so the app and the installer see one setting.
 */
const AUTOSTART_NAME = "com.thestudio.console";
const NOTICE_POLL_MS = 60_000;
const CERTIFICATE_FIRST_MS = 5 * 60_000;
const CERTIFICATE_POLL_MS = 60 * 60_000;
const DOCKER_DESKTOP_URL = "https://docs.docker.com/desktop/setup/install/windows-install/";

let mainWindow: BrowserWindow | null = null;
/** Where the console is served; videos are fetched through its gateway proxy. */
let consoleUrl = "";
let statusWindow: BrowserWindow | null = null;
let embeddedServerProcess: ChildProcess | null = null;
let tray: TrayController | null = null;
let isQuitting = false;
/** Until the first start is over, the console has no backend settings to run with. */
let startingUp = true;
/** Encrypts with the Windows account (DPAPI). Elsewhere the keys stay in backend.env. */
const secretCipher: SecretCipher = {
  isAvailable: () => process.platform === "win32" && safeStorage.isEncryptionAvailable(),
  encrypt: (text) => safeStorage.encryptString(text),
  decrypt: (data) => safeStorage.decryptString(data),
};

// Windows shows notifications only for an app that says who it is; the shortcuts that the
// installer makes carry the same name.
app.setAppUserModelId(AUTOSTART_NAME);

// Security: a window only ever shows the app's own pages. This covers every window,
// also the ones a page opens itself.
app.on("web-contents-created", (_event, contents) => {
  const openOutside = (url: string) => {
    if (!isE2E && isWebLink(url)) void shell.openExternal(url);
  };
  contents.setWindowOpenHandler(({ url }) => {
    if (isConsolePage(url, consoleUrl)) return { action: "allow" };
    openOutside(url);
    return { action: "deny" };
  });
  const keepInside = (event: Electron.Event, url: string) => {
    if (isConsolePage(url, consoleUrl)) return;
    event.preventDefault();
    openOutside(url);
  };
  contents.on("will-navigate", keepInside);
  contents.on("will-redirect", keepInside);
});
let trayHintShown = false;
/** The person stopped the studio in the tray: that is no trouble to tell them about. */
let stoppedOnPurpose = false;
let lastStatus: StatusUpdate = {};

// Second launch (desktop shortcut while already in the tray): surface the
// running instance instead of starting a second copy of everything.
if (!isE2E && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => showMainWindow());
  // Only the instance that stays may move or shorten the logs.
  tidyLogs(LOGS_DIR, mask);
  logLine(`${PRODUCT_NAME} ${app.getVersion()} started`);
}

// ── Embedded standalone Next.js server (packaged/production only) ──────────
// Electron previously loaded a static export (`out/index.html`), which
// physically cannot serve any of this app's app/api/* routes (vault, session,
// gateway proxy, repo import, etc.) -- see
// docs/FULL_APP_REMEDIATION_PLAN_2026-07-05.md §7.1. This spawns the same
// `output: "standalone"` Next.js server the build produces (see
// scripts/build-electron.mjs) as a child process on a free local port and
// loads that instead.

function findFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.unref();
    probe.on("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      if (address && typeof address === "object") {
        const { port } = address;
        probe.close(() => resolve(port));
      } else {
        probe.close(() => reject(new Error("Unable to determine a free port")));
      }
    });
  });
}

function canListenOn(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const probe = createServer();
    probe.unref();
    probe.once("error", () => resolve(false));
    probe.listen(port, "127.0.0.1", () => probe.close(() => resolve(true)));
  });
}

const DEFAULT_EMBEDDED_PORT = 47731;

/**
 * A port that stays the same across launches. The page's origin includes the
 * port, so a fresh random port each launch wiped everything the UI keeps in
 * browser storage (chat history, tour dismissal, accepted deliveries). Reuse
 * the last port, then a fixed default, and only fall back to a random one --
 * remembering it -- when both are taken.
 */
async function stableEmbeddedPort(): Promise<number> {
  const portFile = path.join(app.getPath("userData"), "embedded-port.json");
  let stored: number | null = null;
  try {
    const parsed = JSON.parse(fs.readFileSync(portFile, "utf-8")) as { port?: unknown };
    if (typeof parsed.port === "number" && parsed.port > 1024 && parsed.port < 65536) stored = parsed.port;
  } catch {
    // first launch or unreadable file: use the default
  }
  for (const candidate of [stored, DEFAULT_EMBEDDED_PORT]) {
    if (candidate !== null && (await canListenOn(candidate))) {
      if (candidate !== stored) fs.writeFileSync(portFile, JSON.stringify({ port: candidate }));
      return candidate;
    }
  }
  const port = await findFreePort();
  fs.writeFileSync(portFile, JSON.stringify({ port }));
  return port;
}

function standaloneServerPath(): string {
  const candidates = standaloneServerCandidates(app.getAppPath(), process.cwd());
  return candidates.find((candidate) => fs.existsSync(candidate)) ?? candidates[0];
}

async function waitForServerReady(url: string, timeoutMs = 20_000): Promise<boolean> {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const response = await fetch(url);
      if (response.status < 500) {
        return true;
      }
    } catch {
      // Not accepting connections yet -- retry until the timeout.
    }
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  return false;
}

async function startEmbeddedServer(): Promise<string> {
  const serverPath = standaloneServerPath();
  if (!fs.existsSync(serverPath)) {
    throw new Error(
      `Embedded Next.js server not found at ${serverPath}. Run "npm run electron:build" first.`,
    );
  }

  const port = await stableEmbeddedPort();
  const desktopAuthToken = randomBytes(32).toString("hex");
  masker.learn([desktopAuthToken]);
  const url = `http://localhost:${port}`;
  session.defaultSession.webRequest.onBeforeSendHeaders(
    { urls: [`${url}/*`] },
    (details, callback) => {
      callback({
        requestHeaders: {
          ...details.requestHeaders,
          "X-Desktop-Auth": desktopAuthToken,
        },
      });
    },
  );
  embeddedServerProcess = spawn(process.execPath, [serverPath], {
    cwd: path.dirname(serverPath),
    env: {
      ...process.env,
      ...embeddedServerConfig(desktopAuthToken),
      MISSION_CONTROL_DESKTOP_TOKEN: desktopAuthToken,
      PORT: String(port),
      // "localhost", not "127.0.0.1" -- matches the setWindowOpenHandler /
      // will-navigate origin checks below, which only trust http://localhost.
      HOSTNAME: "localhost",
      NODE_ENV: "production",
      // Runs the packaged Electron binary as a plain Node.js process -- no
      // separate Node.js installation required on the user's machine.
      ELECTRON_RUN_AS_NODE: "1",
    },
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  for (const stream of [embeddedServerProcess.stdout, embeddedServerProcess.stderr]) {
    const lines = new LineSplitter((line) => consoleLog.write(line));
    stream?.on("data", (chunk: Buffer) => lines.push(chunk));
    stream?.on("end", () => lines.end());
  }
  const spawnFailure = new Promise<Error>((resolve) => {
    embeddedServerProcess?.once("error", (error) => {
      logLine(`embedded server failed to start: ${error.message}`);
      resolve(error);
    });
  });
  embeddedServerProcess.on("exit", (code) => {
    if (!isQuitting && code !== 0) {
      logLine(`embedded server exited unexpectedly with code ${code ?? "null"}`);
      recordProcessIncident("embedded-server-exit", { exitCode: code });
    } else {
      logLine(`embedded server exited with code ${code ?? "null"}`);
    }
    embeddedServerProcess = null;
  });

  const outcome = await Promise.race([
    waitForServerReady(url),
    spawnFailure,
  ]);
  if (outcome instanceof Error) {
    throw new Error(`theStudio Console's built-in server could not start (${outcome.message}).`);
  }
  if (!outcome) {
    throw new Error("Embedded Next.js server did not become ready in time.");
  }
  return url;
}

/** The installed stack's settings for the embedded server; {} when not configured. */
function embeddedServerConfig(desktopToken?: string): Record<string, string> {
  const envPath = path.join(app.getPath("userData"), "backend.env");
  if (!fs.existsSync(envPath)) return {};
  const vaultDir = path.join(app.getPath("userData"), "vault");
  fs.mkdirSync(vaultDir, { recursive: true });
  const backend = readBackendEnv(envPath, secretCipher);
  masker.learn(secretValues(backend));
  return embeddedServerEnv(
    backend,
    path.join(vaultDir, "vault.json"),
    desktopToken,
  );
}

function stopEmbeddedServer(): void {
  if (embeddedServerProcess && !embeddedServerProcess.killed) {
    embeddedServerProcess.kill();
    embeddedServerProcess = null;
  }
}

// ── Status / progress window ───────────────────────────────────────────────
function showStatusWindow(): void {
  if (statusWindow && !statusWindow.isDestroyed()) {
    statusWindow.show();
    statusWindow.focus();
    return;
  }
  statusWindow = new BrowserWindow({
    width: 560,
    height: 520,
    resizable: false,
    frame: false,
    title: "theStudio — Status",
    backgroundColor: "#0d1117",
    webPreferences: {
      preload: path.join(__dirname, "starting-preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  void statusWindow.loadFile(path.join(__dirname, "starting.html"));
  statusWindow.webContents.once("did-finish-load", () => {
    // Replay the latest state so a window reopened from the tray is current.
    statusWindow?.webContents.send(STARTING_WINDOW_CHANNEL, { ...lastStatus, steps: STARTUP_STEPS });
  });
  statusWindow.on("closed", () => {
    statusWindow = null;
  });
}

function hideStatusWindow(): void {
  if (statusWindow && !statusWindow.isDestroyed()) {
    statusWindow.close();
  }
  statusWindow = null;
}

function report(update: StatusUpdate): void {
  if (update.log) logLine(update.log);
  lastStatus = { ...lastStatus, ...update, log: undefined };
  statusWindow?.webContents.send(STARTING_WINDOW_CHANNEL, { ...update, steps: STARTUP_STEPS });
}

function stepReport(step: StartupStepId, detail: string, fraction = 0, log?: string): void {
  report({ step, detail, progress: overallProgress(step, fraction), log: log ?? detail, failed: false });
}

// ── Docker helpers ─────────────────────────────────────────────────────────
/** Long enough for a busy PC; a Docker that takes longer is stuck. */
const DOCKER_QUESTION_MS = 30_000;
/** Starting or stopping the containers. Downloads have no limit. */
const DOCKER_COMPOSE_MS = 15 * 60_000;

/** Runs `docker <args>`, streaming each output line to the status log. */
function runDocker(args: string[], options: Omit<RunOptions, "env"> = {}): Promise<RunResult> {
  const env = args[0] === "compose" ? composeSecrets(userDataEnvPath(), secretCipher) : {};
  return runCommand("docker", args, { ...options, env });
}

/** `docker compose` for the installed studio. Its output is logged only when it fails. */
async function compose(args: string[]): Promise<boolean> {
  const result = await runDocker([...composeBase(serviceUpgrade().stack()), ...args], { timeoutMs: DOCKER_COMPOSE_MS });
  if (result.code !== 0) logLine(`docker compose ${args[0]} failed: ${result.output.trim().slice(-500)}`);
  return result.code === 0;
}

function askDocker(args: string[]): Promise<RunResult> {
  return runDocker(args, { timeoutMs: DOCKER_QUESTION_MS });
}

type DockerState = "ready" | "not-running" | "missing";

async function dockerState(): Promise<DockerState> {
  const result = await askDocker(["version", "--format", "{{.Server.Version}}"]);
  if (result.code === 0) return "ready";
  return result.missing ? "missing" : "not-running";
}

/** Operator decision: check and guide -- never install third-party software silently. */
async function ensureDockerReady(): Promise<boolean> {
  for (;;) {
    stepReport("docker", "Checking Docker Desktop…");
    const state = await dockerState();
    if (state === "ready") {
      stepReport("docker", "Docker Desktop is running.", 1);
      return true;
    }
    const missing = state === "missing";
    report({
      step: "docker",
      failed: true,
      detail: missing ? "Docker Desktop is not installed." : "Docker Desktop is not running.",
      log: missing ? "docker CLI not found on PATH" : "docker daemon did not answer",
    });
    const { response } = await dialog.showMessageBox({
      type: "warning",
      title: "Docker Desktop required",
      message: missing
        ? "theStudio runs on Docker Desktop, which is not installed."
        : "Docker Desktop is installed but not running.",
      detail: missing
        ? "Install Docker Desktop (with the WSL 2 backend), start it, then click Retry. " +
          "theStudio never installs third-party software for you."
        : "Start Docker Desktop and wait until it says it is running, then click Retry.",
      buttons: missing ? ["Get Docker Desktop", "Retry", "Quit"] : ["Retry", "Quit"],
      defaultId: missing ? 0 : 0,
      cancelId: missing ? 2 : 1,
      noLink: true,
    });
    if (missing && response === 0) {
      void shell.openExternal(DOCKER_DESKTOP_URL);
      continue;
    }
    if ((missing && response === 2) || (!missing && response === 1)) {
      return false;
    }
  }
}

// ── Backend configuration ──────────────────────────────────────────────────
/** process.resourcesPath/deploy in the packaged app, or the repo's deploy/ unpackaged. */
function resourcesDeployDir(): string {
  const packaged = path.join(process.resourcesPath, "deploy");
  if (fs.existsSync(packaged)) {
    return packaged;
  }
  return path.join(app.getAppPath(), "..", "..", "deploy");
}

function userDataEnvPath(): string {
  return path.join(app.getPath("userData"), "backend.env");
}

/** The Compose files of this app. */
function stackPaths(): StackPaths {
  const imagesFile = imagesOverlayPath();
  return {
    deployDir: resourcesDeployDir(), envPath: userDataEnvPath(),
    ...(fs.existsSync(imagesFile) ? { imagesFile } : {}),
  };
}

/** Names each service's image by its fingerprint. Only there in a release. */
function imagesOverlayPath(): string {
  return path.join(app.getPath("userData"), "images.json");
}

function freeDiskBytes(): number {
  const disk = fs.statfsSync(app.getPath("userData"));
  return disk.bavail * disk.bsize;
}

/** Tells the person about a new version, and installs it when they want that (updater.ts). */
function createUpdater(): Updater {
  return new Updater({
    version: app.getVersion(),
    release: Boolean(buildInfo().manifest),
    dataDir: app.getPath("userData"),
    keys: updateKeys.keys,
    fetch: (url, init) => fetch(url, init),
    ask: async ({ yes, ...question }) => {
      const options = { type: "question" as const, ...question, buttons: ["Not now", yes], defaultId: 0, cancelId: 0, noLink: true };
      const { response } = mainWindow
        ? await dialog.showMessageBox(mainWindow, options) : await dialog.showMessageBox(options);
      return response === 1;
    },
    notify: (title, body) => {
      if (!Notification.isSupported()) return;
      const notice = new Notification({ title, body });
      notice.on("click", () => showMainWindow("/settings"));
      notice.show();
    },
    openPage: (url) => void shell.openExternal(url),
    isBusy: async () => (await currentWork()) !== "idle",
    // The installer closes nothing by force when the app is already on its way out.
    runInstaller: (file) => new Promise((resolve) => {
      const installer = spawn(file, ["--updated"], { detached: true, stdio: "ignore" });
      installer.once("error", (error) => resolve(error.message));
      installer.once("spawn", () => {
        installer.unref();
        resolve("");
        isQuitting = true;
        app.quit();
      });
    }),
    freeBytes: freeDiskBytes,
    log: logLine,
  });
}

/** Updates the services and goes back when that fails (upgrade.ts). */
function serviceUpgrade(): Upgrade {
  return new Upgrade({
    dataDir: app.getPath("userData"),
    envPath: userDataEnvPath(),
    build: appBuild(),
    stack: stackPaths,
    docker: runDocker,
    images: ensureImages,
    protectKeys: () => protectBackendKeys(userDataEnvPath(), path.join(resourcesDeployDir(), "..", ".env.example")),
    configure: async () => (await ensureBackendConfigured()) !== null,
    start: startFactoryStack,
    waitReady: waitUntilReady,
    isReady: isBackendReady,
    log: logLine,
    progress: (text) => report({ detail: text, log: text, failed: false }),
    freeBytes: freeDiskBytes,
    // electron-builder's installer keeps itself there after every install.
    ...(process.env.LOCALAPPDATA
      ? { installerFile: path.join(process.env.LOCALAPPDATA, "mission-control-updater", "installer.exe") }
      : {}),
  });
}

function imageTag(): string {
  return imageTagForVersion(app.getVersion());
}

/** What scripts/build-electron.mjs wrote beside this file: the git commit, and the sha256 of
 * the list of images when this is a release. */
function buildInfo(): { commit?: unknown; manifest?: unknown } {
  try {
    return JSON.parse(fs.readFileSync(path.join(__dirname, "build-info.json"), "utf-8")) as { commit?: unknown };
  } catch {
    return {}; // Built without it: the version alone decides.
  }
}

function appBuild(): Build {
  return makeBuild(app.getVersion(), buildInfo().commit);
}

/** The fingerprints of this release's images, or null for an app that was built from source. */
function releaseImages(): ImageManifest | null {
  const { manifest } = buildInfo();
  return readManifest(resourcesDeployDir(), typeof manifest === "string" ? manifest : "", appBuild());
}

/** The keys the person entered, or null when they closed the window: the app then quits. */
async function runFirstRunWizard(): Promise<LlmProviderKeys | null> {
  return new Promise((resolve) => {
    const wizardWindow = new BrowserWindow({
      width: 640,
      height: 680,
      resizable: false,
      frame: false,
      backgroundColor: "#0d1117",
      webPreferences: {
        preload: path.join(__dirname, "setup-preload.js"),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
      },
    });
    void wizardWindow.loadFile(path.join(__dirname, "setup-wizard.html"));

    let entered: LlmProviderKeys | null = null;
    const handleSubmit = (
      _event: unknown,
      keys: { gemini: string; openai: string; anthropic: string },
    ) => {
      entered = {
        gemini: keys.gemini || undefined,
        openai: keys.openai || undefined,
        anthropic: keys.anthropic || undefined,
      };
      wizardWindow.close();
    };
    const handleQuit = () => wizardWindow.close();
    // Every way out ends here, also Alt+F4 and a crashed window.
    wizardWindow.on("closed", () => {
      ipcMain.removeListener(SETUP_WIZARD_CHANNELS.SUBMIT, handleSubmit);
      ipcMain.removeListener(SETUP_WIZARD_CHANNELS.QUIT, handleQuit);
      resolve(entered);
    });
    ipcMain.on(SETUP_WIZARD_CHANNELS.SUBMIT, handleSubmit);
    ipcMain.on(SETUP_WIZARD_CHANNELS.QUIT, handleQuit);
  });
}

/**
 * Returns a ready-to-use backend .env, running the first-run wizard only when
 * none exists. Values that must track the INSTALLED app, not the day of first
 * install, are refreshed on every start: the image tag (an upgraded app runs
 * the images released with it), the output folder, and the TLS
 * certificate folders (kept with the user's data, never in the install folder).
 */
async function ensureBackendConfigured(): Promise<string | null> {
  const { deployDir, envPath } = stackPaths();
  const templatePath = path.join(deployDir, "..", ".env.example");
  if (!fs.existsSync(envPath)) {
    if (!fs.existsSync(templatePath)) {
      report({ step: "configure", failed: true, detail: "Bundled configuration template is missing.",
        log: `.env.example not found at ${templatePath}` });
      return null;
    }
    stepReport("configure", "First run: choose an AI provider key…");
    hideStatusWindow();
    const llmKeys = await runFirstRunWizard();
    if (!llmKeys) {
      logLine("the first-run window was closed; quitting");
      isQuitting = true;
      app.quit();
      return null;
    }
    showStatusWindow();
    generateEnvFile({ templatePath, outputEnvPath: envPath, llmKeys });
    stepReport("configure", "Generated a private configuration with fresh secrets.", 0.5);
  }

  // First, so that the copies an upgrade keeps hold no readable keys.
  protectBackendKeys(envPath, templatePath);
  if (fs.existsSync(templatePath)) upgradeBackendSettings(envPath, templatePath);

  await tlsRenewal.beforeStart(() => compose(["stop"]));
  const tlsMounts = desktopTlsMounts(app.getPath("userData"));
  // Delivered production output lives with the user's data, not in the install
  // folder: the uninstaller removes that folder (taking the output with it),
  // and an all-users install under Program Files cannot write there at all.
  const missionOutput = path.join(app.getPath("userData"), "output");
  fs.mkdirSync(missionOutput, { recursive: true });
  const legacyOutput = path.join(deployDir, "..", "output");
  try {
    if (fs.existsSync(legacyOutput) && fs.readdirSync(missionOutput).length === 0) {
      fs.cpSync(legacyOutput, missionOutput, { recursive: true, errorOnExist: false });
    }
  } catch (error) {
    console.warn("Could not copy earlier mission output into the user data folder:", error);
  }
  upsertEnvValues(envPath, {
    FACTORY_IMAGE_TAG: imageTag(),
    MISSION_OUTPUT_HOST_ROOT: missionOutput,
    COMPOSE_PROJECT_DIR: deployDir,
    ...tlsMounts,
    // Someone who keeps a signer in a folder of their own has set this already.
    ...(/^STUDIO_C2PA_DIR=\S/m.test(fs.readFileSync(envPath, "utf-8"))
      ? {}
      : desktopC2paMount(app.getPath("userData"))),
    // Model defaults ship with the release; refresh them like the image tag.
    ...(fs.existsSync(templatePath) ? releaseModelDefaults(templatePath) : {}),
  });
  // An older version's file has no password for what came later, or still a public default.
  if (fs.existsSync(templatePath)) {
    const renewed = replaceKnownPasswords(envPath, templatePath, secretCipher);
    if (renewed.length) logLine(`new random passwords for: ${renewed.join(", ")}`);
  }
  protectBackendKeys(envPath, templatePath);
  masker.learn(secretValues(readBackendEnv(envPath, secretCipher)));
  for (const problem of settingProblems(readBackendEnv(envPath, secretCipher))) logLine(`setting ${sentence(problem)}`);
  stepReport("configure", "Configuration ready.", 1);
  return envPath;
}

/** Brings the settings file of an older version up to date. The studio starts either way. */
function upgradeBackendSettings(envPath: string, templatePath: string): void {
  try {
    const { added, removed, environment } = upgradeSettings({
      envPath, templatePath, cipher: secretCipher, version: app.getVersion(),
    });
    if (added.length) logLine(`new settings with their default: ${added.join(", ")}`);
    if (removed.length) logLine(`settings nothing reads any more, taken out: ${removed.join(", ")}`);
    if (environment) logLine("ENVIRONMENT is now desktop");
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    logLine(`could not bring the settings file up to date: ${reason}`);
    void dialog.showMessageBox({
      type: "warning",
      title: "The settings file was not updated",
      message: "theStudio could not add this version's new settings to its settings file. It starts with the file as it was.",
      detail: `Your films, keys and settings are not changed. The app tries again at its next start.\n\nFile: ${envPath}\nReason: ${reason}`,
    });
  }
}

/** Encrypts the keys in backend.env with the Windows account. The studio starts either way. */
function protectBackendKeys(envPath: string, templatePath: string): void {
  try {
    const result = protectSecrets(envPath, templatePath, secretCipher);
    logLine(`keys in backend.env: ${result}`);
    if (result === "replaced") {
      void dialog.showMessageBox({
        type: "warning",
        title: "Saved keys could not be opened",
        message: "Windows could not open the saved keys. This happens when the app's folder comes from another PC or account.",
        detail: "Your productions are not affected. Enter your AI provider keys again in Settings.",
      });
    }
  } catch (error) {
    logLine(`could not encrypt the keys: ${error instanceof Error ? error.message : String(error)}`);
  }
}

/** The images on this PC that could be `image`: the release's own name first. */
async function localImages(image: string, tag: string): Promise<LocalImage[]> {
  const found: LocalImage[] = [];
  for (const ref of [image, ...localImageCandidates(image, tag)]) {
    const answer = await askDocker(["image", "inspect", "--format", IMAGE_INSPECT_FORMAT, ref]);
    if (answer.code === 0) found.push(parseImage(ref, answer.output));
  }
  return found;
}

/** Downloads an image, showing how fast it goes. */
async function pullImage(image: string, imgProgressText: string, fraction: number): Promise<RunResult> {
  stepReport("images", `Downloading ${imgProgressText}…`, fraction, `pulling ${image}`);
  const downloadStartTime = Date.now();
  let lastBytes = 0;
  let lastTime = downloadStartTime;

  return runDocker(["pull", image], { onLine: (line) => {
    // Parse layer progress for real-time throughput
    const progress = parsePullProgress(line);
    if (progress && progress.totalBytes > 0) {
      const now = Date.now();
      const deltaSec = (now - lastTime) / 1000;
      if (deltaSec >= 0.5) {
        const deltaBytes = Math.max(0, progress.currentBytes - lastBytes);
        const bytesPerSec = deltaSec > 0 ? deltaBytes / deltaSec : 0;
        const currentThroughput = formatThroughput(bytesPerSec);
        const bytesProgress = `${formatBytes(progress.currentBytes)} / ${formatBytes(progress.totalBytes)}`;
        lastBytes = progress.currentBytes;
        lastTime = now;
        report({
          step: "images",
          imageProgress: `${imgProgressText} (${Math.round((progress.currentBytes / progress.totalBytes) * 100)}%)`,
          throughput: currentThroughput,
          bytesProgress,
        });
      }
    }

    // Docker's per-layer progress is noisy; keep only milestone lines in the log view.
    if (/Pull complete|Downloaded newer|Status:|digest:|error/i.test(line)) {
      report({ log: line });
    }
  } });
}

/**
 * The images of a release, by fingerprint. An image on the PC with the right name but another
 * content does not have it, so the right one is downloaded beside it.
 */
async function ensureExactImages(manifest: ImageManifest): Promise<boolean> {
  const has = async (ref: string) => (await askDocker(["image", "inspect", "--format", "{{.Id}}", ref])).code === 0;
  for (const [index, image] of manifest.images.entries()) {
    const ref = exactRef(image);
    const fraction = index / manifest.images.length;
    const text = `Image ${index + 1} of ${manifest.images.length}`;
    if (await has(ref)) {
      stepReport("images", `${text} already present.`, fraction, `present: ${ref}`);
      continue;
    }
    const pulled = await pullImage(ref, text, fraction);
    if (pulled.code !== 0 || !(await has(ref))) {
      report({ step: "images", failed: true, detail: `Could not download ${image.image}.`,
        log: pulled.output.trim().split("\n").slice(-3).join(" | ") });
      return false;
    }
  }
  const overlay = imagesOverlayPath();
  fs.writeFileSync(`${overlay}.partial`, manifestOverlay(manifest));
  fs.renameSync(`${overlay}.partial`, overlay);
  stepReport("images", `All ${manifest.images.length} images ready.`, 1,
    `all ${manifest.images.length} images have the fingerprints of release ${manifest.version}`);
  return true;
}

/**
 * Makes sure every studio image of this build is present, downloading what is missing.
 * An image from another build never stands in for this one, whatever its name.
 * A release goes by fingerprint; an app built from source by what the images say they are.
 */
async function ensureImages(): Promise<boolean> {
  const tag = imageTag();
  const images = imagesToPull(tag);
  const build = appBuild();
  const localOnly = localImagesForced(process.env);
  if (!localOnly) {
    try {
      const manifest = releaseImages();
      if (manifest) return await ensureExactImages(manifest);
      logLine("this app was built from source: images are matched by version and commit, not by fingerprint");
    } catch (error) {
      if (!(error instanceof ManifestProblem)) throw error;
      report({ step: "images", failed: true, detail: error.message, log: error.message });
      return false;
    }
  }
  fs.rmSync(imagesOverlayPath(), { force: true });
  if (localOnly) logLine(`${LOCAL_IMAGES_SWITCH} is set: local images are used whatever build they are`);
  for (const [index, image] of images.entries()) {
    const fraction = index / images.length;
    const imgProgressText = `Image ${index + 1} of ${images.length}`;

    // 1. Use an image on this PC that belongs to this build
    const found = await localImages(image, tag);
    const chosen = chooseImage(found, image, build, localOnly);
    if (chosen) {
      if (chosen.ref !== image) {
        const tagged = await askDocker(["tag", chosen.ref, image]);
        if (tagged.code !== 0) {
          report({ step: "images", failed: true, detail: `Could not use the local image ${chosen.ref}.`,
            log: tagged.output.trim() });
          return false;
        }
      }
      stepReport("images", `${imgProgressText} already present.`, fraction,
        `present: ${chosen.ref} ${describeBuild(chosen.build)}`);
      continue;
    }
    for (const other of found) {
      logLine(`not used: ${other.ref} is ${describeBuild(other.build)}, the app is ${describeBuild(build)}`);
    }

    // 2. Download it
    const pulled = await pullImage(image, imgProgressText, fraction);
    if (pulled.code !== 0) {
      const detail = found.length
        ? "The studio images on this PC are from another build and the right ones could not be downloaded. " +
          "If you build them yourself, run: python scripts/preload_desktop_images.py --build"
        : `Could not download ${image}.`;
      report({ step: "images", failed: true, detail,
        log: pulled.output.trim().split("\n").slice(-3).join(" | ") });
      return false;
    }
  }

  stepReport("images", `All ${images.length} images ready.`, 1);
  return true;
}

function gatewayReadyzUrl(): string {
  if (process.env.MISSION_CONTROL_GATEWAY_READYZ_URL?.trim()) return GATEWAY_READYZ_URL;
  const envPath = userDataEnvPath();
  if (!fs.existsSync(envPath)) return GATEWAY_READYZ_URL;
  return `${gatewayBaseUrl(parseEnvText(fs.readFileSync(envPath, "utf-8")))}/readyz`;
}

/** What the gateway says: ready, up but waiting for something it needs, or nothing. */
async function gatewayState(): Promise<{ state: "ready" | "waiting" | "silent"; answer: unknown }> {
  try {
    const response = await fetch(gatewayReadyzUrl());
    const answer: unknown = (await response.json().catch(() => null)) ?? {};
    if (response.ok) return { state: "ready", answer };
    if (response.status === 503) return { state: "waiting", answer: (answer as { detail?: unknown }).detail };
  } catch {
    // Nothing answers.
  }
  return { state: "silent", answer: null };
}

/** The gateway's answer when it is ready, or null. */
async function gatewayAnswer(): Promise<unknown> {
  const { state, answer } = await gatewayState();
  return state === "ready" ? answer : null;
}

async function askGateway(route: string, key: string, method = "GET"): Promise<unknown> {
  const backend = readBackendEnv(userDataEnvPath(), secretCipher);
  const response = await fetch(`${gatewayBaseUrl(backend)}${route}`, {
    method,
    headers: { "X-API-Key": backend[key] ?? "" },
    signal: AbortSignal.timeout(30_000),
  });
  if (!response.ok) throw new Error(`the gateway answered ${response.status}`);
  return response.json();
}

async function readHealth(): Promise<HealthAnswer | null> {
  return healthAnswer(await askGateway("/v1/operations/health", "INTERNAL_SERVICE_API_KEY"));
}

async function isBackendReady(): Promise<boolean> {
  return (await gatewayState()).state === "ready";
}

/** Whether the running services are working on a production. */
async function currentWork(): Promise<StudioWork> {
  try {
    return studioWork(await askGateway("/v1/operations/agents", "INTERNAL_SERVICE_API_KEY"));
  } catch {
    return "unknown";
  }
}

/**
 * Whether to replace running services from another build now. Replacing them stops the
 * work in progress, so the person decides unless the studio is known to be idle.
 */
async function mayReplaceServices(): Promise<boolean> {
  const work = await currentWork();
  if (work === "idle") return true;
  logLine(`the running services are from another build; work in progress: ${work}`);
  const { response } = await dialog.showMessageBox({
    type: "question",
    title: "Update the studio's services",
    message: work === "busy"
      ? "The studio is working on a production, and its services need an update."
      : "The studio's services need an update. The app could not tell whether a production is running.",
    detail:
      "Updating restarts the services and stops work in progress. Finished shots and all your data are kept.\n\n" +
      "If you choose Later, the older services keep running and some things may not work. " +
      "To update, use Start studio in the tray menu, or restart the app.",
    buttons: ["Later", "Update now"],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  });
  return response === 1;
}

/** After a start: says so when the services still are not this build. Never tries again. */
async function warnIfStillDifferent(): Promise<void> {
  const answer = await gatewayAnswer();
  if (answer === null) return;
  const build = appBuild();
  const running = gatewayBuild(answer);
  if (!shouldReplaceStack(build, running)) return;
  const what = `services are ${describeBuild(running)}, the app is ${describeBuild(build)}`;
  logLine(`WARNING: after the start the ${what}`);
  if (localImagesForced(process.env)) return;
  void dialog.showMessageBox({
    type: "warning",
    title: "The services do not match the app",
    message: "The studio started, but its services are from another build than the app.",
    detail: `The ${what}. Some things may not work. Install the app and its images from the same build.`,
  });
}

async function startFactoryStack(stack: StackPaths): Promise<boolean> {
  for (const argv of stackCommands("up", stack, imageTag())) {
    stepReport("start", "Starting services…", 0.2, "docker compose up");
    const result = await runDocker(argv, { onLine: (line) => report({ log: line }), timeoutMs: DOCKER_COMPOSE_MS });
    if (result.code !== 0) {
      report({ step: "start", failed: true, detail: "Services failed to start. See the log below." });
      return false;
    }
  }
  stepReport("start", "Services started.", 1);
  return waitUntilReady();
}

async function waitUntilReady(): Promise<boolean> {
  const start = Date.now();
  while (Date.now() - start < BACKEND_STARTUP_TIMEOUT_MS) {
    if (await isBackendReady()) {
      report({ step: "health", detail: "theStudio is ready.", progress: 100, log: "backend ready" });
      return true;
    }
    const waited = (Date.now() - start) / BACKEND_STARTUP_TIMEOUT_MS;
    stepReport("health", "Waiting for services to report healthy…", Math.min(0.95, waited * 4));
    await new Promise((resolve) => setTimeout(resolve, 3_000));
  }
  report({ step: "health", failed: true, detail: "Services did not become healthy in time." });
  return false;
}

let bringingUp: Promise<boolean> | null = null;

/** Brings the backend up, once at a time: a second call waits for the first. */
function ensureBackendReady(options: { interactive: boolean }): Promise<boolean> {
  bringingUp ??= bringBackendUp(options).finally(() => { bringingUp = null; });
  return bringingUp;
}

/** After a failed update: whether to stay on the older version. False: quit for the older app. */
async function stayOnOlderVersion(upgrade: Upgrade): Promise<boolean> {
  const failed = upgrade.wentBack();
  if (!failed) return true;
  const older = failed.from.version;
  const installer = upgrade.previousInstaller();
  const buttons = [`Stay on ${older}`, "Try the update again", ...(installer ? [`Put the ${older} app back`] : [])];
  const { response } = await dialog.showMessageBox({
    type: "question",
    title: "The last update did not work",
    message: `This app is version ${failed.to.version}, and the studio's services run on version ${older}.`,
    detail:
      `${failed.reason} Your data is as it was.\n\nTrying again makes a new safety copy first. ` +
      (installer
        ? `Putting the ${older} app back starts its installer; everything then fits together again.`
        : `To have app and services fit together again, install version ${older}.`),
    buttons,
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  });
  if (response === 1) {
    logLine("the person tries the update again");
    upgrade.forgetFailure();
  }
  if (response === 2 && installer) {
    logLine(`the person puts the ${older} app back`);
    const problem = await shell.openPath(installer);
    if (problem) {
      dialog.showErrorBox("The installer did not start", `${problem}\n\nOpen it yourself: ${installer}`);
      return true;
    }
    isQuitting = true;
    app.quit();
    return false;
  }
  return true;
}

/** Shows the status window while it works. */
async function bringBackendUp(options: { interactive: boolean }): Promise<boolean> {
  stoppedOnPurpose = false;
  const upgrade = serviceUpgrade();
  if (app.isPackaged && options.interactive && !(await stayOnOlderVersion(upgrade))) return false;
  const { state, answer } = await gatewayState();
  if (state === "ready" && upgrade.wentBack()) {
    tray?.setHealth("running");
    return true;
  }
  if (state !== "silent") {
    const running = gatewayBuild(answer);
    const replace = app.isPackaged && shouldReplaceStack(appBuild(), running);
    // Services that wait for their database are started again, which brings it back. From
    // another build, that would replace them, so the person is asked here too.
    if ((state === "ready" && !replace) || (replace && !(await mayReplaceServices()))) {
      tray?.setHealth(state === "ready" ? "running" : "recovering");
      return true;
    }
    if (replace) logLine(`replacing services ${describeBuild(running)} with ${describeBuild(appBuild())}`);
  }
  if (!app.isPackaged) {
    // A developer checkout runs its own stack (make up); the packaged images
    // for this version do not exist yet.
    await dialog.showMessageBox({
      type: "info",
      title: "Backend not running",
      message: "Start the development stack with `make up`, then relaunch.",
    });
    return false;
  }

  tray?.setBusy("Studio starting…");
  if (options.interactive) showStatusWindow();
  lastStatus = {};
  report({ title: "Starting theStudio", steps: STARTUP_STEPS, progress: 0 });
  try {
    if (!(await ensureDockerReady())) return false;
    const outcome = await upgrade.run();
    const said = outcomeWords(outcome, appBuild());
    if (said) {
      logLine(`${said.message} ${said.detail.replace(/\s+/g, " ")}`);
      void dialog.showMessageBox({ type: outcome.result === "failed" ? "error" : "warning", ...said });
    }
    if (outcome.result === "failed") return false;
    if (outcome.result === "started") await warnIfStillDifferent();
    tray?.setHealth("running");
    return true;
  } finally {
    tray?.setBusy(null);
  }
}

async function stopFactory(): Promise<void> {
  stoppedOnPurpose = true;
  tray?.setBusy("Stopping studio…");
  logLine("stopping factory (containers kept, data kept)");
  for (const argv of stackCommands("stop", serviceUpgrade().stack(), imageTag())) {
    await runDocker(argv, { onLine: logLine, timeoutMs: DOCKER_COMPOSE_MS });
  }
  tray?.setBusy(null);
  tray?.setHealth("stopped");
}

// ── Certificates of the database and the queue ─────────────────────────────
const tlsRenewal = new TlsRenewal({
  root: tlsRoot(app.getPath("userData")),
  compose,
  redisPassword: () => readBackendEnv(userDataEnvPath(), secretCipher).REDIS_PASSWORD ?? "",
  ready: async () => {
    const start = Date.now();
    while (Date.now() - start < 5 * 60_000) {
      if (await isBackendReady()) return true;
      await new Promise((resolve) => setTimeout(resolve, 3_000));
    }
    return false;
  },
  log: logLine,
});

/** Renews the certificates in time, at a moment when no production is being worked on. */
async function lookAfterCertificates(): Promise<void> {
  if (!app.isPackaged || isQuitting || !tray || tray.isBusy() || !tlsRenewal.due(true)) return;
  if (!(await isBackendReady()) || !tlsRenewal.due((await currentWork()) === "idle") || tray.isBusy()) return;
  tray.setBusy("Renewing the studio's certificates…");
  try {
    await tlsRenewal.renew();
  } finally {
    tray?.setBusy(null);
  }
}

/** Troubles that only the desktop app knows of. */
function ownTroubles(): HealthItem[] {
  const detail = tlsRenewal.problem();
  if (!detail) return [];
  return [{ id: "certificate", area: "desktop", state: "critical", title: "The studio will soon stop working", detail, fix: null, since: null }];
}

// ── Windows notifications ───────────────────────────────────────────────────
/** Windows forgets the click on a notification whose object is gone. */
const shownNotices = new Set<Notification>();

function notify({ title, body, route }: { title: string; body: string; route?: string }): void {
  if (!Notification.isSupported()) return;
  const notice = new Notification({ title, body });
  shownNotices.add(notice);
  notice.on("click", () => {
    shownNotices.delete(notice);
    showMainWindow(route);
  });
  // It stays in the notification center after it closes, and can be clicked there.
  if (shownNotices.size > 20) shownNotices.delete(shownNotices.values().next().value!);
  notice.show();
}

const notifier = new Notifier({
  stateFile: path.join(app.getPath("userData"), "notifications.json"),
  source: { services: readServiceStates, health: readHealth },
  show: notify,
  quiet: () => startingUp || isQuitting || stoppedOnPurpose || tray === null || tray.isBusy(),
  own: ownTroubles,
  log: logLine,
});

// ── The support file ────────────────────────────────────────────────────────
const SUPPORT_LOG_BYTES = 1024 * 1024;

async function supportFile() {
  const settings = readBackendEnv(userDataEnvPath(), secretCipher);
  masker.learn(secretValues(settings));
  const build = appBuild();
  const { bavail, bsize } = await fs.promises.statfs(app.getPath("userData"));
  const made = await makeSupportFile(
    {
      versions: {
        app: build.version, commit: build.commit,
        electron: process.versions.electron, chrome: process.versions.chrome, node: process.versions.node,
        system: process.platform, system_version: os.release(), processor: process.arch,
        memory_gb: os.totalmem() / 1024 ** 3, free_disk_gb: (bavail * bsize) / 1024 ** 3,
      },
      gateway: async () => (await gatewayState()).answer,
      dockerVersion: async () => (await askDocker(["version", "--format", "{{.Server.Version}}"])).output.trim(),
      services: readServiceStates,
      health: readHealth,
      backend: () => askGateway("/v1/maintenance/diagnostics", "ORCHESTRATOR_ADMIN_API_KEY", "POST"),
      settings: () => settings,
      appLog: () => appLog.tail(SUPPORT_LOG_BYTES),
      consoleLog: () => consoleLog.tail(SUPPORT_LOG_BYTES),
      serviceLogs: async () => {
        const args = [...composeBase(serviceUpgrade().stack()), "logs", "--no-color", "--tail", "500"];
        const { code, output } = await runDocker(args, { timeoutMs: DOCKER_QUESTION_MS });
        return code === 0 ? output.split(/\r?\n/).filter(Boolean) : null;
      },
      crash: lastCrashReport,
      daysOfCertificates: () => daysLeft(tlsRoot(app.getPath("userData")), Date.now()),
    },
    app.getPath("downloads"),
    { holdsSecret: (text) => masker.holdsKnown(text) },
  );
  logLine("made a support file");
  return made;
}

async function pollHealth(): Promise<void> {
  if (!tray) return;
  const { state: gateway } = await gatewayState();
  if (gateway !== "silent") {
    tray.setHealth(gateway === "ready" ? "running" : "recovering");
    return;
  }
  const state = await dockerState();
  tray.setHealth(state === "ready" ? "stopped" : "unreachable");
}

// ── Start with Windows (opt-in, off by default) ────────────────────────────
function loginItemQuery() {
  return { path: process.execPath, args: ["--hidden"], name: AUTOSTART_NAME };
}

function isAutoStartEnabled(): boolean {
  if (process.platform !== "win32" || !app.isPackaged) return false;
  return app.getLoginItemSettings(loginItemQuery()).openAtLogin;
}

function setAutoStart(enabled: boolean): void {
  if (process.platform !== "win32" || !app.isPackaged) return;
  app.setLoginItemSettings({ ...loginItemQuery(), openAtLogin: enabled });
  logLine(`start with Windows ${enabled ? "enabled" : "disabled"}`);
  tray?.refresh();
}

// ── Window creation ─────────────────────────────────────────────────────────
function showMainWindow(route?: string): void {
  if (!mainWindow && startingUp) {
    showStatusWindow();
    return;
  }
  if (!mainWindow) {
    wantedRoute = route;
    void createWindow().then(() => showMainWindow());
    return;
  }
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
  if (!route) return;
  // A page that is still loading would not hear it, and there may be none yet.
  if (!mainWindow.webContents.getURL()) wantedRoute = route;
  else if (mainWindow.webContents.isLoading()) void mainWindow.loadURL(`${consoleUrl}${route}`).catch(() => undefined);
  else mainWindow.webContents.send(IPC_CHANNELS.NAVIGATE, route);
}

/** The page a click on a notification asked for before there was a window to show it in. */
let wantedRoute: string | undefined;

async function createWindow(): Promise<void> {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 640,
    show: false,
    // 7A — Hide native frame; ElectronTitlebar component draws its own.
    frame: false,
    // The console's page background. It is dark by default, so loading doesn't
    // flash another color.
    backgroundColor: "#151a21",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,   // Mandatory — prevents prototype-pollution attacks.
      nodeIntegration: false,   // Never enable — direct Node access in renderer is unsafe.
      sandbox: true,            // Renderer can only use contextBridge APIs.
      spellcheck: true,         // 4F — Screen reader / accessibility aid.
      plugins: false,
    },
  });

  let appUrl: string;
  try {
    appUrl = isDev ? `http://localhost:${NEXT_DEV_PORT}` : await startEmbeddedServer();
    consoleUrl = appUrl;
  } catch (error) {
    logLine(`the console could not start: ${error instanceof Error ? error.message : String(error)}`);
    dialog.showErrorBox(
      "theStudio Console could not start",
      error instanceof Error ? error.message : "Unknown error starting the embedded server.",
    );
    isQuitting = true;
    app.quit();
    return;
  }

  let loadRetries = 0;
  mainWindow.webContents.on("did-finish-load", () => {
    loadRetries = 0;
  });
  mainWindow.webContents.on("did-fail-load", (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
    if (!isMainFrame || errorCode === -3 || isQuitting) return;
    logLine(`renderer did-fail-load (${errorCode}): ${errorDescription} [${validatedURL}]`);
    recordProcessIncident("did-fail-load", { errorCode, errorDescription, validatedURL });
    if (loadRetries < 1) {
      loadRetries += 1;
      setTimeout(() => {
        if (!isQuitting && mainWindow && !mainWindow.isDestroyed()) {
          void mainWindow.loadURL(appUrl).catch((error) => {
            logLine(`retry loadURL failed: ${String(error)}`);
          });
        }
      }, 1_500);
      return;
    }
    if (isE2E || !mainWindow || mainWindow.isDestroyed()) return;
    void dialog
      .showMessageBox(mainWindow, {
        type: "error",
        title: "theStudio Console failed to load",
        message: "The interface could not load from the local server.",
        detail: `${errorDescription} (code ${errorCode})`,
        buttons: ["Reload console", "Open Logs Folder", "Quit"],
        defaultId: 0,
        cancelId: 2,
        noLink: true,
      })
      .then(({ response }) => {
        if (response === 0 && mainWindow && !mainWindow.isDestroyed()) {
          loadRetries = 0;
          void mainWindow.loadURL(appUrl).catch((error) => {
            logLine(`manual reload failed: ${String(error)}`);
          });
        } else if (response === 1) {
          openLogs();
        } else if (response === 2) {
          isQuitting = true;
          app.quit();
        }
      });
  });

  mainWindow.webContents.on("render-process-gone", (_event, details) => {
    if (isQuitting || details.reason === "clean-exit") return;
    logLine(`render-process-gone: reason=${details.reason} exitCode=${details.exitCode}`);
    recordProcessIncident("render-process-gone", {
      reason: details.reason,
      exitCode: details.exitCode,
    });
    if (isE2E || !mainWindow || mainWindow.isDestroyed()) return;
    void dialog
      .showMessageBox(mainWindow, {
        type: "error",
        title: "theStudio Console crashed",
        message: "The console window stopped unexpectedly.",
        detail: `Reason: ${details.reason} (exit code ${details.exitCode}).`,
        buttons: ["Reload console", "Open Logs Folder", "Quit"],
        defaultId: 0,
        cancelId: 2,
        noLink: true,
      })
      .then(({ response }) => {
        if (response === 0 && mainWindow && !mainWindow.isDestroyed()) {
          loadRetries = 0;
          void mainWindow.loadURL(appUrl).catch((error) => {
            logLine(`reload after renderer crash failed: ${String(error)}`);
          });
        } else if (response === 1) {
          openLogs();
        } else if (response === 2) {
          isQuitting = true;
          app.quit();
        }
      });
  });

  mainWindow.once("ready-to-show", () => {
    if (!startHidden) mainWindow?.show();
  });
  void mainWindow.loadURL(`${appUrl}${wantedRoute ?? ""}`).catch((error) => {
    logLine(`loadURL failed: ${String(error)}`);
  });

  if (isDev) {
    mainWindow.webContents.openDevTools({ mode: "detach" });
  }

  mainWindow.on("maximize", () =>
    mainWindow?.webContents.send(IPC_CHANNELS.WINDOW_STATE_CHANGED, true),
  );
  mainWindow.on("unmaximize", () =>
    mainWindow?.webContents.send(IPC_CHANNELS.WINDOW_STATE_CHANGED, false),
  );

  // Operator decision (2026-09-27): closing the window keeps theStudio
  // running in the tray. Only an explicit quit ends the app.
  mainWindow.on("close", (event) => {
    if (isQuitting || isE2E || !tray) return;
    event.preventDefault();
    mainWindow?.hide();
    if (!trayHintShown && Notification.isSupported()) {
      trayHintShown = true;
      new Notification({
        title: "theStudio is still running",
        body: "Productions keep running. Use the tray icon to reopen, stop the studio, or quit.",
      }).show();
    }
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

// ── App lifecycle ───────────────────────────────────────────────────────────

app.whenReady().then(async () => {
  // The console never uses the camera, the microphone or the location.
  const allowedPermissions = new Set(["clipboard-sanitized-write", "fullscreen", "notifications"]);
  session.defaultSession.setPermissionRequestHandler((contents, permission, callback) => {
    callback(allowedPermissions.has(permission) && isConsolePage(contents.getURL(), consoleUrl));
  });
  session.defaultSession.setPermissionCheckHandler((_contents, permission, origin) =>
    allowedPermissions.has(permission) && isConsolePage(origin, consoleUrl));

  ipcMain.on(STARTING_WINDOW_ACTIONS.OPEN_LOGS, () => openLogs());
  ipcMain.on(STARTING_WINDOW_ACTIONS.HIDE, () => statusWindow?.hide());

  // Only the console's own page may use these. Another page in a frame, or one the window
  // was led to, gets no answer.
  const fromConsole = (event: Electron.IpcMainEvent | Electron.IpcMainInvokeEvent) =>
    event.senderFrame !== null && isConsolePage(event.senderFrame.url, consoleUrl);
  const onPage = (channel: string, listener: () => void) =>
    ipcMain.on(channel, (event) => {
      if (fromConsole(event)) listener();
    });
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- each handler types its own arguments
  const handlePage = (channel: string, listener: (event: Electron.IpcMainInvokeEvent, ...args: any[]) => unknown) =>
    ipcMain.handle(channel, (event, ...args) => {
      if (!fromConsole(event)) throw new Error("this page may not use the desktop app");
      return listener(event, ...args);
    });

  // ── IPC: 7A Window controls ──────────────────────────────────────────────
  onPage(IPC_CHANNELS.WINDOW_MINIMIZE, () => mainWindow?.minimize());

  onPage(IPC_CHANNELS.WINDOW_MAXIMIZE, () => {
    if (mainWindow?.isMaximized()) {
      mainWindow.unmaximize();
    } else {
      mainWindow?.maximize();
    }
  });

  // The titlebar's close button follows the same rule as the window's own:
  // hide to tray, don't quit.
  onPage(IPC_CHANNELS.WINDOW_CLOSE, () => mainWindow?.close());

  handlePage(IPC_CHANNELS.WINDOW_IS_MAXIMIZED, () => mainWindow?.isMaximized() ?? false);

  // ── IPC: 7C File system dialogs ─────────────────────────────────────────
  handlePage(IPC_CHANNELS.FS_SHOW_OPEN, async (_, options: {
    title?: string;
    properties?: ("openFile" | "openDirectory" | "multiSelections")[];
    filters?: Array<{ name: string; extensions: string[] }>;
  } = {}) => {
    if (!mainWindow) return null;
    const result = await dialog.showOpenDialog(mainWindow, {
      title: options.title ?? "Select repository root",
      properties: options.properties ?? ["openDirectory"],
      filters: options.filters,
    });
    return result.canceled ? null : result.filePaths;
  });

  handlePage(IPC_CHANNELS.FS_SHOW_SAVE, async (_, options: {
    title?: string;
    defaultPath?: string;
    filters?: Array<{ name: string; extensions: string[] }>;
  } = {}) => {
    if (!mainWindow) return null;
    const result = await dialog.showSaveDialog(mainWindow, options);
    return result.canceled ? null : result.filePath;
  });

  // ── IPC: 7F Shell artifact directory ────────────────────────────────────
  handlePage(IPC_CHANNELS.SHELL_OPEN_ARTIFACT_DIR, async (_, dirPath: string) => {
    if (!dirPath || typeof dirPath !== "string") return;
    const trimmed = dirPath.trim();
    if (!trimmed || trimmed.includes("\0") || trimmed.startsWith("\\\\") || !path.isAbsolute(trimmed)) {
      return;
    }
    const candidate = path.resolve(trimmed);
    const allowedRoots = [
      app.getPath("userData"),
      app.getPath("downloads"),
      app.getPath("documents"),
      process.env.MISSION_OUTPUT_ROOT || "",
      path.resolve(app.getAppPath(), "..", "..", "output"),
      path.resolve(app.getAppPath(), "..", "..", "workspaces"),
      path.resolve(process.cwd(), "output"),
      path.resolve(process.cwd(), "workspaces"),
    ]
      .filter(Boolean)
      .map((root) => path.resolve(root));

    let targetDir = candidate;
    try {
      const stat = fs.statSync(candidate);
      if (stat.isFile()) {
        targetDir = path.dirname(candidate);
      } else if (!stat.isDirectory()) {
        return;
      }
      if (!fs.statSync(targetDir).isDirectory()) {
        return;
      }
    } catch {
      return;
    }

    const isAllowed = allowedRoots.some((root) => {
      const rel = path.relative(root, targetDir);
      return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
    });
    if (!isAllowed) {
      return;
    }
    await shell.openPath(targetDir);
  });

  // ── IPC: Videos ─────────────────────────────────────────────────────────
  // The default session carries the operator cookie and the desktop header.
  const fetchVideo = (url: string) => session.defaultSession.fetch(url, { credentials: "include" });
  const playbackFolder = path.join(app.getPath("temp"), "theStudio playback");
  void clearPlaybackCopies(playbackFolder);

  const videoResult = async (what: string, work: () => Promise<VideoFileResult>): Promise<VideoFileResult> => {
    try {
      return await work();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      logLine(`${what} failed: ${message}`);
      return { error: message };
    }
  };

  const chooseFile = async (options: Electron.SaveDialogOptions): Promise<string | null> => {
    const choice = mainWindow
      ? await dialog.showSaveDialog(mainWindow, options)
      : await dialog.showSaveDialog(options);
    return choice.canceled ? null : choice.filePath;
  };

  handlePage(IPC_CHANNELS.EXPORT_SAVE, (_, request: unknown) =>
    videoResult("export production", async () => {
      const saved = await saveExport(exportSource(consoleUrl, request), fetchVideo, (fileName) =>
        chooseFile({
          title: "Export production",
          defaultPath: path.join(app.getPath("documents"), fileName),
          filters: [{ name: "Zip file", extensions: ["zip"] }],
        }),
      );
      return saved ? { path: saved } : { cancelled: true };
    }),
  );

  handlePage(IPC_CHANNELS.VIDEO_SAVE, (_, request: unknown) =>
    videoResult("save video", async () => {
      const saved = await saveVideo(videoSource(consoleUrl, request), fetchVideo, playbackFolder, (fileName, extension) =>
        chooseFile({
          title: "Save video",
          defaultPath: path.join(app.getPath("videos"), fileName),
          filters: [{ name: "Video", extensions: [extension.slice(1)] }],
        }),
      );
      return saved ? { path: saved } : { cancelled: true };
    }),
  );

  handlePage(IPC_CHANNELS.VIDEO_OPEN, (_, request: unknown) =>
    videoResult("open video", async () => {
      const copy = await playbackCopy(videoSource(consoleUrl, request), fetchVideo, playbackFolder);
      const problem = await shell.openPath(copy);
      return problem ? { error: `Windows could not open the video: ${problem}` } : { path: copy };
    }),
  );

  // ── IPC: The second copy of the backups ──────────────────────────────────
  const mirror = new BackupMirror({
    stateFile: path.join(app.getPath("userData"), "second-copy.json"),
    source: path.join(app.getPath("userData"), "output", "backups"),
    log: logLine,
  });
  const secondCopy: Record<SecondCopyAction, () => Promise<unknown>> = {
    status: async () => undefined,
    choose: async () => {
      const options: Electron.OpenDialogOptions = {
        title: "Choose a folder for the second copy of your backups",
        buttonLabel: "Use this folder",
        properties: ["openDirectory", "createDirectory"],
      };
      const choice = mainWindow
        ? await dialog.showOpenDialog(mainWindow, options)
        : await dialog.showOpenDialog(options);
      if (!choice.canceled && choice.filePaths[0]) await mirror.choose(choice.filePaths[0]);
    },
    // These can take hours, so the answer is that they have begun.
    copy: async () => void mirror.copyNow(),
    bring_back: async () => void mirror.bringBack(),
    forget: () => mirror.forget(),
    decline: () => mirror.decline(),
  };
  handlePage(IPC_CHANNELS.BACKUP_SECOND_COPY, async (_, action: unknown) => {
    if (typeof action !== "string" || !Object.hasOwn(secondCopy, action)) throw new Error("unknown request");
    await secondCopy[action as SecondCopyAction]();
    return mirror.status();
  });

  let remindedAt = 0;
  const lookAfterSecondCopy = async () => {
    await mirror.tick();
    const { folder, overdueDays } = await mirror.status();
    if (!folder || !overdueDays || Date.now() - remindedAt < REMIND_MS || !notifier.enabled) return;
    remindedAt = Date.now();
    notify({
      title: "Your backups have no recent second copy",
      body: `There has been none for ${overdueDays} days. Plug in the drive, or look in Settings, Backups.`,
      route: "/settings#backups",
    });
  };

  // ── IPC: Health ─────────────────────────────────────────────────────────
  handlePage(IPC_CHANNELS.HEALTH_PC, async () => {
    const [states, drive] = await Promise.all([readServiceStates(), readDrive(app.getPath("userData"))]);
    return { ...states, drive };
  });

  // ── IPC: 7D Version and updates ─────────────────────────────────────────
  handlePage(IPC_CHANNELS.UPDATER_GET_VERSION, () => app.getVersion());
  const updater = createUpdater();
  handlePage(IPC_CHANNELS.UPDATER_ACT, (_, action: unknown) => {
    if (!UPDATE_ACTIONS.includes(action as UpdateAction)) throw new Error("unknown request");
    return updater.act(action as UpdateAction);
  });

  // ── IPC: 7E App info ────────────────────────────────────────────────────
  handlePage(IPC_CHANNELS.APP_PLATFORM, () => process.platform);

  // ── IPC: A9 The support file ────────────────────────────────────────────
  handlePage(IPC_CHANNELS.DIAGNOSTICS_GENERATE, () => supportFile());

  // ── IPC: Windows notifications ──────────────────────────────────────────
  handlePage(IPC_CHANNELS.NOTIFICATIONS, (_, enabled: unknown) => {
    if (typeof enabled === "boolean") notifier.setEnabled(enabled);
    return notifier.enabled;
  });

  // ── Startup ─────────────────────────────────────────────────────────────
  // Last, so that the buttons of the status window already work during a first download.
  if (!isE2E) {
    tray = setupTray({
      showWindow: (route) => showMainWindow(route),
      showStatus: () => showStatusWindow(),
      openLogs,
      startFactory: () => {
        void ensureBackendReady({ interactive: true }).then((ok) => {
          if (ok) hideStatusWindow();
        });
      },
      stopFactory: () => void stopFactory(),
      isAutoStartEnabled,
      setAutoStart,
      quit: () => {
        isQuitting = true;
        app.quit();
      },
      quitAndStop: () => {
        void stopFactory().finally(() => {
          isQuitting = true;
          app.quit();
        });
      },
    });
    const backendReady = await ensureBackendReady({ interactive: !startHidden });
    if (!backendReady && !startHidden) {
      const { response } = await dialog.showMessageBox({
        type: "error",
        title: "theStudio could not start",
        message: "theStudio's services did not start.",
        detail: "The status window and the logs folder show what happened. You can retry from the tray.",
        buttons: ["Open logs folder", "Keep in tray", "Quit"],
        defaultId: 1,
        cancelId: 2,
        noLink: true,
      });
      if (response === 0) openLogs();
      if (response === 2) {
        isQuitting = true;
        app.quit();
        return;
      }
    } else {
      hideStatusWindow();
    }
    setInterval(() => void pollHealth(), HEALTH_POLL_MS);
    setInterval(() => {
      lookAfterSecondCopy().catch((error) => logLine(`the second copy could not be looked after: ${String(error)}`));
    }, SECOND_COPY_POLL_MS);
    // The installed studio only: a developer's stack stops and starts all day.
    if (app.isPackaged) setInterval(() => void notifier.tick(), NOTICE_POLL_MS);
    const certificates = () => {
      lookAfterCertificates().catch((error) => logLine(`could not renew the certificates: ${String(error)}`));
    };
    // Soon as well: some people have the app open for minutes, never for an hour.
    setTimeout(certificates, CERTIFICATE_FIRST_MS);
    setInterval(certificates, CERTIFICATE_POLL_MS);
    if (app.isPackaged) {
      setInterval(() => {
        updater.tick().catch((error) => logLine(`could not look for an update: ${String(error)}`));
      }, UPDATE_POLL_MS);
    }
  }
  startingUp = false;
  await createWindow();
});

// macOS: re-open window when dock icon is clicked and no windows are open.
app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    void createWindow();
  }
});

// The tray keeps the app alive with no windows open; without a tray (E2E),
// closing the last window quits as before.
app.on("window-all-closed", () => {
  if (!tray && process.platform !== "darwin") {
    app.quit();
  }
});

app.on("child-process-gone", (_event, details) => {
  logLine(`child-process-gone: type=${details.type} reason=${details.reason} exitCode=${details.exitCode}`);
  recordProcessIncident("child-process-gone", {
    type: details.type,
    reason: details.reason,
    exitCode: details.exitCode,
  });
});

app.on("before-quit", () => {
  isQuitting = true;
  stopEmbeddedServer();
  tray?.destroy();
});

