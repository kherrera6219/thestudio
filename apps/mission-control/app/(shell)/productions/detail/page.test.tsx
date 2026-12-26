import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DialogProvider } from "../../../components/dialog-provider";
import { AT, asset, production, scene, shot } from "../../../lib/test/fixtures";
import { later, refuse, serve } from "../../../lib/test/gateway";
import { address, push } from "../../../lib/test/navigation";
import type { StudioProductionDetail } from "../../../lib/api-client";
import type { VideoFileResult } from "../../../lib/electron-bridge";
import ProductionDetailPage from "./page";

const PATH = "/v1/productions/prod-1";

function open(over: Partial<StudioProductionDetail>, routes: Parameters<typeof serve>[0] = {}) {
  address.search = "id=prod-1";
  const server = serve({
    [`GET ${PATH}`]: production(over),
    [`GET ${PATH}/assets`]: { assets: [] },
    [`GET ${PATH}/status-sheet`]: () => refuse(404, "none"),
    ...routes,
  });
  render(<ProductionDetailPage />, { wrapper: DialogProvider });
  return server;
}

/** How the run stands, as GET /produce answers. */
const run = (over: object = {}) => ({
  production_id: "prod-1",
  status: "in_production",
  running: false,
  pipeline: { status: "shooting" },
  qc: {},
  render: {},
  ...over,
});

/** A slow step that runs, as the production shows it. */
const step = (kind: string, text = "", over: object = {}) => ({
  kind,
  step: null,
  started_at: AT,
  stop_requested_at: null,
  stop_now: false,
  waiting_for: 0,
  asked: { text, picked: false },
  ...over,
});
const started = (kind: string) => ({ production_id: "prod-1", kind, running: true, status: "started" });
const broken = (
  kind: string,
  how: "failed" | "interrupted" | "stopped",
  { error = "", text = "", picked = false } = {},
) => ({ kind, how, error, at: AT, asked: { text, picked }, request_id: "k7f3-92qd-4m8x" });

const scenes = [scene("scene-1", "The harbour", [shot("S1"), shot("S2")])];
const button = (name: string | RegExp) => screen.findByRole("button", { name });
const producer = () => screen.findByRole("region", { name: "Producer" });

afterEach(() => vi.restoreAllMocks());

describe("opening a production", () => {
  it("asks for one when the address names none", () => {
    serve({});
    render(<ProductionDetailPage />);
    expect(screen.getByText("No production selected")).toBeVisible();
    expect(screen.getByRole("link", { name: "Productions" })).toHaveAttribute("href", "/productions");
  });

  it("says it is loading, then shows the title and stage", async () => {
    const answer = later<unknown>();
    open({}, { [`GET ${PATH}`]: () => answer.promise });
    expect(screen.getByText("Loading the production...")).toBeVisible();
    answer.answer(production({ title: "Red Sky", status: "delivered" }));
    expect(await screen.findByRole("heading", { name: "Red Sky" })).toBeVisible();
    expect(within(screen.getByRole("list", { name: "Production stages" })).getAllByText("(done)")).toHaveLength(5);
  });

  it("shows why it could not be loaded", async () => {
    open({}, { [`GET ${PATH}`]: () => refuse(401, "Operator session expired") });
    expect(await screen.findByRole("alert")).toHaveTextContent("The production is unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Open Settings" }));
    expect(push).toHaveBeenCalledWith("/settings");
  });
});

describe("taking it out or throwing it away", () => {
  it("exports it as a zip, in the browser as a download", async () => {
    open({ title: 'Boat: "1"', status: "delivered" });
    const link = await screen.findByRole("link", { name: "Export production" });
    expect(link).toHaveAttribute("href", `/api/gateway${PATH}/export`);
    expect(link).toHaveAttribute("download", "Boat 1.zip");
  });

  it("says in the desktop app where the export was saved, or why it was not", async () => {
    const saveExport = vi.fn<() => Promise<VideoFileResult>>();
    window.electronAPI = { saveExport } as unknown as typeof window.electronAPI;
    open({});
    const save = await button("Export production");
    saveExport.mockResolvedValueOnce({ path: "C:\\Documents\\Paper Boat.zip" });
    await userEvent.click(save);
    expect(await screen.findByText("Saved to C:\\Documents\\Paper Boat.zip")).toBeVisible();
    expect(saveExport).toHaveBeenCalledWith({ productionId: "prod-1", name: "Paper Boat" });
    saveExport.mockResolvedValueOnce({ error: "The export broke off." });
    await userEvent.click(save);
    expect(await screen.findByRole("alert")).toHaveTextContent("The export broke off.");
    saveExport.mockResolvedValueOnce({ cancelled: true });
    await userEvent.click(save);
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("asks before it moves to the trash, and says why when it can't", async () => {
    const server = open({}, { [`DELETE ${PATH}`]: () => refuse(409, "the studio is still working on this production") });
    const move = await button("Move to trash");
    await userEvent.click(move);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(server.sent(`DELETE ${PATH}`)).toHaveLength(0);
    await userEvent.click(move);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Move to trash" }));
    expect(await screen.findByText(/^the studio is still working on this production\. Reference: \S+$/)).toBeVisible();
    expect(push).not.toHaveBeenCalledWith("/productions");
    server.set(`DELETE ${PATH}`, { days_left: 30 });
    await userEvent.click(move);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Move to trash" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/productions"));
  });

  it("shows more files when there are more", async () => {
    const many = Array.from({ length: 250 }, (_, n) => asset(`a${n}`));
    open(
      { status: "delivered" },
      {
        [`GET ${PATH}/assets`]: ({ query }) => {
          const from = Number(query.get("cursor") ?? 0);
          const to = from + Number(query.get("limit"));
          return { assets: many.slice(from, to), total: 250, next_cursor: to < 250 ? String(to) : null };
        },
      },
    );
    expect(await screen.findByText("The newest 200 of 250 files")).toBeVisible();
    await userEvent.click(await button("Show more"));
    await waitFor(() => expect(within(screen.getByRole("list", { name: "Assets" })).getAllByRole("listitem")).toHaveLength(250));
  });
});

describe("a draft: talking to the Producer", () => {
  const questions = [
    {
      id: "length",
      question: "How long?",
      options: ["Short (Recommended) — under 3 minutes", "Long"],
      recommended_default: "Short (Recommended) — under 3 minutes",
      impact: "Sets the cost.",
    },
    { id: "tone", question: "What tone?" },
  ];

  it("sends the idea typed on Home once, by itself", async () => {
    window.sessionStorage.setItem("studio-idea:prod-1", "A paper boat");
    const server = open({}, { [`POST ${PATH}/producer`]: { reply: "Lovely" } });
    await waitFor(() =>
      expect(server.sent(`POST ${PATH}/producer`)).toEqual([{ message: "A paper boat", answers: {} }]),
    );
    expect(window.sessionStorage.getItem("studio-idea:prod-1")).toBeNull();
  });

  it("sends the picked, typed and suggested answers", async () => {
    const server = open(
      { metadata: { producer: { chat: [{ role: "producer", content: "Two things." }], questions } } },
      { [`POST ${PATH}/producer`]: { reply: "ok" } },
    );
    const form = await screen.findByRole("form", { name: "Questions from the Producer" });
    expect(within(form).getByRole("radio", { name: /Short/ })).toBeChecked();
    await userEvent.click(within(form).getByRole("radio", { name: "Long" }));
    await userEvent.type(within(form).getByLabelText("Your own answer: What tone?"), "Warm");
    await userEvent.click(within(form).getByRole("button", { name: "Send answers" }));
    await waitFor(() =>
      expect(server.sent(`POST ${PATH}/producer`)).toEqual([
        { message: "How long? Long\nWhat tone? Warm", answers: { length: "Long", tone: "Warm" } },
      ]),
    );
  });

  it("lets the Producer decide with its own suggestions", async () => {
    const server = open(
      { metadata: { producer: { questions } } },
      { [`POST ${PATH}/producer`]: { reply: "ok" } },
    );
    await userEvent.click(await button("You decide the rest"));
    await waitFor(() =>
      expect(server.sent(`POST ${PATH}/producer`)).toEqual([
        {
          message: "Use your recommendations for the rest.",
          answers: { length: "Short (Recommended) — under 3 minutes" },
        },
      ]),
    );
  });

  it("shows the words while it thinks, and gives them back when they never got there", async () => {
    const answer = later<unknown>();
    open({ metadata: { producer: { source: "fallback" } } }, { [`POST ${PATH}/producer`]: () => answer.promise });
    const box = await screen.findByLabelText("Message to the Producer");
    expect(screen.getByText("The Producer is working from a checklist")).toBeVisible();
    await userEvent.type(box, "Make it rain{Enter}");
    expect(screen.getByRole("log")).toHaveTextContent("You: Make it rain");
    expect(screen.getByText("Thinking it through")).toBeVisible();
    expect(box).toHaveValue("");
    answer.answer(refuse(409, "The studio is busy"));
    expect(await screen.findByRole("alert")).toHaveTextContent("The studio is busy");
    expect(box).toHaveValue("Make it rain");
  });

  it("goes on thinking after a reload, and then shows the answer", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = open({ running_job: step("producer", "Make it rain") });
    expect(await screen.findByText("Thinking it through")).toBeVisible();
    expect(screen.getByRole("log")).toHaveTextContent("You: Make it rain");
    expect(screen.getByRole("button", { name: "Run rights check" })).toBeDisabled();
    const chat = [
      { role: "user" as const, content: "Make it rain" },
      { role: "producer" as const, content: "Rain it is." },
    ];
    server.set(`GET ${PATH}`, production({ metadata: { producer: { chat } } }));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await screen.findByText("Rain it is.")).toBeVisible();
    expect(screen.queryByText("Thinking it through")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run rights check" })).toBeEnabled();
  });

  it("says to a person who comes back why there is no answer, with their words in the box", async () => {
    open({ step_problem: broken("producer", "failed", { error: "No model answered", text: "Make it rain" }) });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The Producer did not get that");
    expect(alert).toHaveTextContent("No model answered. Reference: k7f3-92qd-4m8x");
    expect(screen.getByLabelText("Message to the Producer")).toHaveValue("Make it rain");
  });

  it("stops the Producer, and keeps what was picked on the cards", async () => {
    const saved = { producer: { questions } };
    const server = open({ metadata: saved }, { [`POST ${PATH}/stop`]: { ...step("producer"), stop_requested_at: AT, stop_now: true } });
    await userEvent.click(await screen.findByRole("radio", { name: "Long" }));
    server.set(`POST ${PATH}/producer`, () => {
      server.set(`GET ${PATH}`, production({ metadata: saved, running_job: step("producer", "How long? Long") }));
      return started("producer");
    });
    await userEvent.click(await button("Send answers"));
    await userEvent.click(await button("Stop"));
    expect(screen.queryByRole("form", { name: "Questions from the Producer" })).not.toBeInTheDocument();
    server.set(
      `GET ${PATH}`,
      production({
        metadata: saved,
        step_problem: broken("producer", "stopped", { text: "How long? Long", picked: true }),
      }),
    );
    await userEvent.click(within(screen.getByRole("dialog", { name: "Stop the Producer?" })).getByRole("button", { name: "Stop" }));
    expect(await screen.findByText(/The Producer stopped, as you asked/)).toBeVisible();
    expect(server.sent(`POST ${PATH}/stop`)).toEqual([{ now: true }]);
    expect(screen.getByRole("radio", { name: "Long" })).toBeChecked();
    expect(screen.getByLabelText("Message to the Producer")).toHaveValue("");
  });

  it("notices what another window started", async () => {
    const server = open({});
    await screen.findByLabelText("Message to the Producer");
    server.set(`GET ${PATH}`, production({ running_job: step("rights") }));
    act(() => void window.dispatchEvent(new Event("focus")));
    expect(await button("Checking...")).toBeDisabled();
    expect(screen.getByText("The check goes on if you close the page.")).toBeVisible();
  });
});

describe("a draft: the brief", () => {
  it("shows what is still open and what is needed", async () => {
    open({ metadata: { producer: { issues: ["Pick a length"] } } });
    expect(await screen.findByText("Needed before we can start")).toBeVisible();
    expect(screen.getByText("Pick a length")).toBeVisible();
    expect(screen.getByText("2 of 7 filled in")).toBeVisible();
    expect(screen.getByRole("button", { name: "Lock brief and cap" })).toBeDisabled();
  });

  it("runs the rights check, then locks the brief with the suggested cap", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const draft = { metadata: { producer: { estimate: { total_usd: 10, planned_shots: 6 } } } };
    const server = open(draft, {
      [`POST ${PATH}/rights-review`]: () => {
        server.set(`GET ${PATH}`, production({ ...draft, running_job: step("rights") }));
        return started("rights");
      },
      [`POST ${PATH}/lock-brief`]: () => {
        server.set(`GET ${PATH}`, production({ status: "brief_locked", cost_cap_usd: 12 }));
        return {};
      },
    });
    await userEvent.click(await button("Run rights check"));
    expect(await button("Checking...")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Lock brief and cap" })).toBeDisabled();
    server.set(
      `GET ${PATH}`,
      production({ metadata: { ...draft.metadata, rights_review: { clear: true } } }),
    );
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await screen.findByRole("status", { name: "Clear" })).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Use $12" }));
    expect(screen.getByLabelText("Spend cap (USD)")).toHaveValue(12);
    await userEvent.click(screen.getByRole("button", { name: "Lock brief and cap" }));
    expect(await button("Write script and storyboard")).toBeEnabled();
    expect(server.sent(`POST ${PATH}/lock-brief`)).toEqual([{ cost_cap_usd: 12 }]);
  });

  it("asks for a sign-off note when the rights check found problems, and shows a refusal", async () => {
    const server = open(
      {
        cost_cap_usd: 5,
        metadata: {
          rights_review: { clear: false, flags: [{ name: "Acme", reason: "a real brand" }], phrase_flags: ["in the style of"] },
        },
      },
      {
        [`POST ${PATH}/lock-brief`]: () =>
          refuse(422, { message: "The brief is not ready", brief_issues: ["No platform"], rights_issues: [] }),
      },
    );
    expect(await screen.findByText("Acme: a real brand")).toBeVisible();
    expect(screen.getByText("in the style of")).toBeVisible();
    await userEvent.type(screen.getByLabelText("Sign-off note"), " We own it ");
    await userEvent.click(screen.getByRole("button", { name: "Lock brief and cap" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("That step did not finish");
    expect(alert).toHaveTextContent("The brief is not ready: No platform");
    expect(server.sent(`POST ${PATH}/lock-brief`)).toEqual([
      { cost_cap_usd: 5, rights_override_note: "We own it" },
    ]);
  });
});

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
    expect(screen.queryByRole("button", { name: "Make it" })).not.toBeInTheDocument();
    await userEvent.click(await button("Write script and storyboard"));
    expect(await button("Writing...")).toBeDisabled();
    cleanup();
    render(<ProductionDetailPage />, { wrapper: DialogProvider });
    expect(await button("Writing...")).toBeDisabled();
    expect(await producer()).toHaveTextContent("Right now: writing the script.");
    server.set(`GET ${PATH}`, production({ ...locked, cost_estimate_usd: 9, scenes }));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await button("Make it")).toBeEnabled();
    expect(await producer()).toHaveTextContent("The script is in: 2 shots, about $9.00 against your $20.00 cap");
    expect(server.sent(`POST ${PATH}/script`)).toHaveLength(1);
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
    await userEvent.click(await button("Make it"));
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

  const job = { kind: "pipeline", step: "filming the shots", started_at: AT };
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

  it("films again only what the person asks for when references were rejected", async () => {
    const server = open(
      shooting(
        decisions({ reference: "character:Mara", asset_id: "img 1", art_review: true, reason: "", issues: ["Six fingers"] }),
      ),
      stopped,
    );
    const rejected = await screen.findByRole("list", { name: "Rejected references" });
    expect(rejected).toHaveTextContent("Six fingers");
    expect(within(rejected).getByRole("link", { name: "character: Mara" })).toHaveAttribute(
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
      "location: Harbour: the file is gone",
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

describe("what was made", () => {
  const made = {
    status: "in_review",
    scenes: [
      scene("scene-1", "The harbour", [
          shot("S1", { dialogue: "Go!", metadata: { qc: { verdict: "pass", overall: 8.5 } } }),
          shot("S2", { narration: "It sailed.", duration_s: null, metadata: { qc: {} } }),
        ]),
    ],
  };
  const takes = [asset("t1"), asset("t2", { created_at: "2026-12-21T00:00:00Z", model: "omni-2" })];

  it("plays each shot's takes, newest first", async () => {
    const image = asset("i1", { kind: "image", role: "storyboard", shot_id: null, provider: null, model: null, duration_s: null });
    open(made, { [`GET ${PATH}/assets`]: ({ query }: { query: URLSearchParams }) => ({ assets: query.get("kind") ? takes : [image] }) });
    const board = await screen.findByRole("region", { name: "Shot board" });
    expect(board).toHaveTextContent("Passed 8.5/10");
    expect(board).toHaveTextContent("Not checked");
    expect(board).toHaveTextContent("Narrator: “It sailed.”");
    expect(within(board).queryByRole("button", { name: "Watch shot S2" })).not.toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Assets" })).toHaveTextContent("image storyboardMade by the studio$1.20");

    await userEvent.click(await within(board).findByRole("button", { name: "Watch shot S1" }));
    const player = screen.getByRole("group", { name: "Shot S1" });
    expect(within(player).getByLabelText("Shot S1, take 2")).toHaveAttribute(
      "src",
      `/api/gateway${PATH}/assets/t2/content`,
    );
    await userEvent.click(within(player).getByRole("button", { name: "Take 1" }));
    expect(within(player).getByText("Made with gemini / omni")).toBeVisible();
    expect(within(player).getByRole("link", { name: "Save video" })).toHaveAttribute(
      "download",
      expect.stringContaining("shot S1 take 1"),
    );
    await userEvent.click(within(board).getByRole("button", { name: "Close shot S1" }));
    expect(player).not.toBeInTheDocument();
  });

  it("shows the status sheet the crew reads", async () => {
    open(made, {
      [`GET ${PATH}/status-sheet`]: {
        production_id: "prod-1",
        title: "Paper Boat",
        stage: "Screening",
        decided: ["Blue palette"],
        done: [],
        open: [{ by: "Editor", note: "Trim S2" }],
        next: ["Approve"],
      },
    });
    expect(await screen.findByRole("list", { name: "Open notes" })).toHaveTextContent("Editor: Trim S2");
    expect(screen.getByRole("list", { name: "Decided" })).toHaveTextContent("Blue palette");
    expect(screen.queryByRole("list", { name: "Done so far" })).not.toBeInTheDocument();
  });

  it("saves the person's own choices as text, and says when it can't", async () => {
    const saved: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      saved.push(this.download);
    });
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => undefined }));
    const server = open(made, { [`GET ${PATH}/creative-record`]: { title: "Boat: one", text: "You chose blue." } });
    await userEvent.click(await button("Save as text"));
    await waitFor(() => expect(saved).toEqual(["Creative record Boat  one.txt"]));
    server.set(`GET ${PATH}/creative-record`, () => refuse(500, "no"));
    await userEvent.click(await button("Save as text"));
    expect(await screen.findByRole("alert")).toHaveTextContent("The record could not be loaded");
  });

  it("says a cancelled production is over", async () => {
    open({ status: "cancelled" });
    expect(await producer()).toHaveTextContent("Nothing more will be made or spent on it.");
    expect(screen.queryByRole("list", { name: "Production stages" })).not.toBeInTheDocument();
  });
});
