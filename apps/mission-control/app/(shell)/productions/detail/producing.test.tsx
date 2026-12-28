/** The page of a production from its locked brief to the finished cut. */
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DialogProvider } from "../../../components/dialog-provider";
import { AT, production } from "../../../lib/test/fixtures";
import { refuse } from "../../../lib/test/gateway";
import { broken, button, open, PATH, producer, run, scenes, started, step } from "../../../lib/test/production-page";
import type { StudioProductionDetail } from "../../../lib/api-client";
import ProductionDetailPage from "./page";

afterEach(() => vi.restoreAllMocks());

describe("after the brief is locked", () => {
  const locked = { status: "brief_locked", cost_cap_usd: 20 };
  const writing = step("script", "", { step: "writing the script" });

  it("writes the script and says so while it does, also after a reload", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = open(locked, {
      [`POST ${PATH}/script`]: () => {
        server.set(`GET ${PATH}`, production({ ...locked, running_job: writing }));
        return started("script");
      },
    });
    expect(await screen.findByText(/No shots yet/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Start filming" })).not.toBeInTheDocument();
    await userEvent.click(await button("Write script and storyboard"));
    expect(await button("Writing...")).toBeDisabled();
    cleanup();
    render(<ProductionDetailPage />, { wrapper: DialogProvider });
    expect(await button("Writing...")).toBeDisabled();
    expect(await producer()).toHaveTextContent("Right now: writing the script.");
    server.set(`GET ${PATH}`, production({ ...locked, cost_estimate_usd: 9, scenes }));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await button("Start filming")).toBeEnabled();
    expect(await producer()).toHaveTextContent("The script is in: 2 shots, about $9.00 against your $20.00 cap");
    expect(server.sent(`POST ${PATH}/script`)).toHaveLength(1);
  });

  it("shows how far the writers are, with a clock that ticks", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime("2026-12-28T06:00:00Z");
    const job = {
      ...writing,
      started_at: "2026-12-28T05:57:55Z",
      progress: { percent: 42, since: "2026-12-28T05:59:30Z" },
      crew: [
        {
          agents: ["Director"],
          doing: "planning the film",
          started_at: "2026-12-28T05:57:55Z",
          finished_at: "2026-12-28T05:59:30Z",
          usual_s: 120,
        },
        {
          agents: ["Head Writer"],
          doing: "writing the script",
          started_at: "2026-12-28T05:59:30Z",
          finished_at: null,
          usual_s: 90,
        },
      ],
    };
    open({ ...locked, running_job: job });
    expect(await screen.findByRole("progressbar", { name: "Script progress" })).toHaveValue(42);
    expect(screen.getByText("About 42%")).toBeVisible();
    expect(screen.getByText(/^Working for 2 min \d s\.$/)).toBeVisible();
    const crew = within(screen.getByRole("list", { name: "What the crew is doing" })).getAllByRole("listitem");
    expect(crew[0]).toHaveTextContent("Director finished planning the film (1 min 35 s)");
    expect(crew[1]).toHaveTextContent(/^Head Writer is writing the script \(3\d s so far, usually about 1.5 min\)$/);
    expect(screen.queryByText(/longer than usual/)).not.toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(4 * 60_000));
    expect(screen.getByText(/longer than usual/)).toBeVisible();
  });

  it("shows the time alone when the studio can't say how far it is", async () => {
    open({ ...locked, running_job: writing });
    expect(await screen.findByText(/^Working for /)).toBeVisible();
    expect(screen.queryByRole("progressbar", { name: "Script progress" })).not.toBeInTheDocument();
  });

  it("stops the writing when asked, and does not call that a failure", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = open(
      { ...locked, running_job: writing },
      { [`POST ${PATH}/stop`]: { ...writing, stop_requested_at: AT, stop_now: false, waiting_for: 0 } },
    );
    await userEvent.click(await button("Stop"));
    const dialog = screen.getByRole("dialog", { name: "Stop writing?" });
    expect(dialog).toHaveTextContent("The unfinished script is not kept");
    await userEvent.click(within(dialog).getByRole("button", { name: "Stop" }));
    expect(await screen.findByText(/Stopping…/)).toBeVisible();
    expect(server.sent(`POST ${PATH}/stop`)).toEqual([{ now: false }]);
    server.set(`GET ${PATH}`, production({ ...locked, step_problem: broken("script", "stopped") }));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await screen.findByText(/The unfinished script was not kept/)).toBeVisible();
    expect(screen.queryByText(/That step did not finish/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stop now" })).not.toBeInTheDocument();
    expect(await button("Write script and storyboard")).toBeEnabled();
  });

  it.each([
    ["failed" as const, "No model answered", /No model answered/],
    ["interrupted" as const, "theStudio was shut down", /broke off before it was done \(theStudio was shut down\)/],
  ])("says to a person who comes back that the writing %s", async (how, error, words) => {
    open({ ...locked, step_problem: broken("script", how, { error }) });
    expect(await screen.findByText(words)).toBeVisible();
    expect(await button("Write script and storyboard")).toBeEnabled();
  });

  it("starts the shoot", async () => {
    const server = open(
      { status: "brief_locked", cost_cap_usd: 20, scenes },
      {
        [`POST ${PATH}/produce`]: () => {
          server.set(`GET ${PATH}`, production({ status: "in_production", cost_cap_usd: 20, scenes }));
          return { running: true, status: "in_production" };
        },
        [`GET ${PATH}/produce`]: run({ running: true }),
      },
    );
    await userEvent.click(await button("Start filming"));
    expect(await screen.findByText(/We're shooting/)).toBeVisible();
    expect(server.sent(`POST ${PATH}/produce`)).toEqual([{}]);
    expect(screen.getByText("Shooting")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Carry on" })).not.toBeInTheDocument();
  });

  it("holds an estimate over the cap until the person raises it", async () => {
    const server = open(
      {
        status: "brief_locked",
        cost_cap_usd: 10,
        scenes,
        metadata: { cost_hold: {}, script: { status: "needs_approval" } },
      },
      { [`POST ${PATH}/approve-estimate`]: {} },
    );
    expect(await screen.findByText(/The shot list costs more than the cap/)).toBeVisible();
    const cap = screen.getByLabelText("Approved cap (USD)");
    expect(cap).toHaveValue(10);
    await userEvent.clear(cap);
    await userEvent.type(cap, "25");
    await userEvent.click(screen.getByRole("button", { name: "Approve estimate" }));
    await waitFor(() => expect(server.sent(`POST ${PATH}/approve-estimate`)).toEqual([{ cost_cap_usd: 25 }]));
  });

  it("shows the plan the script follows, with a warning for facts nobody searched", async () => {
    open({
      status: "brief_locked",
      scenes,
      metadata: {
        direction: {
          set_aside: "The Director changed course.",
          plan: { vision: "Small against big", beats: [{ title: "Launch", purpose: "She lets go" }], pacing: "Slow" },
          style_guide: { palette: "Blue" },
          audience: { hook: "Will it sink?", pacing: "", notes: [] },
          research: { facts: [{ fact: "Paper floats", source: "a book" }], searched: false },
        },
        producer: { chat: [{ role: "user", content: "A boat please" }] },
      },
    });
    expect(await screen.findByText("Small against big")).toBeVisible();
    expect(screen.getByRole("list", { name: "Story beats" })).toHaveTextContent("Launch She lets go");
    expect(screen.getByText("Will it sink?")).toBeVisible();
    expect(screen.getByRole("list", { name: "Researched facts" })).toHaveTextContent("Paper floats (a book)");
    expect(screen.getByText(/check them yourself/)).toBeVisible();
    expect(screen.getByText("The plan was set aside")).toBeVisible();
    await userEvent.click(screen.getByText("How we got to the brief"));
    expect(screen.getByText("A boat please")).toBeVisible();
  });
});

describe("while it is in production", () => {
  const shooting = (metadata: object = {}, over: object = {}) => ({
    status: "in_production",
    cost_cap_usd: 10,
    cost_actual_usd: 9.5,
    scenes,
    metadata: metadata as StudioProductionDetail["metadata"],
    ...over,
  });
  const stopped = { [`GET ${PATH}/produce`]: run(), [`POST ${PATH}/produce`]: { running: true } };
  const decisions = (...items: object[]) => ({ pipeline: { shoot: { decisions: items } } });

  it("carries on after a stop", async () => {
    const server = open(shooting(), stopped);
    await userEvent.click(await button("Carry on"));
    await waitFor(() => expect(server.sent(`POST ${PATH}/produce`)).toEqual([{}]));
    expect(screen.getByText(/Close to the cap/)).toBeVisible();
    expect(screen.getByRole("progressbar", { name: "Share of the cap spent" })).toHaveValue(95);
  });

  it("says when the last run was interrupted, and carries on", async () => {
    const interrupted_run = {
      kind: "pipeline",
      step: "filming the shots",
      at: "2026-12-26T08:00:00Z",
      reason: "theStudio was shut down",
      message: "The last run was interrupted while filming the shots: theStudio was shut down.",
      request_id: "k7f3-92qd-4m8x",
    };
    // What an earlier run waited for no longer matters.
    const old = decisions({ reference: "location:Harbour", missing: true, reason: "no model answered" });
    const server = open({ ...shooting(old), interrupted_run }, stopped);
    const note = await screen.findByText(/It broke off while filming the shots/);
    expect(note).toHaveTextContent(/theStudio was shut down\). Nothing is lost; press Carry on.* Reference: k7f3-92qd-4m8x$/);
    expect(screen.getByText("The last run was interrupted")).toBeVisible();
    expect(screen.getByText(/we pick up from there/)).toBeVisible();
    expect(screen.queryByRole("list", { name: "Missing references" })).not.toBeInTheDocument();
    await userEvent.click(await button("Carry on"));
    await waitFor(() => expect(server.sent(`POST ${PATH}/produce`)).toEqual([{}]));
    expect(screen.queryByText("The last run was interrupted")).not.toBeInTheDocument();
  });

  const job = { kind: "pipeline", step: "filming the shots", started_at: AT, progress: null, crew: [] };
  const stopAsked = { ...job, stop_requested_at: AT, stop_now: false, waiting_for: 2 };
  const stoppedRun = {
    kind: "pipeline",
    step: "filming the shots",
    at: AT,
    by: "operator",
    now: false,
    open_orders: 2,
    message: "",
  };
  const agree = async (name: string) =>
    userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name }));

  it("stops after the clips that were sent, and carries on later", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const server = open(shooting({}, { running_job: job }), {
      ...stopped,
      [`GET ${PATH}/produce`]: run({ running: true }),
      [`POST ${PATH}/stop`]: stopAsked,
    });
    const stop = await button("Stop");
    await user.click(stop);
    const dialog = screen.getByRole("dialog", { name: "Stop after the current clips?" });
    expect(dialog).toHaveTextContent("Finished clips are kept. Clips already sent may still be charged.");
    await user.click(within(dialog).getByRole("button", { name: "Keep going" }));
    expect(server.sent(`POST ${PATH}/stop`)).toEqual([]);

    server.set(`GET ${PATH}`, production(shooting({}, { running_job: stopAsked })));
    await user.click(stop);
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Stop" }));
    const waiting = await screen.findByText(/Waiting for 2 jobs that were already sent/);
    expect(waiting).toHaveAttribute("aria-live", "polite");
    expect(server.sent(`POST ${PATH}/stop`)).toEqual([{ now: false }]);
    // The same button, so the keyboard focus stays on it.
    expect(await button("Stop now")).toHaveFocus();
    expect(screen.getByText(/Nothing new is started/)).toBeVisible();

    server.set(`GET ${PATH}/produce`, run());
    server.set(`GET ${PATH}`, production(shooting({}, { stopped_run: stoppedRun })));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await screen.findByText("Carry on makes only what is missing.")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Stop/ })).not.toBeInTheDocument();
    await user.click(await button("Carry on"));
    await waitFor(() => expect(server.sent(`POST ${PATH}/produce`)).toEqual([{}]));
  });

  it("gives up on the clips that were sent only after a second yes", async () => {
    const server = open(shooting({}, { running_job: stopAsked }), {
      [`GET ${PATH}/produce`]: run({ running: true }),
      [`POST ${PATH}/stop`]: { ...stopAsked, stop_now: true },
    });
    await userEvent.click(await button("Stop now"));
    expect(screen.getByRole("dialog")).toHaveTextContent("It is lost, and it counts at its estimated price");
    await agree("Stop now");
    expect(await screen.findByText("Stopping now…")).toBeVisible();
    expect(server.sent(`POST ${PATH}/stop`)).toEqual([{ now: true }]);
    expect(screen.queryByRole("button", { name: /^Stop/ })).not.toBeInTheDocument();
  });

  it.each([
    [1, "One job already sent was given up"],
    [2, "2 jobs already sent were given up"],
  ])("says what stopping at once lost (%i)", async (open_orders, words) => {
    open(shooting({}, { stopped_run: { ...stoppedRun, now: true, open_orders } }), stopped);
    expect(await screen.findByText(new RegExp(words))).toBeVisible();
  });

  it("says why it could not be stopped, but not when it had just ended", async () => {
    const server = open(shooting({}, { running_job: job }), {
      [`GET ${PATH}/produce`]: run({ running: true }),
      [`POST ${PATH}/stop`]: () => refuse(502, "The studio did not answer"),
    });
    await userEvent.click(await button("Stop"));
    await agree("Stop");
    expect(await screen.findByRole("alert")).toHaveTextContent("The studio did not answer");
    server.set(`POST ${PATH}/stop`, () => refuse(409, "nothing is running for this production"));
    await userEvent.click(await button("Stop"));
    await agree("Stop");
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("follows the run until the cut is ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = open(shooting(), { [`GET ${PATH}/produce`]: run({ running: true }) });
    expect(await screen.findByText(/We're shooting/)).toBeVisible();
    server.set(`GET ${PATH}/produce`, run({ status: "in_review" }));
    server.set(`GET ${PATH}`, production({ status: "in_review", scenes }));
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(await screen.findByRole("link", { name: "Open the screening room" })).toHaveAttribute("href", "/screening");
  });

  it("says when nobody but the rules looked at the script", async () => {
    const metadata = { script: { status: "ready", review: { approved: true, notes: [], checked_by: "rules" } } };
    open({ status: "brief_locked", cost_cap_usd: 20, scenes, metadata: metadata as never });
    expect(await screen.findByText("The Script Editor did not answer")).toBeVisible();
    expect(await button("Start filming")).toBeEnabled();
  });

  it("films with the first version of a picture when a person picks it", async () => {
    const earlier = { asset_id: "img 0", issues: ["Too few legs"] };
    const server = open(
      shooting(
        decisions({ reference: "character:Mara", asset_id: "img 1", art_review: true, reason: "", issues: ["Helmet floats"], earlier }),
      ),
      stopped,
    );
    const first = await screen.findByRole("radio", { name: "First version" });
    expect(screen.getByRole("radio", { name: "Second version" })).toBeChecked();
    expect(screen.getByRole("img", { name: "Character: Mara, first version" })).toHaveAttribute(
      "src",
      `/api/gateway${PATH}/assets/img%200/content`,
    );
    await userEvent.click(first);
    expect(first).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Film with the picked picture" }));
    await waitFor(() => expect(server.sent(`POST ${PATH}/produce`)).toEqual([{ use_pictures: ["img 0"] }]));
  });

  it("films again only what the person asks for when references were rejected", async () => {
    const server = open(
      shooting(
        decisions({ reference: "character:Mara", asset_id: "img 1", art_review: true, reason: "", issues: ["Six fingers"] }),
      ),
      stopped,
    );
    const rejected = await screen.findByRole("list", { name: "Rejected references" });
    expect(rejected).toHaveTextContent("Six fingers");
    expect(within(rejected).getByRole("link", { name: "Character: Mara, this picture" })).toHaveAttribute(
      "href",
      `/api/gateway${PATH}/assets/img%201/content`,
    );
    await userEvent.click(screen.getByRole("button", { name: "Make new versions" }));
    await waitFor(() =>
      expect(server.sent(`POST ${PATH}/produce`)).toEqual([{ redo_references: ["character:Mara"] }]),
    );
  });

  const missing = decisions(
    { reference: "location:Harbour", missing: true, remake: true, reason: "the file is gone" },
    { reference: "character:Mara", missing: true, reason: "no model answered" },
  );

  it("asks before it films without a missing reference", async () => {
    const server = open(shooting(missing), stopped);
    expect(await screen.findByRole("list", { name: "Missing references" })).toHaveTextContent(
      "Location: Harbour: the file is gone",
    );
    expect(screen.queryByRole("button", { name: "Carry on" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Film without them" }));
    await waitFor(() =>
      expect(server.sent(`POST ${PATH}/produce`)).toEqual([
        { film_without: ["location:Harbour", "character:Mara"] },
      ]),
    );
  });

  it("makes a lost reference again on a new try", async () => {
    const server = open(shooting(missing), stopped);
    await userEvent.click(await button("Try again"));
    await waitFor(() =>
      expect(server.sent(`POST ${PATH}/produce`)).toEqual([{ redo_references: ["location:Harbour"] }]),
    );
  });

  it("needs a higher cap after the production's own cap stopped it", async () => {
    const report = { pipeline: { error: "This would pass the production's $10.00 cap" } };
    const server = open(shooting(report), { ...stopped, [`POST ${PATH}/approve-estimate`]: {} });
    expect(await screen.findByText(/would go over the \$10.00 cap/)).toBeVisible();
    const raise = screen.getByRole("button", { name: "Raise the cap" });
    expect(raise).toBeDisabled();
    const cap = screen.getByLabelText("Approved cap (USD)");
    await userEvent.clear(cap);
    await userEvent.type(cap, "15");
    await userEvent.click(raise);
    await waitFor(() => expect(server.sent(`POST ${PATH}/approve-estimate`)).toEqual([{ cost_cap_usd: 15 }]));
  });

  it("says why when the video service accepts no order", async () => {
    const said = "Gemini answered 400: store=true is required";
    open(shooting({ pipeline: { status: "shoot_refused", shoot: { status: "refused", refusal: said } } }), stopped);
    expect(await screen.findByText(said)).toBeVisible();
    expect(screen.getByText(/We can't film right now/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Carry on" })).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeEnabled();
  });

  it("does not offer to raise this cap when the monthly one stopped it", async () => {
    open(shooting({ pipeline: { error: "This would pass the $50 monthly cap" } }), stopped);
    expect(await screen.findByText(/STUDIO_MONTHLY_CAP_USD/)).toBeVisible();
    expect(screen.queryByLabelText("Approved cap (USD)")).not.toBeInTheDocument();
  });

  it("sends the person to the screening room when notes wait", async () => {
    open(shooting(), { [`GET ${PATH}/produce`]: run({ notes_waiting: true }) });
    expect(await screen.findByRole("link", { name: "Open the screening room" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Carry on" })).not.toBeInTheDocument();
  });
});
