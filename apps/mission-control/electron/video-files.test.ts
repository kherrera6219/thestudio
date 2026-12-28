// @vitest-environment node
import fs from "fs";
import os from "os";
import path from "path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clearPlaybackCopies, exportSource, playbackCopy, saveExport, saveVideo, videoSource } from "./video-files";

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

describe("saveExport", () => {
  const zip = Buffer.concat([Buffer.from("files"), Buffer.from([0x50, 0x4b, 5, 6]), Buffer.alloc(18)]);
  const answer = (body: BodyInit | null, status = 200, type = "application/zip") =>
    new Response(body, { status, headers: { "content-type": type } });
  const source = exportSource(CONSOLE, { productionId: "prod_1", name: 'Boat: "1/2"' });

  it("asks for the project for other editors when that is wanted", () => {
    const wanted = exportSource(CONSOLE, { productionId: "prod_1", name: "Boat", editors: true });
    expect(wanted.url).toBe(`${CONSOLE}/api/gateway/v1/productions/prod_1/export/editors`);
  });

  it("asks where first and writes the zip there", async () => {
    expect(source).toEqual({ url: `${CONSOLE}/api/gateway/v1/productions/prod_1/export`, name: "Boat 1 2" });
    const ask = vi.fn(async () => path.join(folder, "mine"));
    const saved = await saveExport(source, async () => answer(zip), ask);
    expect(ask).toHaveBeenCalledWith("Boat 1 2.zip");
    expect(saved).toBe(path.join(folder, "mine.zip"));
    expect(fs.readFileSync(path.join(folder, "mine.zip")).equals(zip)).toBe(true);
  });

  it("fetches nothing when the person cancels", async () => {
    const fetchExport = vi.fn(async () => answer(zip));
    expect(await saveExport(source, fetchExport, async () => null)).toBeNull();
    expect(fetchExport).not.toHaveBeenCalled();
  });

  it("keeps the file that is there when the new one is cut off, and says why it could not", async () => {
    const target = path.join(folder, "mine.zip");
    fs.writeFileSync(target, "earlier");
    const choose = async () => target;
    await expect(saveExport(source, async () => answer(zip.subarray(0, 24)), choose)).rejects.toThrow("broke off");
    const refusal = JSON.stringify({ detail: "This production is in the trash." });
    await expect(saveExport(source, async () => answer(refusal, 410, "application/json"), choose)).rejects.toThrow(
      "This production is in the trash.",
    );
    await expect(saveExport(source, async () => answer("<html>", 200, "text/html"), choose)).rejects.toThrow(
      "error 200",
    );
    expect(fs.readdirSync(folder)).toEqual(["mine.zip"]);
    expect(fs.readFileSync(target, "utf-8")).toBe("earlier");
  });

  it("refuses an id that could point anywhere else", () => {
    expect(() => exportSource(CONSOLE, { productionId: "../x", name: "a" })).toThrow("could not be found");
    expect(() => exportSource(CONSOLE, null)).toThrow("could not be found");
  });
});
