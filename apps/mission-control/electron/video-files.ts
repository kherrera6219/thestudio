/**
 * Videos the console saves to disk or hands to the PC's own video app.
 *
 * The page only names a production and an asset; the main process fetches the
 * file itself through the console's gateway proxy. Only video types are written,
 * with an extension chosen here, so nothing the page or the server says can turn
 * "open this file" into running a program.
 */
import { randomUUID } from "crypto";
import fs from "fs";
import path from "path";
import { Readable } from "stream";
import { pipeline } from "stream/promises";
import type { ReadableStream as NodeReadableStream } from "stream/web";
import type { ExportRequest, VideoFileRequest } from "../app/lib/electron-bridge";
import { withReference } from "../app/lib/reference";
import { safeFileName } from "../app/lib/video-files";

export type FetchVideo = (url: string) => Promise<Response>;

const EXTENSIONS: Record<string, string> = {
  "video/mp4": ".mp4",
  "video/quicktime": ".mov",
  "video/webm": ".webm",
};
const ID = /^[A-Za-z0-9_-]{1,128}$/;

export type VideoSource = { url: string; assetId: string; name: string };

/** Check what the page asked for. Throws when an id could point anywhere else. */
export function videoSource(consoleUrl: string, request: unknown): VideoSource {
  const { productionId, assetId, name } = (request ?? {}) as Partial<VideoFileRequest>;
  if (
    typeof productionId !== "string" ||
    typeof assetId !== "string" ||
    !ID.test(productionId) ||
    !ID.test(assetId)
  ) {
    throw new Error("That video could not be found.");
  }
  return {
    url: `${consoleUrl}/api/gateway/v1/productions/${productionId}/assets/${assetId}/content`,
    assetId,
    name: safeFileName(typeof name === "string" ? name : ""),
  };
}

async function requestVideo(source: VideoSource, fetchVideo: FetchVideo) {
  const response = await fetchVideo(source.url);
  if (!response.ok || !response.body) {
    await response.body?.cancel();
    const words =
      response.status === 404
        ? "The studio no longer has this video file."
        : `The studio could not send the video (error ${response.status}).`;
    throw new Error(withReference(words, response.headers.get("x-correlation-id")));
  }
  const type = (response.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
  const extension = EXTENSIONS[type];
  if (!extension) {
    await response.body.cancel();
    throw new Error("That file is not a video.");
  }
  return { body: response.body, extension };
}

/** Write beside the target first, so a broken download never leaves half a video there. */
async function writeWhole(
  body: ReadableStream<Uint8Array>,
  target: string,
  check: (partial: string) => Promise<void> = async () => undefined,
): Promise<void> {
  const partial = `${target}.${randomUUID()}.part`;
  try {
    await pipeline(Readable.fromWeb(body as NodeReadableStream), fs.createWriteStream(partial));
    await check(partial);
    await fs.promises.rename(partial, target);
  } catch (error) {
    await fs.promises.rm(partial, { force: true });
    throw error;
  }
}

/**
 * A local copy of the video, for the video app to open or to save from. An asset never changes, so a copy that is
 * already there is used again; it may also be open, and locked, in the player.
 */
export async function playbackCopy(
  source: VideoSource,
  fetchVideo: FetchVideo,
  folder: string,
): Promise<string> {
  const own = path.join(folder, source.assetId);
  const existing = await fs.promises.readdir(own).catch(() => [] as string[]);
  const ready = existing.find((file) => Object.values(EXTENSIONS).includes(path.extname(file)));
  if (ready) {
    return path.join(own, ready);
  }
  const { body, extension } = await requestVideo(source, fetchVideo);
  await fs.promises.mkdir(own, { recursive: true });
  const file = path.join(own, `${source.name}${extension}`);
  await writeWhole(body, file);
  return file;
}

/**
 * Save a video where the person chooses. It is fetched whole first: the save
 * window can stay open for minutes, longer than a paused download survives.
 * Null when the person cancels.
 */
export async function saveVideo(
  source: VideoSource,
  fetchVideo: FetchVideo,
  folder: string,
  chooseTarget: (fileName: string, extension: string) => Promise<string | null>,
): Promise<string | null> {
  const copy = await playbackCopy(source, fetchVideo, folder);
  const extension = path.extname(copy);
  const target = await chooseTarget(`${source.name}${extension}`, extension);
  if (!target) {
    return null;
  }
  // Typing a name without its extension would leave a file no player opens.
  const file = path.extname(target).toLowerCase() === extension ? target : `${target}${extension}`;
  await fs.promises.copyFile(copy, file);
  return file;
}

/** Check which production the page wants exported. Throws when an id could point anywhere else. */
export function exportSource(consoleUrl: string, request: unknown): { url: string; name: string } {
  const { productionId, name, editors } = (request ?? {}) as Partial<ExportRequest>;
  if (typeof productionId !== "string" || !ID.test(productionId)) {
    throw new Error("That production could not be found.");
  }
  return {
    url: `${consoleUrl}/api/gateway/v1/productions/${productionId}/export${editors === true ? "/editors" : ""}`,
    name: safeFileName(typeof name === "string" ? name : ""),
  };
}

// The last record of a zip, which is 22 bytes long because the studio writes no comment.
const ZIP_END = Buffer.from([0x50, 0x4b, 0x05, 0x06]);
const ZIP_END_BYTES = 22;

/** Whether a zip was written to its end: a connection that was cut off can look like a finished one. */
async function isWholeZip(file: string): Promise<boolean> {
  const handle = await fs.promises.open(file, "r");
  try {
    const { size } = await handle.stat();
    const end = Buffer.alloc(ZIP_END.length);
    if (size < ZIP_END_BYTES) return false;
    await handle.read(end, 0, end.length, size - ZIP_END_BYTES);
    return end.equals(ZIP_END);
  } finally {
    await handle.close();
  }
}

/**
 * Save a production as one zip where the person chooses. It is asked first and written straight
 * there: a long film would otherwise need its size twice on the disk. Null when they cancel.
 */
export async function saveExport(
  source: { url: string; name: string },
  fetchExport: FetchVideo,
  chooseTarget: (fileName: string) => Promise<string | null>,
): Promise<string | null> {
  const chosen = await chooseTarget(`${source.name}.zip`);
  if (!chosen) {
    return null;
  }
  const target = path.extname(chosen).toLowerCase() === ".zip" ? chosen : `${chosen}.zip`;
  const response = await fetchExport(source.url);
  const type = (response.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
  if (!response.ok || !response.body || type !== "application/zip") {
    const answer: unknown = await response.json().catch(() => null);
    const detail = (answer as { detail?: unknown } | null)?.detail;
    const words =
      typeof detail === "string" ? detail : `The studio could not export this production (error ${response.status}).`;
    throw new Error(withReference(words, response.headers.get("x-correlation-id")));
  }
  const broke = "The export broke off before its end. Nothing was saved; try again.";
  await writeWhole(response.body, target, async (partial) => {
    if (!(await isWholeZip(partial))) throw new Error(broke);
  });
  return target;
}

/** Drop the copies of earlier sessions. One still open in a player stays until next time. */
export async function clearPlaybackCopies(folder: string): Promise<void> {
  const copies = await fs.promises.readdir(folder).catch(() => [] as string[]);
  await Promise.all(
    copies.map((copy) =>
      fs.promises.rm(path.join(folder, copy), { recursive: true, force: true }).catch(() => undefined),
    ),
  );
}
