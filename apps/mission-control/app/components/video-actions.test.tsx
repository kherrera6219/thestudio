import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { later } from "../lib/test/gateway";
import type { VideoFileResult } from "../lib/electron-bridge";
import { VideoActions } from "./video-actions";

const request = { productionId: "prod-1", assetId: "m1", name: "Paper Boat" };

function desktop() {
  const saveVideo = vi.fn<() => Promise<VideoFileResult>>();
  const openVideo = vi.fn<() => Promise<VideoFileResult>>();
  window.electronAPI = { saveVideo, openVideo } as unknown as typeof window.electronAPI;
  render(<VideoActions {...request} />);
  return { saveVideo, openVideo };
}

describe("video buttons in the desktop app", () => {
  it("say where the video was saved", async () => {
    const { saveVideo } = desktop();
    const answer = later<VideoFileResult>();
    saveVideo.mockReturnValue(answer.promise);
    const save = screen.getByRole("button", { name: "Save video" });
    await userEvent.click(save);
    expect(screen.getByRole("status")).toHaveTextContent("Getting the video...");
    expect(save).toBeDisabled();
    answer.answer({ path: "C:\\Videos\\boat.mp4" });
    expect(await screen.findByText("Saved to C:\\Videos\\boat.mp4")).toBeVisible();
    expect(saveVideo).toHaveBeenCalledWith(request);
  });

  it("say nothing when the person closes the save window", async () => {
    const { saveVideo } = desktop();
    saveVideo.mockResolvedValue({ cancelled: true });
    await userEvent.click(screen.getByRole("button", { name: "Save video" }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("say what went wrong", async () => {
    const { openVideo } = desktop();
    const open = screen.getByRole("button", { name: "Open in my player" });
    openVideo.mockResolvedValueOnce({ error: "The studio no longer has this video file." });
    await userEvent.click(open);
    expect(await screen.findByRole("alert")).toHaveTextContent("The studio no longer has this video file.");
    openVideo.mockRejectedValueOnce(new Error("ipc"));
    await userEvent.click(open);
    expect(await screen.findByRole("alert")).toHaveTextContent("That did not work. Try again.");
    openVideo.mockResolvedValueOnce({ path: "x" });
    await userEvent.click(open);
    expect(await screen.findByText("Opened in your video app.")).toBeVisible();
  });
});
