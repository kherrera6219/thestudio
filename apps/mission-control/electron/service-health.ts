/**
 * What runs on this PC, asked from Docker itself, so that a stopped service can be named
 * while the whole studio is down. Imports nothing from `electron`.
 */
import fs from "fs";

import type { DriveSpace, ServiceState, ServiceStates } from "../app/lib/electron-bridge";
import { COMPOSE_PROJECT } from "./factory-stack";
import { runCommand, type RunResult } from "./run-command";

export type { ServiceState, ServiceStates } from "../app/lib/electron-bridge";

/** Every service of deploy/docker-compose.yaml, in the order they start, and its plain name. */
export const SERVICE_LABELS: Record<string, string> = {
  postgres: "The database",
  pgbouncer: "The database's doorkeeper",
  redis: "The live-update store",
  "object-store": "The media store",
  "protocol-bus-mcp": "The crew's message bus",
  "render-worker": "The film renderer",
  orchestrator: "The studio service",
  "api-gateway": "The gateway",
  "mission-control": "The console",
  dashboard: "The status page",
  jaeger: "The tracing service",
};

const ANSWER_MS = 10_000;
// Backticks: Windows would need the double quotes escaped.
const FORMAT = "{{.Label `com.docker.compose.service`}}\t{{.State}}\t{{.Status}}";
const ARGS = [
  "ps", "--all", "--no-trunc",
  "--filter", `label=com.docker.compose.project=${COMPOSE_PROJECT}`,
  "--filter", "label=com.docker.compose.oneoff=False",
  "--format", FORMAT,
];

type Ask = (args: string[]) => Promise<RunResult>;
const docker: Ask = (args) => runCommand("docker", args, { timeoutMs: ANSWER_MS });

type Found = Pick<ServiceState, "state" | "detail">;

/** `state` is Docker's one word; `status` is its sentence, such as "Exited (1) 2 minutes ago". */
export function readState(state: string, status: string): Found {
  if (state === "restarting") return { state: "unhealthy", detail: "It keeps stopping and starting again." };
  if (state === "running") {
    if (status.includes("(health: starting)")) return { state: "starting", detail: "It has just started." };
    if (status.includes("(unhealthy)")) return { state: "unhealthy", detail: "It runs, but does not answer properly." };
    return { state: "running", detail: null };
  }
  if (state === "paused") return { state: "stopped", detail: "It is paused." };
  const code = /^Exited \((\d+)\)/.exec(status)?.[1];
  return { state: "stopped", detail: code && code !== "0" ? `It ended with exit code ${code}.` : null };
}

const every = (found: (service: string) => Found): ServiceState[] =>
  Object.entries(SERVICE_LABELS).map(([service, label]) => ({ service, label, ...found(service) }));

/** What Docker says about each service. Never fails: without Docker, everything is stopped. */
export async function readServiceStates(ask: Ask = docker): Promise<ServiceStates> {
  const answer = await ask(ARGS);
  if (answer.missing) return { docker: "missing", services: every(() => ({ state: "missing", detail: null })) };
  if (answer.code !== 0) return { docker: "stopped", services: every(() => ({ state: "stopped", detail: null })) };
  const seen = new Map<string, Found>();
  for (const line of answer.output.split(/\r?\n/)) {
    const [service, state, status = ""] = line.split("\t");
    // Docker's warnings are in the same output, and have no tabs.
    if (state) seen.set(service.trim(), readState(state.trim(), status.trim()));
  }
  return { docker: "running", services: every((service) => seen.get(service) ?? { state: "missing", detail: null }) };
}

/** The drive that holds `folder`: what the person may still use, and its size. */
export async function readDrive(folder: string): Promise<DriveSpace | null> {
  try {
    const { bavail, blocks, bsize } = await fs.promises.statfs(folder);
    return { freeBytes: bavail * bsize, totalBytes: blocks * bsize };
  } catch {
    return null;
  }
}
