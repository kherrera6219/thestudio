// @vitest-environment node
import fs from "fs";
import os from "os";
import path from "path";

import { describe, expect, it } from "vitest";

import { COMPOSE_PROJECT } from "./factory-stack";
import type { RunResult } from "./run-command";
import { SERVICE_LABELS } from "../app/lib/service-names";
import { readDrive, readServiceStates, readState } from "./service-health";

const answering = (over: Partial<RunResult>) => {
  const asked: string[][] = [];
  const ask = async (args: string[]): Promise<RunResult> => {
    asked.push(args);
    return { code: 0, output: "", missing: false, timedOut: false, ...over };
  };
  return { ask, asked };
};

describe("what Docker says about the studio's services", () => {
  it("knows every service of the compose file", () => {
    const compose = fs.readFileSync(path.join(import.meta.dirname, "../../../deploy/docker-compose.yaml"), "utf-8");
    const services = compose.slice(compose.search(/^services:/m)).split(/^(?=\S)/m)[0];
    const names = [...services.matchAll(/^ {2}([a-z][a-z0-9-]*):\s*$/gm)].map((match) => match[1]);
    expect(names).toContain("orchestrator");
    expect(Object.keys(SERVICE_LABELS).sort()).toEqual(names.sort());
  });

  it("names the one that stopped and the one that is gone, of the installed studio only", async () => {
    const lines = Object.keys(SERVICE_LABELS)
      .filter((service) => service !== "jaeger" && service !== "render-worker")
      .map((service) => `${service}\t${service === "redis" ? "exited\tExited (137) 2 minutes ago" : "running\tUp 3 hours (healthy)"}`);
    const { ask, asked } = answering({ output: ["WARNING: something of Docker's", ...lines, ""].join("\r\n") });
    const { docker, services } = await readServiceStates(ask);
    expect(docker).toBe("running");
    expect(services.filter(({ state }) => state !== "running")).toEqual([
      { service: "redis", label: "The live-update store", state: "stopped", detail: "It ended with exit code 137." },
      { service: "render-worker", label: "The film renderer", state: "missing", detail: null },
    ]);
    // Jaeger is optional: not there is right. The status page is here, so it is shown.
    expect(services.map(({ service }) => service)).toContain("dashboard");
    expect(asked).toHaveLength(1);
    expect(asked[0]).toContain(`label=com.docker.compose.project=${COMPOSE_PROJECT}`);
  });

  it.each([
    [{ missing: true, code: null }, "missing", "missing"],
    [{ code: 1, output: "error during connect: the daemon is not running" }, "stopped", "stopped"],
    [{ code: null, timedOut: true }, "stopped", "stopped"],
  ])("still answers without Docker: %j", async (result, docker, state) => {
    const found = await readServiceStates(answering(result).ask);
    expect(found.docker).toBe(docker);
    expect(found.services).toHaveLength(Object.keys(SERVICE_LABELS).length - 2);
    expect(new Set(found.services.map((service) => service.state))).toEqual(new Set([state]));
  });

  it.each([
    ["running", "Up 3 hours", "running"],
    ["running", "Up 5 seconds (health: starting)", "starting"],
    ["running", "Up 3 hours (unhealthy)", "unhealthy"],
    ["restarting", "Restarting (1) 5 seconds ago", "unhealthy"],
    ["exited", "Exited (0) 2 days ago", "stopped"],
    ["created", "Created", "stopped"],
    ["paused", "Up 3 hours (Paused)", "stopped"],
  ])("reads %s, %s as %s", (state, status, expected) => {
    expect(readState(state, status).state).toBe(expected);
  });
});

it("reads the drive of a folder, and says so when it can't", async () => {
  const drive = await readDrive(os.tmpdir());
  expect(drive!.freeBytes).toBeGreaterThan(0);
  expect(drive!.totalBytes).toBeGreaterThanOrEqual(drive!.freeBytes);
  expect(await readDrive(path.join(os.tmpdir(), "not", "there"))).toBeNull();
});
