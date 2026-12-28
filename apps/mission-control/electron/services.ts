/** Starts, updates and stops the studio's services, and renews their certificates. */
import path from "path";
import { app, dialog, shell } from "electron";

import { ensureBackendConfigured, protectBackendKeys } from "./backend-settings";
import { desktop, quit } from "./desktop-state";
import { DOCKER_COMPOSE_MS, dockerState, ensureDockerReady, runDocker } from "./docker";
import { STARTUP_STEPS, composeBase, removeUnused, stackCommands, unusedServices, type StackPaths } from "./factory-stack";
import { currentWork, gatewayAnswer, gatewayState, isBackendReady } from "./gateway";
import { ensureImages } from "./images";
import {
  appBuild,
  freeDiskBytes,
  imageTag,
  readEnv,
  resourcesDeployDir,
  secretCipher,
  stackPaths,
  userDataEnvPath,
} from "./installation";
import { logLine } from "./logs";
import { readBackendEnv } from "./secrets";
import { describeBuild, gatewayBuild, localImagesForced, shouldReplaceStack } from "./stack-version";
import { forgetLastStatus, report, showStatusWindow, stepReport } from "./status-window";
import { tlsRoot } from "./tls-certs";
import { TlsRenewal } from "./tls-renewal";
import { Upgrade } from "./upgrade";
import { outcomeWords } from "./upgrade-words";

// A first start downloads ~15 images; give services this long to turn healthy
// once they are running before offering the manual retry/quit dialog.
const BACKEND_STARTUP_TIMEOUT_MS = 20 * 60 * 1000;

/** `docker compose` for the installed studio. Its output is logged only when it fails. */
async function compose(args: string[]): Promise<boolean> {
  const result = await runDocker([...composeBase(serviceUpgrade().stack()), ...args], { timeoutMs: DOCKER_COMPOSE_MS });
  if (result.code !== 0) logLine(`docker compose ${args[0]} failed: ${result.output.trim().slice(-500)}`);
  return result.code === 0;
}

/** Updates the services and goes back when that fails (upgrade.ts). */
export function serviceUpgrade(): Upgrade {
  return new Upgrade({
    dataDir: app.getPath("userData"),
    envPath: userDataEnvPath(),
    build: appBuild(),
    stack: stackPaths,
    docker: runDocker,
    images: ensureImages,
    protectKeys: () => protectBackendKeys(userDataEnvPath(), path.join(resourcesDeployDir(), "..", ".env.example")),
    configure: async () => (await ensureBackendConfigured(beforeStart)) !== null,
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
  if (!(await waitUntilReady())) return false;
  // Not after going back: the older version's services are all needed by it.
  if (stack.deployDir === stackPaths().deployDir) await dropUnusedServices(stack);
  return true;
}

/** The studio runs without them, so a problem here is only written down. */
async function dropUnusedServices(stack: StackPaths): Promise<void> {
  for (const argv of removeUnused(stack, unusedServices(readEnv()))) {
    const result = await runDocker(argv, { onLine: logLine, timeoutMs: DOCKER_COMPOSE_MS });
    if (result.code !== 0) logLine("the optional services from before could not be removed; the next start tries again");
  }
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
export function ensureBackendReady(options: { interactive: boolean }): Promise<boolean> {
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
    quit();
    return false;
  }
  return true;
}

/** Whether the services that already run stay as they are. */
async function keepRunning(upgrade: Upgrade): Promise<boolean> {
  const { state, answer } = await gatewayState();
  if (state === "silent") return false;
  if (state === "ready" && upgrade.wentBack()) {
    desktop.tray?.setHealth("running");
    return true;
  }
  const running = gatewayBuild(answer);
  const replace = app.isPackaged && shouldReplaceStack(appBuild(), running);
  // Services that wait for their database are started again, which brings it back. From
  // another build, that would replace them, so the person is asked here too.
  if (replace ? !(await mayReplaceServices()) : state === "ready") {
    desktop.tray?.setHealth(state === "ready" ? "running" : "recovering");
    return true;
  }
  if (replace) logLine(`replacing services ${describeBuild(running)} with ${describeBuild(appBuild())}`);
  return false;
}

/** Runs the start or the update, and tells the person what came of it. */
async function runUpgrade(upgrade: Upgrade): Promise<boolean> {
  if (!(await ensureDockerReady())) return false;
  const outcome = await upgrade.run();
  const said = outcomeWords(outcome, appBuild());
  if (said) {
    logLine(`${said.message} ${said.detail.replace(/\s+/g, " ")}`);
    void dialog.showMessageBox({ type: outcome.result === "failed" ? "error" : "warning", ...said });
  }
  if (outcome.result === "failed") return false;
  if (outcome.result === "started") await warnIfStillDifferent();
  desktop.tray?.setHealth("running");
  return true;
}

/** Shows the status window while it works. */
async function bringBackendUp(options: { interactive: boolean }): Promise<boolean> {
  desktop.stoppedOnPurpose = false;
  const upgrade = serviceUpgrade();
  if (app.isPackaged && options.interactive && !(await stayOnOlderVersion(upgrade))) return false;
  if (await keepRunning(upgrade)) return true;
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

  desktop.tray?.setBusy("Studio starting…");
  if (options.interactive) showStatusWindow();
  forgetLastStatus();
  report({ title: "Starting theStudio", steps: STARTUP_STEPS, progress: 0 });
  try {
    return await runUpgrade(upgrade);
  } finally {
    desktop.tray?.setBusy(null);
  }
}

export async function stopFactory(): Promise<void> {
  desktop.stoppedOnPurpose = true;
  desktop.tray?.setBusy("Stopping studio…");
  logLine("stopping factory (containers kept, data kept)");
  for (const argv of stackCommands("stop", serviceUpgrade().stack(), imageTag())) {
    await runDocker(argv, { onLine: logLine, timeoutMs: DOCKER_COMPOSE_MS });
  }
  desktop.tray?.setBusy(null);
  desktop.tray?.setHealth("stopped");
}

export const tlsRenewal = new TlsRenewal({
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
export async function lookAfterCertificates(): Promise<void> {
  if (!app.isPackaged || desktop.isQuitting || !desktop.tray || desktop.tray.isBusy() || !tlsRenewal.due(true)) return;
  if (!(await isBackendReady()) || !tlsRenewal.due((await currentWork()) === "idle") || desktop.tray.isBusy()) return;
  desktop.tray.setBusy("Renewing the studio's certificates…");
  try {
    await tlsRenewal.renew();
  } finally {
    desktop.tray?.setBusy(null);
  }
}

/** Before a start the certificates are looked at, while nothing can read them. */
const beforeStart = () => tlsRenewal.beforeStart(() => compose(["stop"]));

export async function pollHealth(): Promise<void> {
  if (!desktop.tray) return;
  const { state: gateway } = await gatewayState();
  if (gateway !== "silent") {
    desktop.tray.setHealth(gateway === "ready" ? "running" : "recovering");
    return;
  }
  const state = await dockerState();
  desktop.tray.setHealth(state === "ready" ? "stopped" : "unreachable");
}
