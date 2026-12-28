import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { StudioAsset, StudioProductionDetail } from "../../../lib/api-client";
import { asset, production } from "../../../lib/test/fixtures";
import { refuse, serve } from "../../../lib/test/gateway";
import { CameraPicker } from "./camera-picker";
import { LookAndCast } from "./look-and-cast";

const PATH = "/v1/productions/prod-1";
const LOOKS = {
  looks: [
    { id: "clay", label: "Clay", words: "clay models", colors: ["#000000", "#ffffff"] },
    { id: "neon", label: "Neon night", words: "neon", colors: ["#111111", "#ff00ff"] },
  ],
  camera: [
    { id: "wide", label: "Wide", group: "lens", words: "Wide shot, 24 mm lens" },
    { id: "pan", label: "Pan", group: "move", words: "slow pan" },
  ],
};

vi.mock("../../../lib/picture-file", () => ({ pictureForUpload: vi.fn(async () => "QUJD") }));

function show(
  over: Partial<StudioProductionDetail> = {},
  assets: StudioAsset[] = [],
  routes: Parameters<typeof serve>[0] = {},
) {
  const server = serve({ "GET /v1/studio/looks": LOOKS, ...routes });
  render(
    <LookAndCast
      production={production({ status: "draft", ...over })}
      assets={assets}
      busy={null}
      act={(_label, work) => void work()}
    />,
  );
  return server;
}

describe("the look", () => {
  it("is picked by picture, and the studio's own can be taken back", async () => {
    const server = show({ metadata: { own_look: { preset: "clay", look: "clay models" } } }, [], {
      [`POST ${PATH}/look`]: { production_id: "prod-1", look: null },
    });
    expect(await screen.findByRole("button", { name: "Clay" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Neon night" }));
    await userEvent.click(screen.getByRole("button", { name: "The studio chooses" }));
    expect(server.sent(`POST ${PATH}/look`)).toEqual([{ look_id: "neon" }, { look_id: "" }]);
  });

  it("shows the pictures that are followed, without those that were replaced", () => {
    show({}, [
      asset("a1", { kind: "image", role: "character_ref", metadata: { subject: "character:pip" } }),
      asset("a2", {
        kind: "image",
        role: "location_ref",
        metadata: { subject: "location:old-pier", art_review: { verdict: "replaced" } as never },
      }),
    ]);
    expect(screen.getAllByRole("img")).toHaveLength(1);
  });
});

describe("an own picture", () => {
  beforeEach(() => vi.clearAllMocks());

  it("needs the person's word before it is sent, and a refusal stands beside it", async () => {
    const server = show({}, [], {
      [`POST ${PATH}/own-picture`]: () => refuse(409, "the rights check refused this picture. A known robot"),
    });
    await userEvent.click(screen.getByText("Add your own picture"));
    const send = screen.getByRole("button", { name: "Add the picture" });
    await userEvent.type(screen.getByLabelText("Name of the character"), "Pip");
    await userEvent.upload(
      screen.getByLabelText(/^Picture/),
      new File(["x"], "pip.png", { type: "image/png" }),
    );
    expect(send).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(send);
    expect(await screen.findByRole("alert")).toHaveTextContent("A known robot");
    expect(server.sent(`POST ${PATH}/own-picture`)).toEqual([
      { kind: "character", name: "Pip", picture_base64: "QUJD", rights_confirmed: true },
    ]);
  });
});

describe("the library", () => {
  it("brings a character of an earlier film into this one", async () => {
    const entry = {
      asset_id: "a9",
      production_id: "prod-9",
      production_title: "The Kite",
      series: "",
      subject: "character:mara",
      name: "Mara",
      description: "a tall fox",
      voice: "low",
      uri: "s3://b/x",
      created_at: "2026-12-01T00:00:00Z",
      score: null,
    };
    const server = show({}, [], {
      "GET /v1/studio/references": { query: "", series: "", results: [entry, { ...entry, asset_id: "own", production_id: "prod-1" }] },
      [`POST ${PATH}/cast`]: { production_id: "prod-1", asset: asset("a10") },
    });
    await userEvent.click(screen.getByText("Bring a character or place from an earlier film"));
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await userEvent.click(await screen.findByRole("button", { name: "Use Mara in this film" }));
    expect(await screen.findByText("Mara is in this film now.")).toBeVisible();
    expect(server.sent(`POST ${PATH}/cast`)).toEqual([{ asset_id: "a9" }]);
    expect(screen.getAllByRole("button", { name: /^Use / })).toHaveLength(1);
  });

  it("starts a series", async () => {
    const server = show({}, [], { [`POST ${PATH}/series`]: { production_id: "prod-1", series: "Harbor" } });
    await userEvent.click(screen.getByText("Make this an episode of a series"));
    await userEvent.type(screen.getByLabelText("Name of the series"), "Harbor");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(server.sent(`POST ${PATH}/series`)).toEqual([{ series: "Harbor" }]));
  });
});

it("puts a lens and a move together as the camera line", async () => {
  serve({ "GET /v1/studio/looks": LOOKS });
  const onPick = vi.fn();
  render(<CameraPicker onPick={onPick} />);
  await userEvent.click(await screen.findByRole("button", { name: "Pan" }));
  await userEvent.click(screen.getByRole("button", { name: "Wide" }));
  expect(onPick).toHaveBeenLastCalledWith("Wide shot, 24 mm lens, slow pan");
});
