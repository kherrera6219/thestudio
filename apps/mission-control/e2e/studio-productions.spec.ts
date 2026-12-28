/**
 * studio-productions.spec.ts (theStudio build-out PR 9)
 *
 * Runs the console side of a production with the gateway mocked: create it,
 * talk to the Producer, lock the brief with a cap, write the script, start the
 * run, and see the shot board, cost meter and asset library.
 */
import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

import { baseProduction, filmStudio, PID, type MockProduction } from "./film-studio";
import { answerStudio } from "./studio-mocks";
import { attachOperatorSession } from "./test-helpers";

const NOT_RUNNING = { production_id: PID, status: "in_production", running: false, pipeline: {}, qc: {}, render: {} };

test.beforeEach(async ({ page }) => {
  await attachOperatorSession(page);
});

test("a production goes from idea to a running shoot in the console", async ({ page }) => {
  const { posted, failNextTurn, setJob } = await filmStudio(page);

  await page.goto("/productions");
  await expect(page.getByRole("heading", { name: "Productions", exact: true })).toBeVisible();
  await expect(page.getByText("$95.00 left")).toBeVisible();
  const idea = "A paper boat crosses a rainy city at night, warm and hopeful.";
  await page.getByRole("textbox", { name: "What do you want to make?" }).fill(idea);
  await page.getByRole("button", { name: "Start with the Producer" }).click();
  await expect(page).toHaveURL(/\/productions\/detail\?id=prod-e2e-001/);

  // The idea is already the first message, and the Producer answers with a choice to make.
  const conversation = page.getByRole("log", { name: "Producer conversation" });
  await expect(conversation.getByText(idea)).toHaveCount(1);
  await expect(conversation.getByText("Lovely. Two of these are easy.")).toBeVisible();
  await expect(page.getByText("The audience is still open.")).toBeVisible();
  await expect(page.getByRole("radio", { name: /Families/ })).toBeChecked();

  // A failed turn keeps the words in the box.
  failNextTurn();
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

  await page.getByRole("button", { name: "Next: check the brief" }).click();
  await expect(page.getByText(/No real people, brands or copyrighted work found/)).toBeVisible();

  await page.getByLabel("Spend cap (USD)").fill("20");
  await expect(page.getByRole("button", { name: "Lock brief and cap" })).toBeEnabled();
  await page.getByRole("button", { name: "Next: lock it with a $20.00 cap" }).click();
  await expect(page.getByText("Brief locked", { exact: true })).toBeVisible();
  await expect(page.getByRole("list", { name: "Decided" })).toContainText("spend cap of $20.00");
  await expect(page.getByRole("list", { name: "Open notes" })).toContainText("Script Editor: The ending");

  // While the writers work, the page says how far they are and who does what.
  const ago = (seconds: number) => new Date(Date.now() - seconds * 1000).toISOString();
  setJob({
    kind: "script",
    step: "writing the script",
    started_at: ago(200),
    stop_requested_at: null,
    stop_now: false,
    waiting_for: 0,
    asked: { text: "", picked: false },
    progress: { percent: 47, since: ago(30) },
    crew: [
      { agents: ["Director"], doing: "planning the film", started_at: ago(200), finished_at: ago(41) },
      { agents: ["Head Writer"], doing: "writing the script", started_at: ago(30), finished_at: null },
    ],
  });
  await page.reload();
  await expect(page.getByRole("progressbar", { name: "Script progress" })).toBeVisible();
  await expect(page.getByRole("list", { name: "What the crew is doing" })).toContainText(
    "Head Writer is writing the script",
  );
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  setJob(null);
  await page.reload();

  await page.getByRole("button", { name: "Write script and storyboard" }).click();
  await expect(page.getByRole("cell", { name: "The boat on a gutter stream" })).toBeVisible();

  await page.getByRole("button", { name: "Start filming" }).click();
  await expect(page.getByText("In production", { exact: true })).toBeVisible();
  await expect(page.getByText("Shooting", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Video take (shot s1)" })).toBeVisible();

  // A filmed shot plays in the shot board while the rest is still being made.
  await page.getByRole("button", { name: "Watch shot s1" }).click();
  const shot = page.getByRole("group", { name: "Shot s1", exact: true });
  await expect(shot.locator("video")).toHaveAttribute("src", /\/assets\/asset-1\/content$/);
  await expect(shot.getByRole("link", { name: "Save video" })).toHaveAttribute(
    "download",
    "Paper Boat - shot s1 take 1",
  );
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
  await answerStudio(page, {
    [`GET /v1/productions/${PID}`]: () => production,
    [`GET /v1/productions/${PID}/produce`]: NOT_RUNNING,
    [`GET /v1/productions/${PID}/assets`]: { assets: [] },
    [`POST /v1/productions/${PID}/approve-estimate`]: (request) => {
      const body = request.postDataJSON() as { cost_cap_usd: number };
      approvals.push(body);
      production = { ...production, cost_cap_usd: body.cost_cap_usd };
      return production;
    },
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
            {
              reference: "location:workshop",
              missing: true,
              remake: true,
              reason: "Its picture is no longer in storage.",
            },
          ],
        },
      },
    },
  };
  const runs: unknown[] = [];
  await answerStudio(page, {
    [`GET /v1/productions/${PID}`]: production,
    [`GET /v1/productions/${PID}/produce`]: NOT_RUNNING,
    [`POST /v1/productions/${PID}/produce`]: (request) => {
      runs.push(request.postDataJSON());
      return NOT_RUNNING;
    },
    [`GET /v1/productions/${PID}/assets`]: { assets: [] },
  });

  await page.goto(`/productions/detail?id=${PID}`);
  await expect(page.getByText("Some reference pictures are missing")).toBeVisible();
  await expect(page.getByRole("list", { name: "Missing references" })).toContainText(
    "The image service did not answer.",
  );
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

test("the client reads why clips failed and says what happens with each one", async ({ page }) => {
  const sent: Record<string, unknown>[] = [];
  const order = {
    why: "The black ant is brown here, so it looks like the other one.",
    keep: "the arena, the light and how they walk",
    fix: "Make the armor of the ant on the left coal black with a red crest.",
    method: "change",
  };
  const shot = (id: string, over: object = {}) => ({
    ...{ shot_id: id, description: "Two ants meet", reason: "review", issues: ["the left ant is brown."] },
    ...{ ...order, note: "", has_clip: true, usd: 0.71, ...over },
  });
  const filmed = {
    id: "sc001-sh001",
    scene_id: "sc001",
    description: "Two ants meet",
    duration_s: 4,
    status: "rejected",
  };
  const scene = { id: "sc001", title: "Arena", shots: [{ ...filmed, dialogue: "", characters: [], metadata: {} }] };
  const plan = {
    ...{ production_id: PID, total_usd: 2.6, reviews_usd: 0.5, finishing_usd: 0.68, left_usd: 3, draft: null },
    ...{ monthly_left_usd: null, suggested_cap_usd: null, summary: "The ants change color between shots." },
    ...{ between_shots: [], film_notes: [], compare_problem: "", client_note: "" },
    left_out: [{ shot_id: "sc009-sh001", description: "A parade" }],
    shots: [
      shot("sc001-sh001"),
      shot("sc002-sh001", { reason: "new", issues: [], why: "", keep: "", fix: "", has_clip: false }),
    ],
  };
  await answerStudio(page, {
    [`GET /v1/productions/${PID}`]: { ...baseProduction("in_production"), cost_cap_usd: 12, scenes: [scene] },
    [`GET /v1/productions/${PID}/produce`]: NOT_RUNNING,
    [`GET /v1/productions/${PID}/assets`]: { assets: [] },
    [`POST /v1/productions/${PID}/fix-plan`]: plan,
    [`POST /v1/productions/${PID}/film-note`]: (request) => {
      sent.push(request.postDataJSON());
      return {};
    },
    [`POST /v1/productions/${PID}/shots/sc001-sh001/choice`]: (request) => {
      sent.push(request.postDataJSON());
      return {};
    },
  });

  await page.goto(`/productions/detail?id=${PID}`);
  const first = page.getByRole("list", { name: "Shots to film" }).getByRole("listitem").first();
  await expect(first).toContainText(order.why);
  await expect(first).toContainText(order.fix);
  const { violations } = await new AxeBuilder({ page }).exclude("nextjs-portal").analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((node) => node.target.join(" ")).join(", ")}`)).toEqual([]);
  await page.getByLabel("Your notes for shot sc001-sh001").fill("no brown at all");
  await first.getByRole("button", { name: "Change this clip" }).click();
  await page.getByLabel("Your notes for the whole film").fill("More rain");
  await page.getByRole("button", { name: "Save notes" }).click();
  await expect.poll(() => sent).toEqual([{ choice: "change", note: "no brown at all" }, { text: "More rain" }]);
});
