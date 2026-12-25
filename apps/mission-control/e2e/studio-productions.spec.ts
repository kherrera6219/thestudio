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
  let failNextTurn = false;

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
                  uri: "s3://media/take.mp4",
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
      const { message, answers } = route.request().postDataJSON() as {
        message: string;
        answers: Record<string, string>;
      };
      if (failNextTurn) {
        failNextTurn = false;
        return fulfillJson(route, 503, { detail: "The Producer is busy." });
      }
      const saved = (production.metadata.producer as { chat: unknown[] } | undefined)?.chat ?? [];
      const answered = Boolean(answers.audience);
      const reply = answered ? "Families it is. The brief is ready to lock." : "Lovely. Two of these are easy.";
      const questions = answered
        ? []
        : [
            {
              id: "audience",
              question: "Who is it for?",
              options: ["Families", "Young adults"],
              recommended_default: "Families",
              impact: "Sets the pace.",
            },
          ];
      const issues = answered ? [] : ["The audience is still open."];
      production = {
        ...production,
        brief: { ...production.brief, tone: "warm", ...answers },
        metadata: {
          ...production.metadata,
          producer: {
            chat: [...saved, { role: "user", content: message }, { role: "producer", content: reply }],
            questions,
            issues,
            source: "model",
            estimate: { total_usd: 12.5, planned_shots: 9, runtime_s: 75 },
          },
        },
      };
      return fulfillJson(route, 200, { reply, questions, brief: production.brief, brief_issues: issues, source: "model" });
    }
    if (path === `/v1/productions/${PID}/rights-review`) {
      production = {
        ...production,
        metadata: { ...production.metadata, rights_review: { clear: true, flags: [], phrase_flags: [] } },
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
  const idea = "A paper boat crosses a rainy city at night, warm and hopeful.";
  await page.getByRole("textbox", { name: "What do you want to make?" }).fill(idea);
  await page.getByRole("button", { name: "Start with the Producer" }).click();
  await expect(page).toHaveURL(/\/productions\/detail\?id=prod-e2e-001/);

  // The idea is already the first message, and the Producer answers with a choice to make.
  const conversation = page.getByRole("log", { name: "Producer conversation" });
  await expect(conversation.getByText(idea)).toBeVisible();
  await expect(conversation.getByText("Lovely. Two of these are easy.")).toBeVisible();
  await expect(page.getByText("The audience is still open.")).toBeVisible();
  await expect(page.getByRole("radio", { name: /Families/ })).toBeChecked();

  // A failed turn keeps the words in the box.
  failNextTurn = true;
  await page.getByLabel("Message to the Producer").fill("No dialogue, please.");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText("The Producer did not get that")).toBeVisible();
  await expect(page.getByLabel("Message to the Producer")).toHaveValue("No dialogue, please.");

  await page.getByRole("button", { name: "Send answer" }).click();
  await expect(conversation.getByText("Families it is. The brief is ready to lock.")).toBeVisible();

  // The conversation is saved with the production.
  await page.reload();
  await expect(conversation.getByText(idea)).toBeVisible();
  const talkA11y = await new AxeBuilder({ page }).analyze();
  expect(talkA11y.violations).toEqual([]);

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
  await expect(page.getByText("In production", { exact: true })).toBeVisible();
  await expect(page.getByText("Shooting", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /video take \(s1\)/ })).toBeVisible();

  // A filmed shot plays in the shot board while the rest is still being made.
  await page.getByRole("button", { name: "Watch shot s1" }).click();
  const shot = page.getByRole("group", { name: "Shot s1", exact: true });
  await expect(shot.locator("video")).toHaveAttribute("src", /\/assets\/asset-1\/content$/);
  await expect(shot.getByRole("link", { name: "Save video" })).toHaveAttribute("download", "Paper Boat - shot s1 take 1");
  // Only the desktop app can open another program.
  await expect(shot.getByRole("button", { name: "Open in my player" })).toHaveCount(0);
  await page.getByRole("button", { name: "Close shot s1" }).click();
  await expect(shot).toHaveCount(0);

  const lock = posted.find((entry) => entry.path === `/v1/productions/${PID}/lock-brief`);
  expect(lock?.body).toMatchObject({ cost_cap_usd: 20 });
  const turns = posted.filter((entry) => entry.path === `/v1/productions/${PID}/producer`);
  expect(turns.at(0)?.body).toMatchObject({ message: idea });
  expect(turns.at(-1)?.body).toMatchObject({ message: "Who is it for? Families", answers: { audience: "Families" } });

  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations).toEqual([]);
});

test("a shoot stopped at its cap carries on once the cap is raised", async ({ page }) => {
  let production: MockProduction = {
    ...baseProduction("in_production"),
    cost_actual_usd: 19,
    metadata: {
      script: { status: "ready" },
      pipeline: {
        status: "shoot_stopped_at_cap",
        shoot: { stop_reason: "this $4.00 job would pass the production's $20.00 cap ($19.00 spent)" },
      },
    },
  };
  const approvals: unknown[] = [];
  await page.route("**/api/gateway/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api\/gateway/, "");
    if (path === `/v1/productions/${PID}/approve-estimate`) {
      const body = route.request().postDataJSON() as { cost_cap_usd: number };
      approvals.push(body);
      production = { ...production, cost_cap_usd: body.cost_cap_usd };
      return fulfillJson(route, 200, production);
    }
    if (path === `/v1/productions/${PID}`) {
      return fulfillJson(route, 200, production);
    }
    if (path === `/v1/productions/${PID}/produce`) {
      return fulfillJson(route, 200, { production_id: PID, status: "in_production", running: false, pipeline: {}, qc: {}, render: {} });
    }
    if (path === `/v1/productions/${PID}/assets`) {
      return fulfillJson(route, 200, { assets: [] });
    }
    return fulfillJson(route, 404, { detail: "not mocked" });
  });

  await page.goto(`/productions/detail?id=${PID}`);
  await expect(page.getByText("The spending cap stopped the shoot")).toBeVisible();
  const raise = page.getByRole("button", { name: "Raise the cap" });
  await expect(raise).toBeDisabled();
  await page.getByLabel("Approved cap (USD)").fill("30");
  await raise.click();
  await expect(page.getByText("The spending cap stopped the shoot")).toBeHidden();
  await expect(page.getByRole("button", { name: "Carry on" })).toBeVisible();
  expect(approvals).toEqual([expect.objectContaining({ cost_cap_usd: 30 })]);
});

test("nothing is filmed without a reference picture until a person says so", async ({ page }) => {
  const production: MockProduction = {
    ...baseProduction("in_production"),
    metadata: {
      script: { status: "ready" },
      pipeline: {
        status: "needs_decision",
        shoot: {
          status: "needs_decision",
          decisions: [
            { reference: "character:mara", missing: true, remake: false, reason: "The image service did not answer." },
            { reference: "location:workshop", missing: true, remake: true, reason: "Its picture is no longer in storage." },
          ],
        },
      },
    },
  };
  const runs: unknown[] = [];
  await page.route("**/api/gateway/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api\/gateway/, "");
    if (path === `/v1/productions/${PID}`) {
      return fulfillJson(route, 200, production);
    }
    if (path === `/v1/productions/${PID}/produce`) {
      if (route.request().method() === "POST") {
        runs.push(route.request().postDataJSON());
      }
      return fulfillJson(route, 200, { production_id: PID, status: "in_production", running: false, pipeline: {}, qc: {}, render: {} });
    }
    if (path === `/v1/productions/${PID}/assets`) {
      return fulfillJson(route, 200, { assets: [] });
    }
    return fulfillJson(route, 404, { detail: "not mocked" });
  });

  await page.goto(`/productions/detail?id=${PID}`);
  await expect(page.getByText("Some reference pictures are missing")).toBeVisible();
  await expect(page.getByRole("list", { name: "Missing references" })).toContainText("The image service did not answer.");
  // "Carry on" would only stop here again.
  await expect(page.getByRole("button", { name: "Carry on" })).toHaveCount(0);

  await page.getByRole("button", { name: "Try again" }).click();
  await expect.poll(() => runs.length).toBe(1);
  await page.getByRole("button", { name: "Film without them" }).click();
  await expect.poll(() => runs.length).toBe(2);
  expect(runs).toEqual([
    { redo_references: ["location:workshop"] },
    { film_without: ["character:mara", "location:workshop"] },
  ]);
});
