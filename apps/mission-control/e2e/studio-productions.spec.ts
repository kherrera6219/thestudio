/**
 * studio-productions.spec.ts (theStudio build-out PR 9)
 *
 * Runs the console side of a production with the gateway mocked: create it,
 * talk to the Producer, lock the brief with a cap, write the script, start the
 * run, and see the shot board, cost meter and asset library.
 */
import { expect, test, type Route } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

import { attachOperatorSession } from "./test-helpers";

async function fulfillJson(route: Route, status: number, body: unknown): Promise<void> {
  await route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

const PID = "prod-e2e-001";

type MockProduction = {
  status: string;
  brief: Record<string, unknown>;
  metadata: Record<string, unknown>;
  scenes: unknown[];
  [key: string]: unknown;
};

function baseProduction(status: string): MockProduction {
  return {
    production_id: PID,
    title: "Paper Boat",
    status,
    tier: "short",
    target_runtime_s: 75,
    cost_estimate_usd: status === "draft" ? null : 12.5,
    cost_cap_usd: status === "draft" ? null : 20,
    cost_actual_usd: status === "in_review" ? 9 : 0,
    cost_remaining_usd: null,
    updated_at: "2026-12-20T10:00:00.000Z",
    brief: { logline: "A paper boat crosses a rainy city.", content_type: "narrative", platforms: ["tiktok"] },
    metadata: {},
    scenes: [],
  };
}

test.beforeEach(async ({ page }) => {
  await attachOperatorSession(page);
});

test("a production goes from idea to a running shoot in the console", async ({ page }) => {
  let production = baseProduction("draft");
  const posted: Record<string, unknown>[] = [];

  await page.route("**/api/gateway/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api\/gateway/, "");
    const method = route.request().method();
    if (method === "POST") {
      posted.push({ path, body: route.request().postDataJSON() });
    }
    if (path === "/v1/productions" && method === "GET") {
      return fulfillJson(route, 200, { productions: [production] });
    }
    if (path === "/v1/productions" && method === "POST") {
      return fulfillJson(route, 201, production);
    }
    if (path === "/v1/studio/spend") {
      return fulfillJson(route, 200, {
        period: "2026-12",
        settled_usd: 4,
        reserved_usd: 1,
        settled_jobs: 2,
        open_jobs: 1,
        monthly_cap_usd: 100,
        remaining_usd: 95,
      });
    }
    if (path === `/v1/productions/${PID}` && method === "GET") {
      return fulfillJson(route, 200, production);
    }
    if (path === `/v1/productions/${PID}/status-sheet`) {
      const locked = production.status !== "draft";
      return fulfillJson(route, 200, {
        production_id: PID,
        title: "Paper Boat",
        stage: locked ? "The brief is locked; script and planning" : "The brief is being written",
        decided: locked ? ["Client: brief locked with a spend cap of $20.00"] : [],
        done: [],
        open: locked ? [{ by: "Script Editor", note: "The ending needs a clear last image" }] : [],
        next: [locked ? "Write the script" : "Finish the brief, clear the rights check, then the client locks it"],
      });
    }
    if (path === `/v1/productions/${PID}/assets`) {
      return fulfillJson(route, 200, {
        assets:
          production.status === "draft"
            ? []
            : [
                {
                  asset_id: "asset-1",
                  kind: "video",
                  role: "take",
                  shot_id: "s1",
                  uri: "x",
                  mime_type: "video/mp4",
                  duration_s: 4,
                  provider: "gemini",
                  model: "veo",
                  cost_usd: 1.5,
                  created_at: "2026-12-20T10:00:00.000Z",
                },
              ],
      });
    }
    if (path === `/v1/productions/${PID}/producer`) {
      production = { ...production, brief: { ...production.brief, tone: "warm" } };
      return fulfillJson(route, 200, {
        reply: "Lovely. Who is it for?",
        questions: [{ question: "Who is the audience?" }],
        brief: production.brief,
        brief_issues: ["audience is missing"],
        source: "model",
      });
    }
    if (path === `/v1/productions/${PID}/rights-review`) {
      production = {
        ...production,
        metadata: { rights_review: { clear: true, flags: [], phrase_flags: [] } },
      };
      return fulfillJson(route, 200, production.metadata.rights_review);
    }
    if (path === `/v1/productions/${PID}/lock-brief`) {
      production = { ...baseProduction("brief_locked"), metadata: production.metadata };
      return fulfillJson(route, 200, production);
    }
    if (path === `/v1/productions/${PID}/script`) {
      production = {
        ...production,
        scenes: [
          {
            id: "sc1",
            title: "Rain",
            shots: [
              {
                id: "s1",
                scene_id: "sc1",
                description: "The boat on a gutter stream",
                duration_s: 4,
                status: "planned",
                dialogue: "",
                characters: [],
                metadata: {},
              },
            ],
          },
        ],
      };
      return fulfillJson(route, 200, { status: "ready", storyboard: {}, estimate: { total_usd: 12.5 } });
    }
    if (path === `/v1/productions/${PID}/produce` && method === "POST") {
      production = { ...production, status: "in_production" };
      return fulfillJson(route, 202, { running: true, status: "in_production" });
    }
    if (path === `/v1/productions/${PID}/produce`) {
      return fulfillJson(route, 200, {
        production_id: PID,
        status: "in_production",
        running: true,
        pipeline: { status: "shooting" },
        qc: {},
        render: {},
      });
    }
    return fulfillJson(route, 404, { detail: "not mocked" });
  });

  await page.goto("/productions");
  await expect(page.getByRole("heading", { name: "Productions", exact: true })).toBeVisible();
  await expect(page.getByText("$95.00 left")).toBeVisible();
  await page.getByLabel("Working title").fill("Paper Boat");
  await page.getByRole("button", { name: "Start with the Producer" }).click();
  await expect(page).toHaveURL(/\/productions\/detail\?id=prod-e2e-001/);

  await page.getByLabel("Message to the Producer").fill("A paper boat in the rain, warm and hopeful.");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Lovely. Who is it for?")).toBeVisible();
  await expect(page.getByText("audience is missing")).toBeVisible();

  await page.getByRole("button", { name: "Run rights check" }).click();
  await expect(page.getByText(/No real people, brands or copyrighted work found/)).toBeVisible();

  await page.getByLabel("Spend cap (USD)").fill("20");
  await page.getByRole("button", { name: "Lock brief and cap" }).click();
  await expect(page.getByText("Brief locked", { exact: true })).toBeVisible();
  await expect(page.getByRole("list", { name: "Decided" })).toContainText("spend cap of $20.00");
  await expect(page.getByRole("list", { name: "Open notes" })).toContainText("Script Editor: The ending");

  await page.getByRole("button", { name: "Write script and storyboard" }).click();
  await expect(page.getByRole("cell", { name: "The boat on a gutter stream" })).toBeVisible();

  await page.getByRole("button", { name: "Make it" }).click();
  await expect(page.getByText("In production")).toBeVisible();
  await expect(page.getByText("shooting")).toBeVisible();
  await expect(page.getByRole("link", { name: /video take \(s1\)/ })).toBeVisible();

  const lock = posted.find((entry) => entry.path === `/v1/productions/${PID}/lock-brief`);
  expect(lock?.body).toMatchObject({ cost_cap_usd: 20 });

  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  expect(results.violations.filter((v) => v.impact === "critical")).toEqual([]);
});
