import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { StudioTimeline, StudioTimelineRow } from "../../lib/api-client";
import { production } from "../../lib/test/fixtures";
import { refuse, serve } from "../../lib/test/gateway";
import { canMove, trim } from "../../lib/timeline";
import { TimelineEditor } from "./timeline-editor";

const PATH = "/v1/productions/prod-1";

function row(id: string, over: Partial<StudioTimelineRow> = {}): StudioTimelineRow {
  return {
    shot_id: id,
    asset_id: `${id}-a`,
    description: `Shot of ${id}`,
    spoken: "",
    part: "",
    still: false,
    length_s: 6,
    in_s: 0,
    duration_s: 4,
    enter: "cut",
    enter_s: 0.5,
    repair_usd: 0.66,
    takes: [{ asset_id: `${id}-a`, length_s: 6 }],
    ...over,
  };
}

function timeline(over: Partial<StudioTimeline> = {}): StudioTimeline {
  return {
    production_id: "prod-1",
    editable: true,
    changed: false,
    duration_s: 8,
    items: [row("S1"), row("S2", { takes: [{ asset_id: "S2-a", length_s: 6 }, { asset_id: "S2-b", length_s: 3 }] })],
    gaps: [],
    music: { there: true, level_db: 0, duck: true },
    warnings: [],
    ...over,
  };
}

function open(over: Partial<StudioTimeline> = {}, routes: Parameters<typeof serve>[0] = {}) {
  const server = serve({
    [`GET ${PATH}/timeline`]: timeline(over),
    [`GET ${PATH}`]: production({ running_job: null }),
    [`POST ${PATH}/timeline`]: { production_id: "prod-1", status: "started" },
    ...routes,
  });
  const onCut = vi.fn(async () => undefined);
  render(<TimelineEditor productionId="prod-1" title="Paper Boat" onCut={onCut} />);
  return { server, onCut };
}

const cutButton = () => screen.findByRole("button", { name: "Cut the film again (free)" });

afterEach(() => vi.useRealTimers());

describe("the timeline editor", () => {
  it("sends the new order, trims, take, transition and music, then shows the new cut", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { server, onCut } = open();
    expect(await cutButton()).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Take"), "S2-b");
    await user.click(screen.getByRole("button", { name: "Move shot 2 earlier" }));
    const rows = within(screen.getByRole("list", { name: "Shots of the cut" })).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Shot of S2");
    const start = within(rows[1]).getByLabelText("Starts at (s)");
    await user.clear(start);
    await user.type(start, "1.5");
    await user.tab();
    await user.selectOptions(within(rows[1]).getByLabelText("Comes in with"), "fade");
    fireEvent.change(screen.getByRole("slider"), { target: { value: "-3" } });
    expect(screen.getByText("Music: 3 dB quieter")).toBeVisible();
    await user.click(screen.getByRole("checkbox"));
    await user.click(await cutButton());
    expect(await screen.findByRole("button", { name: "Cutting the film..." })).toBeDisabled();
    await vi.advanceTimersByTimeAsync(3_100);
    await waitFor(() => expect(onCut).toHaveBeenCalled());
    expect(server.sent(`POST ${PATH}/timeline`)).toEqual([
      {
        items: [
          { shot_id: "S2", asset_id: "S2-b", in_s: 0, duration_s: 3, enter: "cut", enter_s: 0.5 },
          { shot_id: "S1", asset_id: "S1-a", in_s: 1.5, duration_s: 4, enter: "fade", enter_s: 0.5 },
        ],
        music: { level_db: -3, duck: false },
      },
    ]);
  });

  it("says why a cut did not work and keeps the changes", async () => {
    const { onCut } = open({}, { [`POST ${PATH}/timeline`]: () => refuse(409, "The studio is working on it") });
    await userEvent.click(await screen.findByRole("button", { name: "Move shot 1 later" }));
    await userEvent.click(await cutButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("The studio is working on it");
    expect(screen.getAllByRole("listitem")[0]).toHaveTextContent("Shot of S2");
    await userEvent.click(screen.getByRole("button", { name: "Undo my changes" }));
    expect(screen.getAllByRole("listitem")[0]).toHaveTextContent("Shot of S1");
    expect(onCut).not.toHaveBeenCalled();
  });

  it("changes one thing in a clip, and then the film can be cut with it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { server } = open({}, { [`POST ${PATH}/repair-shot`]: { status: "started" } });
    await user.click(await screen.findByText("Fix something in shot 1"));
    const field = screen.getAllByLabelText("What should be different")[0];
    await user.type(field, "Make the lamp blue");
    server.set(
      `GET ${PATH}/timeline`,
      timeline({
        items: [row("S1", { asset_id: "S1-new", takes: [{ asset_id: "S1-new", length_s: 6 }] }), row("S2")],
      }),
    );
    await user.click(screen.getAllByRole("button", { name: "Change the clip (about $0.66)" })[0]);
    await vi.advanceTimersByTimeAsync(3_100);
    await waitFor(() => expect(screen.getByRole("button", { name: "Cut the film again (free)" })).toBeEnabled());
    expect(server.sent(`POST ${PATH}/repair-shot`)).toEqual([{ shot_id: "S1", instruction: "Make the lamp blue" }]);
  });

  it("goes back to the studio's own cut", async () => {
    const { server } = open({ changed: true, warnings: ["S1 has 9 words for 4 seconds."] });
    expect(await screen.findByText("S1 has 9 words for 4 seconds.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Back to the studio's own cut" }));
    await waitFor(() =>
      expect(server.sent(`POST ${PATH}/timeline`)).toEqual([{ items: [], music: { level_db: 0, duck: true } }]),
    );
  });

  it("previews the shots one after the other", async () => {
    open({ items: [row("S1", { in_s: 1 }), row("S2")] });
    await userEvent.click(await screen.findByRole("button", { name: "Preview the shots" }));
    const video = () => screen.getByLabelText<HTMLVideoElement>("Preview of the shots");
    expect(video()).toHaveAttribute("src", `/api/gateway${PATH}/assets/S1-a/content`);
    fireEvent.loadedMetadata(video());
    expect(video().currentTime).toBe(1);
    video().currentTime = 5.1;
    fireEvent.timeUpdate(video());
    expect(video()).toHaveAttribute("src", `/api/gateway${PATH}/assets/S2-a/content`);
  });

  it("offers the project for other editors, and leaves a delivered film alone", async () => {
    open({ editable: false });
    expect(await screen.findByRole("link", { name: "Export for Premiere and Resolve" })).toHaveAttribute(
      "href",
      `/api/gateway${PATH}/export/editors`,
    );
    expect(screen.getByRole("button", { name: "Move shot 1 later" })).toBeDisabled();
  });
});

describe("the rules", () => {
  it("keeps a shot in its act and a trim inside the footage", () => {
    const rows = [row("S1", { part: "Act 1" }), row("S2", { part: "Act 2" })];
    expect(canMove(rows, 0, 1)).toBe(false);
    expect(trim(rows[0], { in_s: 5 })).toMatchObject({ in_s: 5, duration_s: 1 });
    expect(trim(rows[0], { in_s: 40 })).toMatchObject({ in_s: 5.5, duration_s: 0.5 });
  });
});
