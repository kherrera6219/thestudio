// @vitest-environment node
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clearPlaybackCopies, playbackCopy, saveVideo, videoSource } from "./video-files";

const CONSOLE = "http://localhost:47731";
const request = { productionId: "prod-1", assetId: "asset_1", name: "Paper Boat - shot s1 take 1" };
const video = (type = "video/mp4", status = 200) =>
  new Response("frames", { status, headers: { "content-type": type } });

let folder: string;
beforeEach(() => {
  folder = fs.mkdtempSync(path.join(os.tmpdir(), "video-files-"));
});
afterEach(() => fs.rmSync(folder, { recursive: true, force: true }));

describe("videoSource", () => {
  it("builds the console's own address for the asset", () => {
    expect(videoSource(CONSOLE, request).url).toBe(
      `${CONSOLE}/api/gateway/v1/productions/prod-1/assets/asset_1/content`,
    );
  });

  it("refuses ids that could point elsewhere", () => {
    for (const bad of [undefined, {}, { ...request, assetId: "../x" }, { ...request, productionId: "a/b" }]) {
      expect(() => videoSource(CONSOLE, bad)).toThrow("could not be found");
    }
  });
});

describe("playbackCopy", () => {
  it("writes the video once and uses that copy again", async () => {
    const fetchVideo = vi.fn(async () => video());
    const source = videoSource(CONSOLE, request);
    const first = await playbackCopy(source, fetchVideo, folder);
    expect(path.basename(first)).toBe("Paper Boat - shot s1 take 1.mp4");
    expect(fs.readFileSync(first, "utf-8")).toBe("frames");
    expect(await playbackCopy(source, fetchVideo, folder)).toBe(first);
    expect(fetchVideo).toHaveBeenCalledTimes(1);
  });

  it("writes nothing that is not a video", async () => {
    const source = videoSource(CONSOLE, { ...request, name: "run.exe" });
    await expect(playbackCopy(source, async () => video("application/x-msdownload"), folder)).rejects.toThrow(
      "not a video",
    );
    await expect(playbackCopy(source, async () => video("video/mp4", 404), folder)).rejects.toThrow("no longer");
    expect(fs.readdirSync(folder)).toEqual([]);
  });

  it("leaves no half video behind when the download breaks", async () => {
    const broken = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode("fra"));
      },
      pull(controller) {
        controller.error(new Error("connection lost"));
      },
    });
    const source = videoSource(CONSOLE, request);
    const fetchVideo = async () => new Response(broken, { headers: { "content-type": "video/mp4" } });
    await expect(playbackCopy(source, fetchVideo, folder)).rejects.toThrow("connection lost");
    expect(fs.readdirSync(path.join(folder, "asset_1"))).toEqual([]);
  });
});

describe("saveVideo", () => {
  it("saves where the person chose and keeps the video extension", async () => {
    const chosen = path.join(folder, "my cut");
    const ask = vi.fn(async () => chosen);
    const saved = await saveVideo(videoSource(CONSOLE, request), async () => video(), path.join(folder, "copies"), ask);
    expect(ask).toHaveBeenCalledWith("Paper Boat - shot s1 take 1.mp4", ".mp4");
    expect(saved).toBe(`${chosen}.mp4`);
    expect(fs.readFileSync(`${chosen}.mp4`, "utf-8")).toBe("frames");
  });

  it("saves nothing when the person cancels", async () => {
    const copies = path.join(folder, "copies");
    expect(await saveVideo(videoSource(CONSOLE, request), async () => video(), copies, async () => null)).toBeNull();
    expect(fs.readdirSync(folder)).toEqual(["copies"]);
  });
});

describe("clearPlaybackCopies", () => {
  it("empties the folder and accepts a missing one", async () => {
    await playbackCopy(videoSource(CONSOLE, request), async () => video(), folder);
    await clearPlaybackCopies(folder);
    expect(fs.readdirSync(folder)).toEqual([]);
    await expect(clearPlaybackCopies(path.join(folder, "none"))).resolves.toBeUndefined();
  });
});
