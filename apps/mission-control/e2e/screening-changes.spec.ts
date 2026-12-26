/**
 * Notes from the screening room become a priced list of changes, and nothing is
 * filmed until the client agrees to it. The gateway is mocked.
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";

import { attachOperatorSession } from "./test-helpers";

const PID = "prod-e2e-notes";
const NOTES = "Make 0:04 a sunset, it is too dark. Lose the last shot. Get a real orchestra.";

async function fulfillJson(route: Route, status: number, body: unknown): Promise<void> {
  await route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

const PLAN = {
  id: "chg-1",
  read_by: "Director",
  items: [
    {
      id: "c1",
      kind: "film",
      shot_id: "s2",
      shots: ["s2"],
      change: "The boat crosses the square at sunset, in warm light.",
      fields: { description: "A paper boat drifts across a flooded square at sunset." },
      other_usd: 0,
    },
    { id: "c2", kind: "leave_out", shot_id: "s3", shots: ["s3"], change: "The cut ends on the bridge.", fields: {}, other_usd: 0 },
    { id: "c3", kind: "film", shot_id: "s1", shots: ["s1"], change: "Brighter light at the kerb.", fields: {}, other_usd: 0 },
  ],
  not_done: [{ note: "Get a real orchestra", reason: "The studio generates its music. It can't record players." }],
  waiting: [],
  shot_costs: { s1: 3.2, s2: 3.2 },
  total_usd: 6.4,
};

async function mockStudio(page: Page, options: { left: number; failPlan?: boolean }) {
  const state = { status: "in_review", planned: false, busy: null as string | null, cap: 20, failPlan: options.failPlan };
  const posted: Array<{ path: string; body: Record<string, unknown> }> = [];
  const spent = 20 - options.left;
  const changes = () => ({
    production_id: PID,
    status: state.status,
    open_notes: state.status === "in_production" && !state.busy ? [{ at: "2026-12-24T10:00:00Z", notes: NOTES }] : [],
    plan: state.planned && !state.busy ? PLAN : null,
    budget: {
      cost_cap_usd: state.cap,
      spent_usd: spent,
      reserved_usd: 0,
      left_usd: state.cap - spent,
      monthly_left_usd: 80,
    },
    busy: state.busy,
  });
  const production = () => ({
    production_id: PID,
    title: "Paper Boat",
    status: state.status,
    tier: "short",
    target_runtime_s: 75,
    cost_estimate_usd: 12.5,
    cost_cap_usd: state.cap,
    cost_actual_usd: spent,
    cost_remaining_usd: state.cap - spent,
    updated_at: "2026-12-24T10:00:00.000Z",
    brief: { logline: "A paper boat crosses a rainy city.", content_type: "narrative", platforms: ["tiktok"] },
    metadata: {},
    scenes: [],
  });

  await page.route("**/api/gateway/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api\/gateway/, "");
    const method = route.request().method();
    if (method === "POST") {
      posted.push({ path, body: route.request().postDataJSON() as Record<string, unknown> });
    }
    if (path === "/v1/productions") {
      const wanted = url.searchParams.get("status");
      return fulfillJson(route, 200, { productions: !wanted || wanted.split(",").includes(state.status) ? [production()] : [] });
    }
    if (path.endsWith("/content")) {
      return route.fulfill({ status: 404, body: "" });
    }
    if (path === `/v1/productions/${PID}/masters`) {
      return fulfillJson(route, 200, {
        production_id: PID,
        status: state.status,
        revision: 1,
        reviews: state.status === "in_review" ? [] : [{ decision: "changes", notes: NOTES, by: "client", at: "2026-12-24T10:00:00Z" }],
        masters: [
          {
            asset_id: "m1",
            role: "master",
            created_at: "2026-12-24T09:00:00Z",
            metadata: {
              revision: 1,
              measurements: { duration_s: 12 },
              shots: ["s1", "s2", "s3"],
              shot_seconds: [4, 4, 4],
            },
          },
        ],
      });
    }
    if (path === `/v1/productions/${PID}/review`) {
      state.status = "in_production";
      return fulfillJson(route, 200, production());
    }
    if (path === `/v1/productions/${PID}/changes`) {
      if (method === "POST") {
        if (state.failPlan) {
          state.failPlan = false;
          return fulfillJson(route, 503, { detail: "The Director is busy." });
        }
        state.planned = true;
      }
      return fulfillJson(route, 200, changes());
    }
    if (path === `/v1/productions/${PID}/approve-estimate`) {
      state.cap = Number((route.request().postDataJSON() as { cost_cap_usd: number }).cost_cap_usd);
      return fulfillJson(route, 200, production());
    }
    if (path === `/v1/productions/${PID}/apply-changes`) {
      state.busy = "changes";
      return fulfillJson(route, 202, { running: true });
    }
    return fulfillJson(route, 404, { detail: "Not mocked" });
  });
  return {
    posted,
    finish: () => {
      state.busy = null;
      state.planned = false;
      state.status = "in_review";
    },
  };
}

async function sendBack(page: Page) {
  await page.goto("/screening");
  await page.getByRole("button", { name: /Paper Boat/ }).click();
  await page.getByLabel(/^Notes/).fill(NOTES);
  await page.getByRole("button", { name: /send back/i }).click();
}

test.beforeEach(async ({ page }) => {
  await attachOperatorSession(page);
  // The first-visit tour would cover the page.
  await page.addInitScript(() => window.localStorage.setItem("hgr-tour-seen-v1", "1"));
});

test("notes become priced changes, and only the agreed ones are made", async ({ page }) => {
  const studio = await mockStudio(page, { left: 9 });
  await sendBack(page);

  const plan = page.getByRole("region", { name: "Changes from your notes" });
  await expect(plan.getByText("Film again: s2")).toBeVisible();
  await expect(plan.getByText(/can't record players/)).toBeVisible();
  await expect(plan.getByText("Total: about $6.40")).toBeVisible();
  expect(studio.posted.some((call) => call.path.endsWith("/apply-changes"))).toBe(false);

  const axe = await new AxeBuilder({ page }).analyze();
  expect(axe.violations).toEqual([]);
  if (process.env.SCREENSHOT_DIR) {
    await plan.screenshot({ path: `${process.env.SCREENSHOT_DIR}/changes.png` });
  }

  await plan.getByRole("checkbox", { name: /Film again: s1/ }).uncheck();
  await expect(plan.getByText("Total: about $3.20")).toBeVisible();
  await plan.getByRole("button", { name: "Make these changes" }).click();
  await expect(page.getByText("The studio is working on it")).toBeVisible();
  expect(studio.posted.at(-1)).toEqual({
    path: `/v1/productions/${PID}/apply-changes`,
    body: { plan_id: "chg-1", items: ["c1", "c2"] },
  });

  studio.finish();
  await expect(page.getByRole("button", { name: /approve/i }).first()).toBeEnabled({ timeout: 12_000 });
  await expect(page.getByText("The studio is working on it")).toHaveCount(0);
});

test("changes past the cap need a higher cap first", async ({ page }) => {
  const studio = await mockStudio(page, { left: 5 });
  await sendBack(page);

  const plan = page.getByRole("region", { name: "Changes from your notes" });
  await expect(plan.getByLabel(/New cap for this production/)).toHaveValue("21.4");
  await plan.getByLabel(/New cap for this production/).fill("21");
  const agree = plan.getByRole("button", { name: "Raise the cap and make the changes" });
  await expect(agree).toBeDisabled();
  await plan.getByLabel(/New cap for this production/).fill("22");
  await agree.click();
  await expect(page.getByText("The studio is working on it")).toBeVisible();
  expect(studio.posted.slice(-2).map((call) => call.path.split("/").at(-1))).toEqual(["approve-estimate", "apply-changes"]);
  expect(studio.posted.at(-2)?.body.cost_cap_usd).toBe(22);
});

test("notes survive a plan that could not be made", async ({ page }) => {
  await mockStudio(page, { left: 9, failPlan: true });
  await sendBack(page);
  await expect(page.getByText("Your notes are waiting")).toBeVisible();
  await page.getByRole("button", { name: "Work out the changes" }).click();
  await expect(page.getByText("Total: about $6.40")).toBeVisible();
});

test("a list of changes never lands under another production", async ({ page }) => {
  const caps: Record<string, number> = { "prod-a": 20, "prod-b": 5 };
  const production = (id: string) => ({
    production_id: id,
    title: id === "prod-a" ? "Film A" : "Film B",
    status: "in_production",
    tier: "short",
    target_runtime_s: 75,
    cost_estimate_usd: 12,
    cost_cap_usd: caps[id],
    cost_actual_usd: caps[id] - 1,
    cost_remaining_usd: 1,
    updated_at: "2026-12-24T10:00:00.000Z",
    brief: { logline: "x", content_type: "narrative", platforms: ["tiktok"] },
    metadata: {},
    scenes: [],
  });
  const changes = (id: string, plan: unknown) => ({
    production_id: id,
    status: "in_production",
    open_notes: [{ at: "2026-12-24T10:00:00Z", notes: `Notes for ${id}` }],
    plan,
    budget: { cost_cap_usd: caps[id], spent_usd: caps[id] - 1, reserved_usd: 0, left_usd: 1, monthly_left_usd: 80 },
    busy: null,
  });
  let answer: () => void = () => undefined;
  const directorIsReading = new Promise<void>((resolve) => {
    answer = resolve;
  });
  const posted: string[] = [];
  await page.route("**/api/gateway/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api\/gateway/, "");
    const id = path.split("/")[3];
    if (route.request().method() === "POST") {
      posted.push(path);
    }
    if (path === "/v1/productions") {
      const listed = url.searchParams.get("status")?.split(",").includes("in_production");
      return fulfillJson(route, 200, { productions: listed ? [production("prod-a"), production("prod-b")] : [] });
    }
    if (path.endsWith("/masters")) {
      return fulfillJson(route, 200, { production_id: id, status: "in_production", revision: 1, reviews: [], masters: [] });
    }
    if (path.endsWith("/changes")) {
      if (route.request().method() === "POST") {
        await directorIsReading;
        return fulfillJson(route, 200, changes(id, PLAN));
      }
      return fulfillJson(route, 200, changes(id, null));
    }
    return fulfillJson(route, 404, { detail: "Not mocked" });
  });

  await page.goto("/screening");
  await page.getByRole("button", { name: "Film A" }).click();
  await page.getByRole("button", { name: "Work out the changes" }).click();
  await page.getByRole("button", { name: "Film B" }).click();
  // Film B can be worked on while the Director still reads Film A's notes.
  await expect(page.getByRole("button", { name: "Work out the changes" })).toBeEnabled();

  const answered = page.waitForResponse(
    (response) => response.url().includes("/prod-a/changes") && response.request().method() === "POST",
  );
  answer();
  await (await answered).finished();
  await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 300)));
  await expect(page.getByRole("button", { name: "Film B" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText(PLAN.items[0].change)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Raise the cap|Make these changes/ })).toHaveCount(0);
  expect(posted).toEqual(["/v1/productions/prod-a/changes"]);
});
