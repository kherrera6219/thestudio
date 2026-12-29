/** The script and the storyboard as a person changes them, before the filming. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { StudioShot } from "../../../lib/api-client";
import { refuse } from "../../../lib/test/gateway";
import { production, scene, shot } from "../../../lib/test/fixtures";
import { button, open, PATH, started } from "../../../lib/test/production-page";

const scenes = [scene("scene-1", "The harbour", [shot("S1"), shot("S2", { camera: "Wide" })])];
const film = {
  status: "brief_locked",
  cost_cap_usd: 20,
  cost_estimate_usd: 9,
  scenes,
  metadata: {
    script: {
      status: "ready",
      estimate: { lines: { storyboard: 0.08 } },
      storyboard: [{ shot_id: "S1", status: "generated", asset_id: "pic-1" }, { shot_id: "S2", status: "planned" }],
    },
  },
};
const PANELS = ["He looks up", "The ball flies in from the left", "He jumps", "He catches it", "He lands"];
const planned = { panels: PANELS, sound_notes: "A whistle", setting_notes: "Wet grass", setting_matters: true };
/** The film with the first shot planned as ``metadata`` says, and drawn as ``PANELS``. */
const withComic = (metadata: StudioShot["metadata"]) => ({
  ...film,
  scenes: [scene("scene-1", "The harbour", [shot("S1", { metadata }), shot("S2")])],
  metadata: {
    script: {
      ...film.metadata.script,
      storyboard: [
        {
          shot_id: "S1",
          status: "planned",
          comic: {
            status: "generated",
            pages: [
              { asset_id: "page-1", panels: PANELS.slice(0, 3) },
              { asset_id: "page-2", panels: PANELS.slice(3) },
            ],
          },
        },
      ],
    },
  },
});
const board = () => screen.findByRole("list", { name: "Storyboard of scene 1" });

describe("the storyboard", () => {
  it("shows every shot in order with its picture, and draws what is missing", async () => {
    const server = open(film, { [`POST ${PATH}/storyboard/generate`]: () => started("storyboard") });
    const [first, second] = within(await board()).getAllByRole("listitem");
    expect(within(first).getByRole("img", { name: "Shot 1: What happens in S1" })).toBeVisible();
    expect(second).toHaveTextContent("Not drawn yet");
    await userEvent.click(await button("Draw the comic (about $0.08)"));
    await userEvent.click(await button("Redraw ($0.04), shot 1"));
    await userEvent.click(await button("Draw ($0.04), shot 2"));
    expect(server.sent(`POST ${PATH}/storyboard/generate`)).toEqual([
      { comic: true },
      { shot_ids: ["S1"], redraw: true },
      { shot_ids: ["S2"], redraw: true, comic: true },
    ]);
  });

  it("shows a shot as comic pages with every note, and says when the pages are old", async () => {
    open(withComic(planned));
    const [first] = within(await board()).getAllByRole("listitem");
    expect(within(first).getByRole("img", { name: "Shot 1, panels 1 to 3" })).toBeVisible();
    expect(within(first).getByRole("img", { name: "Shot 1, panels 4 to 5" })).toBeVisible();
    expect(within(screen.getByRole("list", { name: "Shot 1, panel by panel" })).getAllByRole("listitem")).toHaveLength(5);
    expect(first).toHaveTextContent("Sound effectsA whistle");
    expect(first).toHaveTextContent("Background and groundWet grass (matters here)");
    expect(screen.queryByText(/changed since this was drawn/)).not.toBeInTheDocument();
  });

  it("says when the pages show an older plan", async () => {
    open(withComic({ ...planned, panels: ["The ball comes down", ...PANELS.slice(1)] }));
    expect(await screen.findByText(/changed since this was drawn/)).toBeVisible();
    expect(await button("Draw the comic (about $0.12)")).toBeEnabled();
  });

  it("takes panels, voices, sounds and other notes, and sends what changed", async () => {
    const server = open(withComic(planned), { [`POST ${PATH}/edit-shot`]: () => ({}) });
    await userEvent.click(await button("Edit panels and notes of shot 1"));
    await userEvent.clear(screen.getByRole("textbox", { name: "Panel 2" }));
    await userEvent.click(await button("Add a panel"));
    await userEvent.type(screen.getByRole("textbox", { name: "Panel 6" }), "He smiles");
    await userEvent.type(screen.getByRole("textbox", { name: "How the voices sound" }), "Out of breath");
    await userEvent.type(screen.getByRole("textbox", { name: "Other notes for this clip" }), "No logos");
    await userEvent.click(screen.getByRole("checkbox", { name: /It matters in this shot/ }));
    await userEvent.click(await button("Save change"));
    expect(server.sent(`POST ${PATH}/edit-shot`)).toEqual([
      {
        shot_id: "S1",
        panels: [PANELS[0], ...PANELS.slice(2), "He smiles"],
        voice_notes: "Out of breath",
        clip_notes: "No logos",
        setting_matters: false,
      },
    ]);
  });

  it("sends only what changed and shows the new price", async () => {
    const server = open(film, {
      [`POST ${PATH}/edit-shot`]: () => {
        server.set(`GET ${PATH}`, production({ ...film, cost_estimate_usd: 11 }));
        return {};
      },
    });
    await userEvent.click(await button("Edit panels and notes of shot 2"));
    expect(await button("Save change")).toBeDisabled();
    const camera = screen.getByRole("textbox", { name: "Camera" });
    await userEvent.clear(camera);
    await userEvent.type(camera, "Slow push in");
    await userEvent.click(await button("Save change"));
    expect(await screen.findByText("$11.00")).toBeVisible();
    expect(screen.queryByRole("textbox", { name: "Camera" })).not.toBeInTheDocument();
    expect(server.sent(`POST ${PATH}/edit-shot`)).toEqual([{ shot_id: "S2", camera: "Slow push in" }]);
  });

  it("keeps the words when the rights check stops them", async () => {
    open(film, { [`POST ${PATH}/edit-shot`]: () => refuse(409, "the rights check stopped this change") });
    await userEvent.click(await button("Edit panels and notes of shot 1"));
    await userEvent.type(screen.getByRole("textbox", { name: "What we see" }), " with a star");
    await userEvent.click(await button("Save change"));
    expect(await screen.findByText(/rights check stopped this change/)).toBeVisible();
    expect(screen.getByRole("textbox", { name: "What we see" })).toHaveValue("What happens in S1 with a star");
  });

  it("is only to look at once the filming started", async () => {
    open({ ...film, status: "in_production" });
    expect(await board()).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Edit panels/ })).not.toBeInTheDocument();
  });
});

it("rewrites the script with the person's notes", async () => {
  const server = open(film, { [`POST ${PATH}/script`]: () => started("script") });
  await userEvent.type(await screen.findByLabelText("What should change in the script?"), "A funnier ending");
  await userEvent.click(await button("Rewrite with these notes"));
  expect(server.sent(`POST ${PATH}/script`)).toEqual([{ notes: "A funnier ending" }]);
});
