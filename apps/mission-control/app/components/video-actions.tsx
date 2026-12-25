"use client";

import { useState } from "react";

import { studioAssetUrl } from "../lib/api-client";
import { electronOpenVideo, electronSaveVideo, type VideoFileResult } from "../lib/electron-bridge";
import { useIsElectron } from "../lib/use-is-electron";
import { safeFileName } from "../lib/video-files";

type Note = { tone: "status" | "alert"; text: string };

/** Save a video, or open it in the PC's own video app. A web browser can only save. */
export function VideoActions({
  productionId,
  assetId,
  name,
}: {
  productionId: string;
  assetId: string;
  name: string;
}) {
  const inElectron = useIsElectron();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note | null>(null);

  async function run(
    work: (request: { productionId: string; assetId: string; name: string }) => Promise<VideoFileResult | null>,
    done: (result: VideoFileResult) => string,
  ) {
    setBusy(true);
    setNote({ tone: "status", text: "Getting the video..." });
    try {
      const result = await work({ productionId, assetId, name });
      if (!result || result.cancelled) {
        setNote(null);
      } else if (result.error) {
        setNote({ tone: "alert", text: result.error });
      } else {
        setNote({ tone: "status", text: done(result) });
      }
    } catch {
      setNote({ tone: "alert", text: "That did not work. Try again." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="video-actions">
      {inElectron ? (
        <>
          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={() => void run(electronSaveVideo, (result) => `Saved to ${result.path}`)}
          >
            Save video
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={busy}
            onClick={() => void run(electronOpenVideo, () => "Opened in your video app.")}
          >
            Open in my player
          </button>
        </>
      ) : (
        <a className="secondary-button" href={studioAssetUrl(productionId, assetId)} download={safeFileName(name)}>
          Save video
        </a>
      )}
      {note && (
        <span role={note.tone} className={note.tone === "alert" ? "video-actions-error" : "muted"}>
          {note.text}
        </span>
      )}
    </div>
  );
}
