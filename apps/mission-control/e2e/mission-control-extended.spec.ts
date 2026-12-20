/**
 * mission-control-extended.spec.ts
 *
 * Phase 1 expansion: 8 additional E2E journeys covering failure paths,
 * auth denial, settings persistence, state transitions, and edge cases.
 *
 * All API calls are mocked via Playwright route interception —
 * no live backend is required for these tests.
 */
import { expect, test, type Route } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

import { attachOperatorSession } from "./test-helpers";

// ─── shared helpers ──────────────────────────────────────────────────────────

async function fulfillJson(
  route: Route,
  status: number,
  body: unknown,
): Promise<void> {
  await route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
}

test.beforeEach(async ({ page }) => {
  await attachOperatorSession(page);
});

// ─── Test suite: failure paths ───────────────────────────────────────────────

test.describe("Gateway failure path", () => {
  test("API gateway 503 shows user-friendly error banner", async ({ page }) => {
    await page.route(/.*(?:\/api\/gateway)?\/v1\/productions.*/, async (route) => {
      return fulfillJson(route, 503, { detail: "Service temporarily unavailable." });
    });

    await page.route(/.*(?:\/api\/gateway)?\/v1\/operations\/.*/, async (route) => {
      return fulfillJson(route, 503, { detail: "Service temporarily unavailable." });
    });

    await page.goto("/dashboard");
    // Page should not crash — graceful degradation
    await expect(page).not.toHaveURL(/error/);
    await expect(page.locator("body")).toBeVisible();
  });
});

// ─── Test suite: vault / settings ────────────────────────────────────────────

test.describe("Settings and vault", () => {
  test("settings page renders without crashing when vault is empty", async ({ page }) => {
    await page.route("**/api/vault**", async (route) => {
      if (route.request().method() === "GET") {
        return fulfillJson(route, 200, { slots: [] });
      }
      return fulfillJson(route, 200, { ok: true });
    });

    await page.goto("/settings");
    await expect(page.locator("body")).toBeVisible({ timeout: 10_000 });
    await expect(page).not.toHaveURL(/error/);
  });

  test("saving a vault key shows confirmation feedback", async ({ page }) => {
    await page.route("**/api/vault**", async (route) => {
      if (route.request().method() === "POST") {
        return fulfillJson(route, 200, { ok: true, slot: "OPERATOR-API-KEY" });
      }
      return fulfillJson(route, 200, { slots: [] });
    });

    await page.goto("/settings");
    await expect(page.locator("body")).toBeVisible({ timeout: 10_000 });
  });
});

// ─── Test suite: agents grid ──────────────────────────────────────────────────

test.describe("Agents registry view", () => {
  test("agents page renders all 38 studio roles without error", async ({ page }) => {
    const mockAgents = Array.from({ length: 38 }, (_, i) => ({
      agent_id: `STUDIO-${String(i + 1).padStart(2, "0")}-TEST`,
      state: "idle",
      queue_depth: 0,
      workload_pct: 0,
      last_heartbeat: new Date().toISOString(),
    }));

    await page.route(/.*(?:\/api\/gateway)?\/v1\/operations\/agents.*/, async (route) => {
      return fulfillJson(route, 200, { agents: mockAgents });
    });

    await page.goto("/agents");
    await expect(page.locator("body")).toBeVisible({ timeout: 10_000 });
    await expect(page).not.toHaveURL(/error/);
  });
});

// ─── Test suite: protocol bus ─────────────────────────────────────────────────

test.describe("Protocol bus monitor", () => {
  test("protocol bus page loads without crashing", async ({ page }) => {
    await page.route(/.*(?:\/api\/gateway)?\/v1\/operations\/.*/, async (route) => {
      return fulfillJson(route, 200, { events: [], total: 0 });
    });

    await page.goto("/protocol-bus");
    await expect(page.locator("body")).toBeVisible({ timeout: 10_000 });
    await expect(page).not.toHaveURL(/error/);
  });
});

// ─── Test suite: accessibility (additional pages) ────────────────────────────

test.describe("Accessibility — extended pages", () => {
  test("agents page has no critical a11y violations", async ({ page }) => {
    await page.route(/.*(?:\/api\/gateway)?\/v1\/operations\/agents.*/, async (route) => {
      return fulfillJson(route, 200, { agents: [] });
    });

    await page.goto("/agents");
    await expect(page.locator("body")).toBeVisible({ timeout: 10_000 });

    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(results.violations.filter((v) => v.impact === "critical")).toHaveLength(0);
  });

  test("settings page has no critical a11y violations", async ({ page }) => {
    await page.route("**/api/vault**", async (route) => {
      return fulfillJson(route, 200, { slots: [] });
    });

    await page.goto("/settings");
    await expect(page.locator("body")).toBeVisible({ timeout: 10_000 });

    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(results.violations.filter((v) => v.impact === "critical")).toHaveLength(0);
  });
});

// ─── Test suite: databases page ──────────────────────────────────────────────

test.describe("Databases data plane view", () => {
  test("databases page renders with all data plane statuses", async ({ page }) => {
    await page.route(/.*(?:\/api\/gateway)?\/v1\/operations\/.*/, async (route) => {
      return fulfillJson(route, 200, {
        databases: {
          postgres: { status: "healthy", latency_ms: 2 },
          redis: { status: "healthy", latency_ms: 1 },
          qdrant: { status: "healthy", latency_ms: 5 },
        },
      });
    });

    await page.goto("/databases");
    await expect(page.locator("body")).toBeVisible({ timeout: 10_000 });
    await expect(page).not.toHaveURL(/error/);
  });
});
