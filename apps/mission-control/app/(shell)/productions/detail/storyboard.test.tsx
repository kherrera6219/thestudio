/** The script and the storyboard as a person changes them, before the filming. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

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
const board = () => screen.findByRole("list", { name: "Storyboard" });

describe("the storyboard", () => {
  it("shows every shot in order with its picture, and draws what is missing", async () => {
    const server = open(film, { [`POST ${PATH}/storyboard/generate`]: () => started("storyboard") });
    const [first, second] = within(await board()).getAllByRole("listitem");
    expect(within(first).getByRole("img", { name: "Shot 1: What happens in S1" })).toBeVisible();
    expect(second).toHaveTextContent("Not drawn yet");
    await userEvent.click(await button("Draw 1 picture (about $0.04)"));
    await userEvent.click(await button("Redraw shot 1"));
    expect(server.sent(`POST ${PATH}/storyboard/generate`)).toEqual([{}, { shot_ids: ["S1"], redraw: true }]);
  });

  it("sends only what changed and shows the new price", async () => {
    const server = open(film, {
      [`POST ${PATH}/edit-shot`]: () => {
        server.set(`GET ${PATH}`, production({ ...film, cost_estimate_usd: 11 }));
        return {};
      },
    });
    await userEvent.click(await button("Edit shot 2"));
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
    await userEvent.click(await button("Edit shot 1"));
    await userEvent.type(screen.getByRole("textbox", { name: "What we see" }), " with a star");
    await userEvent.click(await button("Save change"));
    expect(await screen.findByText(/rights check stopped this change/)).toBeVisible();
    expect(screen.getByRole("textbox", { name: "What we see" })).toHaveValue("What happens in S1 with a star");
  });

  it("is only to look at once the filming started", async () => {
    open({ ...film, status: "in_production" });
    expect(await board()).toBeVisible();
    expect(screen.queryByRole("button", { name: /^Edit shot/ })).not.toBeInTheDocument();
  });
});

it("rewrites the script with the person's notes", async () => {
  const server = open(film, { [`POST ${PATH}/script`]: () => started("script") });
  await userEvent.type(await screen.findByLabelText("What should change in the script?"), "A funnier ending");
  await userEvent.click(await button("Rewrite with these notes"));
  expect(server.sent(`POST ${PATH}/script`)).toEqual([{ notes: "A funnier ending" }]);
});
