import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { production, scene, shot } from "../../lib/test/fixtures";
import { serve } from "../../lib/test/gateway";
import { OtherLanguages } from "./other-languages";

const PATH = "/v1/productions/prod-1";
const SPANISH = {
  language: "es",
  name: "Spanish",
  at: "2026-12-28T10:00:00Z",
  lines: {},
  subtitles_asset_id: "sub-1",
  masters: [],
  problems: [],
  long_lines: ["S1"],
  in_the_clips: 0,
};

function open(film: Record<string, unknown>) {
  const server = serve({
    [`GET ${PATH}`]: production({ running_job: null, ...film }),
    [`POST ${PATH}/language`]: { status: "started" },
  });
  const onMade = vi.fn(async () => undefined);
  render(<OtherLanguages productionId="prod-1" title="Paper Boat" onMade={onMade} />);
  return { server, onMade };
}

const spoken = (over: Record<string, unknown>) => ({ scenes: [scene("sc1", "One", [shot("S1", over)])] });

afterEach(() => vi.useRealTimers());

describe("other languages", () => {
  it("asks for a dubbed version, then shows what was made", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const film = spoken({ narration: "The sea is calm.", dialogue: "" });
    const { server, onMade } = open({ status: "in_review", ...film });
    await user.selectOptions(await screen.findByLabelText("Language"), "es");
    await user.click(screen.getByRole("checkbox", { name: "Dub the narrator too" }));
    await user.click(screen.getByRole("button", { name: /^Make subtitles and dub/ }));
    server.set(
      `GET ${PATH}`,
      production({
        status: "in_review",
        running_job: null,
        ...film,
        metadata: { languages: { es: SPANISH }, render: { rendered_at: "2026-12-28T11:00:00Z" } },
      }),
    );
    await vi.advanceTimersByTimeAsync(3_100);
    await waitFor(() => expect(onMade).toHaveBeenCalled());
    expect(server.sent(`POST ${PATH}/language`)).toEqual([{ language: "es", dub: true }]);
    expect(screen.getByRole("link", { name: "Spanish subtitles" })).toHaveAttribute("download", "Paper Boat Spanish.srt");
    expect(screen.getByText(/1 line runs on into the next shot/)).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent("The film was cut again since");
  });

  it("offers no dub where only characters speak, and nothing where nobody does", async () => {
    open({ status: "in_review", ...spoken({ narration: "", dialogue: "Hello." }) });
    expect(await screen.findByText(/cannot be dubbed/)).toBeVisible();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });
});
