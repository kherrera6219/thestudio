/** The console's own web server, a child process of the packaged app. */
import { spawn, type ChildProcess } from "child_process";
import { randomBytes } from "crypto";
import fs from "fs";
import { createServer } from "net";
import path from "path";
import { app, session } from "electron";

import { LineSplitter } from "./app-log";
import { desktop } from "./desktop-state";
import { recordProcessIncident } from "./diagnostics";
import { embeddedServerEnv, standaloneServerCandidates } from "./factory-stack";
import { secretCipher } from "./installation";
import { consoleLog, logLine, masker } from "./logs";
import { secretValues } from "./redact";
import { readBackendEnv } from "./secrets";

// "localhost", not "127.0.0.1": the window's link checks only trust http://localhost. A port
// is tried on the same name, because on Windows it can mean ::1.
const SERVER_HOST = "localhost";

let embeddedServerProcess: ChildProcess | null = null;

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
    probe.listen(0, SERVER_HOST, () => {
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
    probe.listen(port, SERVER_HOST, () => probe.close(() => resolve(true)));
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

export async function startEmbeddedServer(): Promise<string> {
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
      HOSTNAME: SERVER_HOST,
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
    if (!desktop.isQuitting && code !== 0) {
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

export function stopEmbeddedServer(): void {
  if (embeddedServerProcess && !embeddedServerProcess.killed) {
    embeddedServerProcess.kill();
    embeddedServerProcess = null;
  }
}
