/** What the app asks the studio's gateway. */
import fs from "fs";

import { gatewayBaseUrl, parseEnvText } from "./factory-stack";
import { healthAnswer, type HealthAnswer } from "./health-source";
import { secretCipher, userDataEnvPath } from "./installation";
import { readBackendEnv } from "./secrets";
import { studioWork, type StudioWork } from "./stack-version";

const GATEWAY_READYZ_URL =
  process.env.MISSION_CONTROL_GATEWAY_READYZ_URL?.trim() || "http://localhost:8200/readyz";

function gatewayReadyzUrl(): string {
  if (process.env.MISSION_CONTROL_GATEWAY_READYZ_URL?.trim()) return GATEWAY_READYZ_URL;
  const envPath = userDataEnvPath();
  if (!fs.existsSync(envPath)) return GATEWAY_READYZ_URL;
  return `${gatewayBaseUrl(parseEnvText(fs.readFileSync(envPath, "utf-8")))}/readyz`;
}

/** What the gateway says: ready, up but waiting for something it needs, or nothing. */
export async function gatewayState(): Promise<{ state: "ready" | "waiting" | "silent"; answer: unknown }> {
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
export async function gatewayAnswer(): Promise<unknown> {
  const { state, answer } = await gatewayState();
  return state === "ready" ? answer : null;
}

export async function askGateway(route: string, key: string, method = "GET"): Promise<unknown> {
  const backend = readBackendEnv(userDataEnvPath(), secretCipher);
  const response = await fetch(`${gatewayBaseUrl(backend)}${route}`, {
    method,
    headers: { "X-API-Key": backend[key] ?? "" },
    signal: AbortSignal.timeout(30_000),
  });
  if (!response.ok) throw new Error(`the gateway answered ${response.status}`);
  return response.json();
}

export async function readHealth(): Promise<HealthAnswer | null> {
  return healthAnswer(await askGateway("/v1/operations/health", "INTERNAL_SERVICE_API_KEY"));
}

export async function isBackendReady(): Promise<boolean> {
  return (await gatewayState()).state === "ready";
}

/** Whether the running services are working on a production. */
export async function currentWork(): Promise<StudioWork> {
  try {
    return studioWork(await askGateway("/v1/operations/agents", "INTERNAL_SERVICE_API_KEY"));
  } catch {
    return "unknown";
  }
}
