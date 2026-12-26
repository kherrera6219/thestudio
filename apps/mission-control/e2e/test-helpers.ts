import { createHmac, randomUUID } from "node:crypto";

import type { Page } from "@playwright/test";

const SESSION_TTL_SECONDS = 28_800;
const SESSION_COOKIE_NAME = "mission-control-operator-session";
const SESSION_SECRET =
  process.env.MISSION_CONTROL_SESSION_SECRET ??
  "mission-control-session-secret-for-tests";

function createOperatorSessionToken(nowMs = Date.now()): string {
  const issuedAt = Math.floor(nowMs / 1000);
  const payload = {
    v: 1 as const,
    sid: randomUUID(),
    iat: issuedAt,
    exp: issuedAt + SESSION_TTL_SECONDS,
  };
  const encodedPayload = Buffer.from(JSON.stringify(payload), "utf-8").toString("base64url");
  const signature = createHmac("sha256", SESSION_SECRET)
    .update(encodedPayload)
    .digest("base64url");
  return `${encodedPayload}.${signature}`;
}

export async function attachOperatorSession(page: Page): Promise<void> {
  const nowMs = Date.now();
  await page.context().addCookies([
    {
      name: SESSION_COOKIE_NAME,
      value: createOperatorSessionToken(nowMs),
      url: "http://127.0.0.1:3000",
      httpOnly: true,
      sameSite: "Strict",
      secure: false,
      expires: Math.floor(nowMs / 1000) + SESSION_TTL_SECONDS,
    },
  ]);
}

/** An answer of /v1/operations/health with something of every kind in it. */
export function studioHealth() {
  const at = new Date(Date.now() - 3 * 3_600_000).toISOString();
  const start = "Choose Start studio in the menu of theStudio's icon next to the clock. If this stays, restart Docker Desktop.";
  const item = (id: string, area: string, state: string, title: string, detail: string, more: object = {}) => ({
    id, area, state, title, detail, fix: null, since: null, ...more,
  });
  const service = (name: string, label: string) =>
    item(`service:${name}`, "services", "ok", `${label} is running`, "It answers.");
  return {
    checked_at: new Date().toISOString(),
    items: [
      item("service:orchestrator", "services", "ok", "The studio service is running", "Version 2.4.0.", { version: "2.4.0" }),
      item("service:api-gateway", "services", "ok", "The gateway is running", "Version 2.4.0.", { version: "2.4.0" }),
      service("postgres", "The database"),
      service("redis", "The live-update store"),
      item("service:render-worker", "services", "critical", "The film renderer does not answer", "No film can be put together without it.", { fix: start }),
      service("protocol-bus-mcp", "The crew's message bus"),
      service("object-store", "The media store"),
      item("disk", "disk", "warning", "The disk is filling up: 14.2 GB free", "Of 512 GB on the drive that holds the backups.", {
        fix: "Make room on that drive. In Settings, Finished films can delete media that films no longer use, and films in the trash can be deleted for good.",
      }),
      item("backup", "backups", "ok", "The backups are up to date", "The newest one was made 5 hours ago.", { since: at }),
      item("restore_test", "backups", "unknown", "No backup has been tested yet", "Once a week the studio tries its newest backup by itself.", {
        fix: "Open Settings, look at Backups, and choose Test now.",
      }),
      item("job:job-1", "jobs", "warning", "The shoot was cut short", "Nothing has run there since. What was finished before is kept.", {
        fix: "Open the film and start this step again.", since: at, production_id: "prod-1", request_id: "k7f3-92qd-4m8x",
      }),
      item("spend:prod-1", "spending", "warning", "A film is close to its cap", "$8.40 of $10.00 is spent or set aside.", {
        fix: "Open the film. When it stops at its cap, it asks whether to raise it.", production_id: "prod-1",
      }),
      item("errors", "errors", "warning", "2 errors in the past hour", "3 errors in the past day, since the studio started.", {
        fix: "If something you did failed, try it again. If it keeps failing, send the support file along with the newest reference number.",
        since: at, count: 3, references: ["k7f3-92qd-4m8x", "w5jb-h4de-4bec"],
      }),
    ],
  };
}
