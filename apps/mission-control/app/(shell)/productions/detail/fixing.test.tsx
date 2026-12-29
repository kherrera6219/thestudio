/** What a person sees when clips were rejected: the plan with its price, and the draft. */
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { StudioPlannedShot } from "../../../lib/api-client";
import { AT, asset, production } from "../../../lib/test/fixtures";
import { refuse } from "../../../lib/test/gateway";
import { button, fixPlan, open, PATH, producer, run, scenes, started, step } from "../../../lib/test/production-page";

const shooting = (metadata: object = {}) => ({
  status: "in_production",
  cost_cap_usd: 10,
  scenes,
  metadata,
});
const stopped = { [`GET ${PATH}/produce`]: run() };
const planned = (id: string, over: Partial<StudioPlannedShot> = {}): StudioPlannedShot => ({
  shot_id: id,
  description: "",
  reason: "review",
  issues: [],
  why: "",
  fix: "",
  keep: "",
  method: "refilm",
  note: "",
  has_clip: true,
  usd: 0.5,
  ...over,
});

describe("the plan to fix rejected clips", () => {
  const plan = fixPlan({
    shots: [
      planned("S1", {
        issues: ["the ant is brown.", "a bent spear"],
        why: "The ant has the wrong color.",
        fix: "The ant is bright red.",
        keep: "the arena",
        method: "change",
      }),
      planned("S2", { reason: "shape" }),
    ],
    total_usd: 1,
    left_usd: 0.4,
    suggested_cap_usd: 11,
    summary: "The ants change color. The new takes keep them red.",
    between_shots: ["Red in S2, brown in S1"],
    film_notes: ["S2 is loud"],
  });

  it("shows what is filmed again, why and for how much, before anything is paid", async () => {
    const server = open(shooting(), {
      ...stopped,
      [`POST ${PATH}/fix-plan`]: plan,
      [`POST ${PATH}/approve-estimate`]: {},
    });
    expect(
      await screen.findByRole("heading", {
        name: "Carry on films 2 shots, for about $1.00",
      }),
    ).toBeVisible();
    const [first, second] = within(screen.getByRole("list", { name: "Shots to film" })).getAllByRole("listitem");
    expect(first).toHaveTextContent("Shot S1, about $0.50. The quality check sent it back.");
    expect(first).toHaveTextContent("WhyThe ant has the wrong color.");
    expect(first).toHaveTextContent("What did not workthe ant is brown; a bent spear.");
    expect(first).toHaveTextContent("What staysthe arena");
    expect(first).toHaveTextContent("This clip is changed");
    expect(first).toHaveTextContent("The ant is bright red.");
    expect(second).toHaveTextContent("Its picture has the wrong shape for this film.");
    expect(await producer()).toHaveTextContent("The ants change color. The new takes keep them red.");
    expect(await producer()).toHaveTextContent("Red in S2, brown in S1");
    expect(await producer()).toHaveTextContent("$0.40 is left under the cap");
    expect(await button("Carry on")).toBeEnabled();
    await userEvent.click(await button("Raise it to $11.00"));
    await waitFor(() => expect(server.sent(`POST ${PATH}/approve-estimate`)).toEqual([{ cost_cap_usd: 11 }]));
    expect(server.sent(`POST ${PATH}/produce`)).toEqual([]);
  });

  it("says that nothing is filmed when every clip is good", async () => {
    open(shooting(), stopped);
    expect(await screen.findByText(/No shot has to be filmed again/)).toBeVisible();
    expect(screen.queryByLabelText("Approved cap (USD)")).not.toBeInTheDocument();
  });

  it("still carries on when the plan can't be loaded", async () => {
    open(shooting(), {
      ...stopped,
      [`POST ${PATH}/fix-plan`]: () => refuse(503, "no key"),
    });
    expect(await screen.findByText(/its price is not shown/)).toBeVisible();
    expect(await button("Carry on")).toBeEnabled();
  });

  it("does not ask for a plan while the studio films", async () => {
    const server = open(shooting(), {
      [`GET ${PATH}/produce`]: run({ running: true }),
    });
    expect(await screen.findByText(/We're shooting/)).toBeVisible();
    expect(server.sent(`POST ${PATH}/fix-plan`)).toEqual([]);
  });

  it("lets the client keep, change, film new or leave out each clip, with notes", async () => {
    const choice = (id: string) => `POST ${PATH}/shots/${id}/choice`;
    const server = open(shooting(), {
      ...stopped,
      [`POST ${PATH}/fix-plan`]: {
        ...plan,
        left_out: [{ shot_id: "S9", description: "A parade" }],
      },
      [choice("S1")]: {},
      [choice("S2")]: () => refuse(409, "this is the last shot in the film"),
      [choice("S9")]: {},
    });
    const first = within(await screen.findByRole("group", { name: "Your choice for shot S1" }));
    await userEvent.type(first.getByLabelText("Your notes for shot S1"), "blacker armor");
    await userEvent.click(first.getByRole("button", { name: "Change this clip" }));
    await waitFor(() => expect(server.sent(choice("S1"))).toEqual([{ choice: "change", note: "blacker armor" }]));
    const second = within(screen.getByRole("group", { name: "Your choice for shot S2" }));
    expect(second.getByRole("button", { name: "Change this clip" })).toBeDisabled(); // nobody said what
    await userEvent.click(second.getByRole("button", { name: "Leave it out" }));
    expect(await second.findByRole("alert")).toHaveTextContent("this is the last shot in the film");
    await userEvent.click(screen.getByRole("button", { name: "Put shot S9 back" }));
    await waitFor(() => expect(server.sent(choice("S9"))).toEqual([{ choice: "put_back", note: "" }]));
    expect(server.sent(`POST ${PATH}/produce`)).toEqual([]);
  });

  it("has a box for notes at every stop", async () => {
    const missing = {
      reference: "character:ant",
      missing: true,
      reason: "no picture",
      remake: true,
    };
    const stops = {
      cap: {
        shoot: { status: "stopped_at_cap", stop_reason: "production cap" },
      },
      picture: {
        pipeline: {
          status: "shoot_needs_decision",
          shoot: { decisions: [missing] },
        },
      },
    };
    for (const metadata of Object.values(stops)) {
      const server = open(shooting(metadata), {
        ...stopped,
        [`POST ${PATH}/film-note`]: {},
      });
      await userEvent.type(await screen.findByLabelText("Your notes for the whole film"), " more rain ");
      expect(screen.getByText(/^Not saved yet/)).toBeInTheDocument();
      await userEvent.click(await button("Save notes"));
      await waitFor(() => expect(server.sent(`POST ${PATH}/film-note`)).toEqual([{ text: "more rain" }]));
      cleanup();
    }
  });

  it("says on the shot board why a clip gets a new take", async () => {
    const [scene] = scenes;
    const retake = {
      why: "It is brown.",
      wrong: ["brown ant"],
      fix: "Make it red.",
      method: "refilm",
      by: "review",
    };
    const shots = scene.shots.map((shot) => ({
      ...shot,
      metadata: { ...shot.metadata, retake },
    }));
    open({ ...shooting(), scenes: [{ ...scene, shots }] }, { [`GET ${PATH}/produce`]: run({ running: true }) });
    const board = within(await screen.findByRole("region", { name: "Shot board" }));
    expect(board.getAllByText("Make it red.")[0]).toBeVisible();
    expect(board.getAllByText("brown ant.")[0]).toBeVisible();
  });

  it("names the pictures that no reviewer looked at", async () => {
    const picture = (id: string, subject: string, verdict: string) =>
      asset(id, {
        kind: "image",
        role: "character",
        shot_id: null,
        metadata: { subject, art_review: { verdict } },
      });
    const assets = [picture("a", "character:red-ant", "unreviewed"), picture("b", "location:garden", "pass")];
    open(shooting(), { ...stopped, [`GET ${PATH}/assets`]: { assets } });
    expect(await screen.findByText("Nobody checked some reference pictures")).toBeVisible();
    expect(await producer()).toHaveTextContent(/did not answer about Character: red.ant, so/);
  });
});

describe("the draft", () => {
  const clip = asset("clip-1", { created_at: AT });
  const withClip = { ...stopped, [`GET ${PATH}/assets`]: { assets: [clip] } };

  it("joins the clips on request, for free", async () => {
    const server = open(shooting(), {
      ...withClip,
      [`POST ${PATH}/draft`]: () => {
        server.set(`GET ${PATH}`, production({ ...shooting(), running_job: step("draft") }));
        return started("draft");
      },
    });
    expect(screen.queryByLabelText("Draft of the film")).not.toBeInTheDocument();
    await userEvent.click(await button("Make a draft"));
    expect(await button("Joining the clips...")).toBeDisabled();
    expect(server.sent(`POST ${PATH}/draft`)).toEqual([{}]);
  });

  const draft = {
    asset_id: "draft-1",
    at: AT,
    rejected: ["S1", "S2"],
    stills: [],
    missing: ["S3"],
  };

  it("plays the draft and says what is wrong with it", async () => {
    open(shooting({ draft }), withClip);
    const video = await screen.findByLabelText("Draft of the film");
    expect(video).toHaveAttribute("src", `/api/gateway${PATH}/assets/draft-1/content`);
    expect(screen.getByText("In it although the quality check sent them back: shots S1, S2.")).toBeVisible();
    expect(screen.getByText("Not in it yet: shot S3.")).toBeVisible();
    expect(screen.queryByRole("button", { name: /draft/ })).not.toBeInTheDocument();
  });

  it("offers a new one when there are newer clips", async () => {
    const newer = asset("clip-2", { created_at: "2027-01-01T00:00:00.000Z" });
    open(shooting({ draft }), {
      ...stopped,
      [`GET ${PATH}/assets`]: { assets: [newer] },
    });
    expect(await button("Make a new draft")).toBeEnabled();
  });
});

describe("the progress of a run", () => {
  it("does not show what an earlier run said", async () => {
    const job = step("pipeline", "", {
      started_at: "2026-12-21T10:00:00.000Z",
      step: "filming the shots",
    });
    open(
      { ...shooting(), running_job: job },
      {
        [`GET ${PATH}/produce`]: run({
          running: true,
          pipeline: {
            status: "needs_decision",
            finished_at: AT,
            shoot: { status: "complete" },
          },
          qc: { status: "passed", reviewed_at: "2026-12-21T10:05:00.000Z" },
        }),
      },
    );
    expect(await screen.findByText("Filming the shots")).toBeVisible();
    const line = (name: string) => screen.getByText(name).closest("div");
    expect(line("Filming")).toHaveTextContent("Not done yet");
    expect(line("Quality check")).toHaveTextContent("Passed");
    expect(line("Edit and render")).toHaveTextContent("Not done yet");
  });

  it("tells the filming apart from the whole run", async () => {
    const pipeline = {
      status: "needs_decision",
      finished_at: AT,
      shoot: { status: "complete" },
    };
    open(shooting(), { [`GET ${PATH}/produce`]: run({ pipeline }) });
    expect((await screen.findByText("Filming")).closest("div")).toHaveTextContent("Complete");
  });
});
