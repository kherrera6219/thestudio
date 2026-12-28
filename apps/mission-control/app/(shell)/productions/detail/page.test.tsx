import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AT, asset, production, scene, shot } from "../../../lib/test/fixtures";
import { later, refuse, serve } from "../../../lib/test/gateway";
import { push } from "../../../lib/test/navigation";
import { broken, button, open, PATH, producer, started, step } from "../../../lib/test/production-page";
import type { VideoFileResult } from "../../../lib/electron-bridge";
import ProductionDetailPage from "./page";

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

describe("a draft: the next step in the conversation", () => {
  const talked = {
    chat: [{ role: "producer" as const, content: "The brief is ready." }],
    questions: [],
    issues: [],
    estimate: { total_usd: 4.9, planned_shots: 2 },
  };

  it("offers the check, then the lock with the suggested cap", async () => {
    const server = open(
      { metadata: { producer: talked } },
      {
        [`POST ${PATH}/rights-review`]: () => {
          server.set(`GET ${PATH}`, production({ metadata: { producer: talked, rights_review: { clear: true } } }));
          return {};
        },
        [`POST ${PATH}/lock-brief`]: () => {
          server.set(`GET ${PATH}`, production({ status: "brief_locked", cost_cap_usd: 6 }));
          return {};
        },
      },
    );
    expect(await screen.findByText(/^To reach Script/)).toBeVisible();
    expect(screen.getByText("Run the rights check first. Then you can lock the brief.")).toBeVisible();
    await userEvent.click(await button("Next: check the brief"));
    await userEvent.click(await button("Next: lock it with a $6.00 cap"));
    expect(await button("Write script and storyboard")).toBeEnabled();
    expect(server.sent(`POST ${PATH}/lock-brief`)).toEqual([{ cost_cap_usd: 6 }]);
  });

  it("uses the cap that was typed", async () => {
    open({ metadata: { producer: talked, rights_review: { clear: true } } });
    expect(await screen.findByText("Fill in a spend cap to lock the brief.")).toBeVisible();
    await userEvent.type(screen.getByLabelText("Spend cap (USD)"), "9");
    expect(await button("Next: lock it with a $9.00 cap")).toBeEnabled();
  });

  it("asks for a cap when there is no estimate to suggest one from", async () => {
    open({ metadata: { producer: { ...talked, estimate: undefined }, rights_review: { clear: true } } });
    expect(await screen.findByText(/Set a spend cap under Budget/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Next/ })).not.toBeInTheDocument();
  });

  it("offers nothing to press while something is open, and says what", async () => {
    open({ metadata: { producer: { ...talked, issues: ["Pick a length"] } } });
    expect(await within(await screen.findByRole("log")).findByText("Pick a length")).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Next/ })).not.toBeInTheDocument();
  });

  it("sends the person to the sign-off note when the check found something", async () => {
    open({ metadata: { producer: talked, rights_review: { clear: false, flags: [] } } });
    expect(await screen.findByText(/The check found something in the brief/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Next/ })).not.toBeInTheDocument();
  });

  it("asks for a new check when the brief changed after the last one", async () => {
    open({ metadata: { producer: talked, rights_review: null as never } });
    expect(await button("Next: check the brief")).toBeEnabled();
    expect(screen.getByRole("button", { name: "Lock brief and cap" })).toBeDisabled();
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
    expect(await screen.findByText("Clear")).toBeVisible();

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
    expect(screen.getByRole("list", { name: "Assets" })).toHaveTextContent("Image storyboardMade by the studio $1.20");

    await userEvent.click(await within(board).findByRole("button", { name: "Watch shot S1" }));
    const player = screen.getByRole("group", { name: "Shot S1" });
    expect(within(player).getByLabelText("Shot S1, take 2")).toHaveAttribute(
      "src",
      `/api/gateway${PATH}/assets/t2/content`,
    );
    await userEvent.click(within(player).getByRole("button", { name: "Take 1" }));
    expect(within(player).getByText("Made with Google Gemini, Omni")).toBeVisible();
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
