/** Docker Desktop: whether it runs, and what the app asks of it. */
import { dialog, shell } from "electron";

import { secretCipher, userDataEnvPath } from "./installation";
import { runCommand, type RunOptions, type RunResult } from "./run-command";
import { composeSecrets } from "./secrets";
import { report, stepReport } from "./status-window";

const DOCKER_DESKTOP_URL = "https://docs.docker.com/desktop/setup/install/windows-install/";

/** Long enough for a busy PC; a Docker that takes longer is stuck. */
export const DOCKER_QUESTION_MS = 30_000;
/** Starting or stopping the containers. Downloads have no limit. */
export const DOCKER_COMPOSE_MS = 15 * 60_000;

/** Runs `docker <args>`, streaming each output line to the status log. */
export function runDocker(args: string[], options: Omit<RunOptions, "env"> = {}): Promise<RunResult> {
  const env = args[0] === "compose" ? composeSecrets(userDataEnvPath(), secretCipher) : {};
  return runCommand("docker", args, { ...options, env });
}

export function askDocker(args: string[]): Promise<RunResult> {
  return runDocker(args, { timeoutMs: DOCKER_QUESTION_MS });
}

type DockerState = "ready" | "not-running" | "missing";

export async function dockerState(): Promise<DockerState> {
  const result = await askDocker(["version", "--format", "{{.Server.Version}}"]);
  if (result.code === 0) return "ready";
  return result.missing ? "missing" : "not-running";
}

/** What to say when Docker does not answer, and what each button does. */
const DOCKER_TROUBLE = {
  missing: {
    detail: "Docker Desktop is not installed.",
    log: "docker CLI not found on PATH",
    message: "theStudio runs on Docker Desktop, which is not installed.",
    advice:
      "Install Docker Desktop (with the WSL 2 backend), start it, then click Retry. " +
      "theStudio never installs third-party software for you.",
    buttons: ["Get Docker Desktop", "Retry", "Quit"],
  },
  "not-running": {
    detail: "Docker Desktop is not running.",
    log: "docker daemon did not answer",
    message: "Docker Desktop is installed but not running.",
    advice: "Start Docker Desktop and wait until it says it is running, then click Retry.",
    buttons: ["Retry", "Quit"],
  },
};

/** Operator decision: check and guide -- never install third-party software silently. */
export async function ensureDockerReady(): Promise<boolean> {
  for (;;) {
    stepReport("docker", "Checking Docker Desktop…");
    const state = await dockerState();
    if (state === "ready") {
      stepReport("docker", "Docker Desktop is running.", 1);
      return true;
    }
    const { detail, log, message, advice, buttons } = DOCKER_TROUBLE[state];
    report({ step: "docker", failed: true, detail, log });
    const { response } = await dialog.showMessageBox({
      type: "warning",
      title: "Docker Desktop required",
      message,
      detail: advice,
      buttons,
      defaultId: 0,
      cancelId: buttons.length - 1,
      noLink: true,
    });
    if (buttons[response] === "Quit") return false;
    if (buttons[response] === "Get Docker Desktop") void shell.openExternal(DOCKER_DESKTOP_URL);
  }
}
