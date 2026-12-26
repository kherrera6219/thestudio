import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { defineConfig, devices } from "@playwright/test";

// The real console against a running stack in sample mode; nothing is mocked. Run
// `npm run build` first. Settings: LIVE_GATEWAY_URL, LIVE_CONSOLE_PORT and the stack's own
// INTERNAL_SERVICE_API_KEY.
const port = process.env.LIVE_CONSOLE_PORT ?? "3000";
const consoleUrl = `http://127.0.0.1:${port}`;

const consoleEnv: Record<string, string> = {};
for (const [key, value] of Object.entries(process.env)) {
  if (key !== "NO_COLOR" && typeof value === "string") {
    consoleEnv[key] = value;
  }
}
consoleEnv.MISSION_API_BASE_URL = process.env.LIVE_GATEWAY_URL ?? "http://127.0.0.1:8200";
// As the Compose stack and the desktop app run it: on this computer, without a sign-in.
consoleEnv.OPERATOR_SESSION_BYPASS = "true";
// An empty vault, so that no saved provider key can reach the studio.
consoleEnv.VAULT_DATA_PATH = path.join(mkdtempSync(path.join(tmpdir(), "live-console-")), "vault.json");

export default defineConfig({
  testDir: "./e2e",
  testMatch: ["**/live-film.spec.ts"],
  // A film takes minutes on a small machine.
  timeout: 15 * 60_000,
  expect: { timeout: 30_000 },
  workers: 1,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: consoleUrl,
    actionTimeout: 30_000,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: {
    command: `npm run start -- --hostname 127.0.0.1 --port ${port}`,
    env: consoleEnv,
    url: consoleUrl,
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: "pipe",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
