import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { DialogProvider } from "../../components/dialog-provider";
import type { StudioChange, StudioChanges, StudioFinalReview, StudioMaster, StudioMasters } from "../../lib/api-client";
import { AT, asset, master, production, productionList, scene, shot } from "../../lib/test/fixtures";
import { later, refuse, serve } from "../../lib/test/gateway";
import ScreeningPage from "./page";

const PATH = "/v1/productions/prod-1";

function masters(list: StudioMaster[], over: Partial<StudioMasters> = {}): StudioMasters {
  return { production_id: "prod-1", status: "in_review", masters: list, thumbnail: null, render: {}, reviews: [], final_review: null, ...over };
}

function changes(over: Partial<StudioChanges> = {}): StudioChanges {
  return {
    production_id: "prod-1",
    status: "in_production",
    open_notes: [],
    plan: null,
    budget: { cost_cap_usd: 10, spent_usd: 4, reserved_usd: 0, left_usd: 6, monthly_left_usd: null },
    busy: null,
    step_problem: null,
    ...over,
  };
}

function change(id: string, over: Partial<StudioChange> = {}): StudioChange {
  return { id, kind: "film", shot_id: "S1", shots: ["S1"], change: `Change ${id}`, fields: {}, other_usd: 0, ...over };
}

function plan(items: StudioChange[], over: object = {}) {
  return {
    id: "plan-1",
    read_by: "Director",
    items,
    not_done: [],
    waiting: [],
    shot_costs: { S1: 2, S2: 3 },
    total_usd: 0,
    ...over,
  };
}

function room(status: string, cuts: StudioMasters, routes: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    "GET /v1/productions": productionList([production({ status })]),
    [`GET ${PATH}`]: production({
      status,
      scenes: [scene("scene-1", "One", [shot("S1"), shot("S2", { duration_s: 6 })])],
    }),
    [`GET ${PATH}/masters`]: cuts,
    [`GET ${PATH}/acts`]: { production_id: "prod-1", acts: [], waiting_on: [] },
    [`GET ${PATH}/changes`]: changes({ status }),
    ...routes,
  });
  render(<ScreeningPage />, { wrapper: DialogProvider });
  return server;
}

/** Open the production by hand; one that waits for review opens by itself. */
async function pick() {
  await userEvent.click(await screen.findByRole("button", { name: "Paper Boat" }));
}

const button = (name: string | RegExp) => screen.findByRole("button", { name });
const notes = () => screen.findByLabelText("Notes for the studio");

describe("the list", () => {
  it("says when nothing can be screened yet", async () => {
    serve({ "GET /v1/productions": { productions: [] } });
    render(<ScreeningPage />);
    expect(screen.getByText("Loading productions...")).toBeVisible();
    expect(await screen.findByText("Nothing to screen yet")).toBeVisible();
  });

  it("finds any of many productions, and keeps playing the one that was picked", async () => {
    const films = Array.from({ length: 120 }, (_, n) =>
      production({ production_id: `p${n}`, title: `Film ${n}`, status: n === 0 ? "in_review" : "delivered" }),
    );
    room("in_review", masters([]), {
      "GET /v1/productions": productionList(films),
      "GET /v1/productions/p0/masters": masters([], { production_id: "p0" }),
    });
    expect(await screen.findByText("Showing 50 of 120")).toBeVisible();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search productions" }), "film 119");
    expect(await screen.findByText("1 production")).toBeVisible();
    expect(screen.getByRole("button", { name: "Film 119" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("No cut rendered yet")).toBeVisible();
    await userEvent.type(screen.getByRole("searchbox"), " none");
    expect(await screen.findByText("No production matches")).toBeVisible();
  });

  it("shows why it could not be loaded", async () => {
    serve({ "GET /v1/productions": () => refuse(500, null) });
    render(<ScreeningPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Service is temporarily unavailable.");
  });

  it("opens the cut that waits for a decision by itself", async () => {
    room("in_review", masters([master("m1")]));
    expect(await button("TikTok 9:16")).toBeVisible();
    expect(screen.getByRole("button", { name: "Paper Boat" })).toHaveAttribute("aria-pressed", "true");
  });

  it("says when a cut could not be loaded, or is not rendered yet", async () => {
    const server = room("in_production", masters([], { status: "in_production" }));
    server.set(`GET ${PATH}/masters`, () => refuse(500, "Storage is down"));
    await pick();
    expect(await screen.findByRole("alert")).toHaveTextContent("Storage is down");
  });
});

describe("watching a cut", () => {
  const full = master("m1", {
    shots: ["S1", "S2"],
    shot_seconds: [4, 6],
    chapters: [{ start_s: 65, title: "The storm" }],
    technical_issues: ["Too quiet"],
    captions_too_fast: ["Run now"],
    measurements: { integrated_lufs: -14 },
    provenance: { disclosure: { platform: "tiktok", label: "AI-generated", how: "Turn the label on." } },
  });

  it("jumps to a shot or chapter and shows what was measured", async () => {
    room("in_review", masters([full], { render: { chapter_issues: ["First chapter must start at 0:00"] } }));
    const timeline = await screen.findByRole("group", { name: "Shot timeline" });
    const video = document.querySelector("video")!;
    expect(video).toHaveAttribute("src", `/api/gateway${PATH}/assets/m1/content`);
    await userEvent.click(within(timeline).getByRole("button", { name: "S2" }));
    expect(video.currentTime).toBe(4);
    await userEvent.click(screen.getByRole("button", { name: "1:05 The storm" }));
    expect(video.currentTime).toBe(65);
    for (const words of ["-14 LUFS", "Too quiet", /“Run now”/, /First chapter must start/, "AI label: AI-generated"]) {
      expect(screen.getByText(words)).toBeVisible();
    }
    expect(screen.getByRole("link", { name: "View provenance" })).toHaveAttribute(
      "href",
      `/api/gateway${PATH}/masters/m1/provenance`,
    );
  });

  it("warns about a cut without provenance, and shows the crew's own review of this cut only", async () => {
    room(
      "in_review",
      masters([master("m2"), master("m1", { platform: "youtube", aspect_ratio: "16:9" })], {
        thumbnail: asset("th", { kind: "image", role: "thumbnail", metadata: { source: "storyboard" } }),
        final_review: {
          master_asset_id: "m1",
          status: "reviewed",
          director: { verdict: "needs_changes", summary: "Nearly there", notes: ["Trim the end"] },
          mix: { scores: { voice_clarity: 7 }, notes: ["Music is loud"], heard: false },
        },
        reviews: [{ decision: "changes", notes: "Too slow", reviewer: "me", at: AT, master_asset_id: "m0" }],
      }),
    );
    // The first one made is the one the crew reviewed, so it opens first.
    const crew = await screen.findByRole("region", { name: "Studio notes" });
    expect(crew).toHaveTextContent("Director: suggests changes");
    expect(crew).toHaveTextContent("Mix Reviewer: voice clarity 7/10 (picture only, the sound was not reviewed)");
    expect(screen.getByText("No provenance")).toBeVisible();
    expect(screen.getByText("Technical check passed.")).toBeVisible();
    expect(screen.getByRole("img", { name: "Episode thumbnail" })).toBeVisible();
    expect(screen.getByRole("list", { name: "Review history" })).toHaveTextContent("Too slow");
    await userEvent.click(screen.getByRole("button", { name: "TikTok 9:16" }));
    expect(screen.queryByRole("region", { name: "Studio notes" })).not.toBeInTheDocument();
  });

  it("warns about a logo that Legal saw in the cut", async () => {
    const logo = { kind: "brand", name: "a swoosh", reason: "on the trousers at 8 s" };
    const seen = (legal: StudioFinalReview["legal"]) =>
      masters([master("m1")], { final_review: { master_asset_id: "m1", status: "reviewed", legal } });
    room("in_review", seen({ clear: false, flags: [logo] }));
    expect(await screen.findByText("Legal: do not publish this cut yet")).toBeVisible();
    expect(screen.getByText("a swoosh: on the trousers at 8 s")).toBeVisible();
    cleanup();
    room("in_review", seen({ clear: true, flags: [] }));
    expect(await screen.findByText(/^Legal saw no logos/)).toBeVisible();
    cleanup();
    room("in_review", seen(null));
    expect(await screen.findByText(/^Legal did not look at the pictures/)).toBeVisible();
  });

  it("says when the crew did not review it", async () => {
    room(
      "in_review",
      masters([master("m1")], { final_review: { master_asset_id: "m1", status: "not_reviewed", reason: "no key" } }),
    );
    expect(await screen.findByText("The crew did not review this cut: no key.")).toBeVisible();
  });
});

describe("deciding", () => {
  it("approves the cut on screen", async () => {
    const server = room("in_review", masters([master("m1")]), { [`POST ${PATH}/review`]: production() });
    const approve = await button("Approve");
    server.set(`GET ${PATH}/masters`, masters([master("m1")], { status: "delivered" }));
    await userEvent.click(approve);
    expect(await screen.findByText("Decisions open when the production is in review.")).toBeVisible();
    expect(server.sent(`POST ${PATH}/review`)).toEqual([{ decision: "approve", notes: "", master_asset_id: "m1" }]);
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
  });

  it("does not send a cut back without a note", async () => {
    const server = room("in_review", masters([master("m1")]));
    await userEvent.click(await button("Send back with notes"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Write a note so the studio knows what to change.");
    expect(server.sent(`POST ${PATH}/review`)).toEqual([]);
  });

  it("keeps the note when the decision could not be saved", async () => {
    const saving = later<unknown>();
    room("in_review", masters([master("m1")]), { [`POST ${PATH}/review`]: () => saving.promise });
    await userEvent.type(await notes(), "Slower ending");
    await userEvent.click(await button("Send back with notes"));
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    saving.answer(refuse(409, "A render is running"));
    expect(await screen.findByRole("alert")).toHaveTextContent("A render is running");
    expect(await notes()).toHaveValue("Slower ending");
  });

  it("sends it back, then shows what the notes change and cost", async () => {
    const reading = later<unknown>();
    const server = room("in_review", masters([master("m1")]), {
      [`POST ${PATH}/review`]: production(),
      [`POST ${PATH}/changes`]: () => reading.promise,
    });
    await userEvent.type(await notes(), "Slower ending");
    server.set(`GET ${PATH}/masters`, masters([master("m1")], { status: "in_production" }));
    server.set(`GET ${PATH}/changes`, changes({ open_notes: [{ decision: "changes", at: AT, notes: "Slower ending" }] }));
    await userEvent.click(await button("Send back with notes"));
    await waitFor(() => expect(server.sent(`POST ${PATH}/changes`)).toEqual([{ notes: "" }]));
    server.set(`GET ${PATH}/changes`, changes({ plan: plan([change("a")]) }));
    reading.answer(changes({ plan: plan([change("a")]) }));
    expect(await screen.findByText("Total: about $2.00")).toBeVisible();
    expect(await notes()).toHaveValue("");
  });

  it("wants every act approved before the film", async () => {
    const act = (number: number) => ({ number, title: "Storm", duration_s: 5, shot_ids: [] });
    const acts = {
      production_id: "prod-1",
      waiting_on: [2],
      acts: [
        { act: 1, title: "Calm", master_asset_id: "a1", decision: "approved", notes: "Good", at: AT },
        { act: 2, title: "", master_asset_id: "a2", decision: "pending", notes: "", at: null },
        { act: 3, title: "", master_asset_id: "a3", decision: "changes", notes: "", at: AT },
      ],
    };
    const server = room("in_review", masters([master("film"), master("a2", { act: act(2) })]), {
      [`GET ${PATH}/acts`]: acts,
      [`POST ${PATH}/acts/2/review`]: production(),
    });
    expect(await screen.findByText(/once acts 2 are approved/)).toBeVisible();
    expect(screen.getByRole("list", { name: "Act screenings" })).toHaveTextContent("Act 1: CalmApprovedGood");
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Act 2: Storm" }));
    await userEvent.click(screen.getByRole("button", { name: "Approve act 2" }));
    await waitFor(() =>
      expect(server.sent(`POST ${PATH}/acts/2/review`)).toEqual([{ decision: "approve", notes: "" }]),
    );
  });
});

describe("changes from the notes", () => {
  const unread = (how: "failed" | "stopped", error: string, text = "") => ({
    kind: "notes",
    how,
    error,
    at: AT,
    asked: { text, picked: false },
    request_id: "k7f3-92qd-4m8x",
  });
  const sentBack = masters([master("m1")], { status: "in_production" });

  async function planned(over: Partial<StudioChanges>, routes: Parameters<typeof serve>[0] = {}) {
    const server = room("in_production", sentBack, { [`GET ${PATH}/changes`]: changes(over), ...routes });
    await pick();
    return server;
  }

  it("reads waiting notes when asked, and says when that failed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const open_notes = [{ decision: "changes" as const, at: AT, notes: "Slower" }];
    const server = await planned(
      { open_notes },
      {
        [`POST ${PATH}/changes`]: () => {
          server.set(`GET ${PATH}/changes`, changes({ open_notes, busy: "notes" }));
          return { production_id: "prod-1", kind: "notes", running: true, status: "started" };
        },
      },
    );
    await userEvent.click(await button("Work out the changes"));
    expect(await screen.findByText(/The Director is reading your notes/)).toBeVisible();
    expect(await button("Stop")).toBeVisible();
    server.set(`GET ${PATH}/changes`, changes({ open_notes, step_problem: unread("failed", "No model answered") }));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await screen.findByRole("alert")).toHaveTextContent("No model answered");
    expect(await button("Work out the changes")).toBeEnabled();
    expect(await notes()).toHaveValue("");
  });

  it("goes on reading after a reload, and then shows the changes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const server = await planned({ busy: "notes" });
    expect(await screen.findByText(/The Director is reading your notes/)).toBeVisible();
    server.set(`GET ${PATH}/changes`, changes({ plan: plan([change("a")]) }));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(await screen.findByText("Total: about $2.00")).toBeVisible();
    expect(server.sent(`POST ${PATH}/changes`)).toEqual([]);
  });

  it("puts a note that was not saved back in the box", async () => {
    await planned({ step_problem: unread("stopped", "", "Trim the end") });
    expect(await screen.findByText(/Your notes were not read to the end/)).toBeVisible();
    expect(await notes()).toHaveValue("Trim the end");
  });

  it("notices the changes that another window asked for", async () => {
    const server = await planned({ open_notes: [{ decision: "changes", at: AT, notes: "Slower" }] });
    await button("Work out the changes");
    server.set(`GET ${PATH}/changes`, changes({ plan: plan([change("a")]) }));
    window.dispatchEvent(new Event("focus"));
    expect(await screen.findByText("Total: about $2.00")).toBeVisible();
  });

  it("makes only the changes that stay ticked", async () => {
    const server = await planned(
      {
        plan: plan(
          [change("a", { fields: { description: "A wider shot" } }), change("b", { kind: "music", shots: [], shot_id: null, other_usd: 1 })],
          { not_done: [{ note: "Real actor", reason: "not allowed" }], waiting: ["S2"] },
        ),
      },
      { [`POST ${PATH}/apply-changes`]: { running: true } },
    );
    expect(await screen.findByText("Total: about $6.00")).toBeVisible();
    expect(screen.getByText("Real actor: not allowed")).toBeVisible();
    expect(screen.getByText(/One shot still had to be filmed/)).toBeVisible();
    await userEvent.click(screen.getByRole("checkbox", { name: /Film again: S1/ }));
    expect(screen.getByText("Total: about $4.00")).toBeVisible();
    server.set(`GET ${PATH}/changes`, changes({ busy: "changes" }));
    await userEvent.click(screen.getByRole("button", { name: "Make these changes" }));
    expect(await screen.findByText("The studio is working on it")).toBeVisible();
    expect(server.sent(`POST ${PATH}/apply-changes`)).toEqual([{ plan_id: "plan-1", items: ["b"] }]);
  });

  const overCap = {
    plan: plan([change("a")]),
    budget: { cost_cap_usd: 10, spent_usd: 9, reserved_usd: 0, left_usd: 1, monthly_left_usd: 50 },
  };

  it("raises the cap first when the changes need it", async () => {
    const server = await planned(overCap, {
      [`POST ${PATH}/approve-estimate`]: production(),
      [`POST ${PATH}/apply-changes`]: { running: true },
    });
    const cap = await screen.findByLabelText(/New cap for this production \(USD\), at least \$11.00/);
    const agree = screen.getByRole("button", { name: "Raise the cap and make the changes" });
    // An emptied field used to fill itself in again, so typing 12 made it 1112.
    await userEvent.clear(cap);
    expect(cap).toHaveValue(null);
    expect(agree).toBeDisabled();
    await userEvent.type(cap, "10");
    expect(agree).toBeDisabled();
    await userEvent.type(cap, "{Backspace}2");
    await userEvent.click(agree);
    await waitFor(() => expect(server.sent(`POST ${PATH}/apply-changes`)).toHaveLength(1));
    expect(server.sent(`POST ${PATH}/approve-estimate`)).toEqual([{ cost_cap_usd: 12 }]);
  });

  it("leaves the cap alone when the plan is out of date", async () => {
    const server = await planned(overCap);
    const agree = await button("Raise the cap and make the changes");
    server.set(`GET ${PATH}/changes`, changes({ ...overCap, plan: plan([change("z")], { id: "plan-2" }) }));
    await userEvent.click(agree);
    expect(await screen.findByRole("alert")).toHaveTextContent("These changes are out of date");
    expect(server.sent(`POST ${PATH}/approve-estimate`)).toEqual([]);
    expect(server.sent(`POST ${PATH}/apply-changes`)).toEqual([]);
  });

  it("can't go over the monthly cap", async () => {
    await planned({ ...overCap, budget: { ...overCap.budget, monthly_left_usd: 0.5 } });
    expect(await screen.findByText("Over the monthly cap")).toBeVisible();
    expect(screen.getByRole("button", { name: "Raise the cap and make the changes" })).toBeDisabled();
  });

  it("adds another note to the ones being worked out", async () => {
    const server = await planned({ plan: plan([]) }, { [`POST ${PATH}/changes`]: changes({ plan: plan([change("a")]) }) });
    expect(await screen.findByText("The studio found nothing in your notes that it can change.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Carry on without changes" })).toBeEnabled();
    const add = screen.getByRole("button", { name: "Add this note" });
    expect(add).toBeDisabled();
    await userEvent.type(await notes(), " Less rain ");
    server.set(`GET ${PATH}/changes`, changes({ plan: plan([change("a")]) }));
    await userEvent.click(add);
    expect(await screen.findByText("Change a")).toBeVisible();
    expect(server.sent(`POST ${PATH}/changes`)).toEqual([{ notes: "Less rain" }]);
    expect(await notes()).toHaveValue("");
  });

  it("shows the new cut when the studio is done with it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const server = room("in_production", sentBack, { [`GET ${PATH}/changes`]: changes({ busy: "changes" }) });
    await user.click(await screen.findByRole("button", { name: "Paper Boat" }));
    expect(await screen.findByText("The studio is working on it")).toBeVisible();
    server.set(`GET ${PATH}/changes`, changes({ status: "in_review" }));
    server.set(`GET ${PATH}/masters`, masters([master("m2", { revision: 2 }), master("m1")]));
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(await button("Approve")).toBeEnabled();
    expect(document.querySelector("video")).toHaveAttribute("src", expect.stringContaining("/m2/"));
  });

  it("stops the studio while it works on the changes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const job = { kind: "changes", step: "filming the shots", started_at: AT, asked: { text: "", picked: false }, progress: null, crew: [] };
    const server = room("in_production", sentBack, {
      [`GET ${PATH}/changes`]: changes({ busy: "changes" }),
      [`POST ${PATH}/stop`]: { ...job, stop_requested_at: AT, stop_now: false, waiting_for: 1 },
    });
    await user.click(await screen.findByRole("button", { name: "Paper Boat" }));
    await user.click(await button("Stop"));
    server.set(`GET ${PATH}`, production({ running_job: { ...job, stop_requested_at: AT, stop_now: false, waiting_for: 2 } }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Stop" }));
    expect(await button("Stop now")).toBeVisible();
    expect(await screen.findByText(/Waiting for 2 jobs/)).toBeVisible();
    server.set(`GET ${PATH}`, production({ running_job: { ...job, stop_requested_at: AT, stop_now: false, waiting_for: 1 } }));
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(screen.getByText(/Waiting for one job/)).toBeVisible();
    server.set(`GET ${PATH}/changes`, changes({ status: "in_production" }));
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(screen.queryByText("The studio is working on it")).not.toBeInTheDocument();
  });

  it("points to the production when it is not finished", async () => {
    await planned({});
    expect(await screen.findByRole("link", { name: "See where it stands" })).toHaveAttribute(
      "href",
      "/productions/detail?id=prod-1",
    );
  });
});
