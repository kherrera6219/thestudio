"use client";

import { useState } from "react";

import { studioEditorExportUrl } from "../lib/api-client";
import { electronSaveExport } from "../lib/electron-bridge";
import { useIsElectron } from "../lib/use-is-electron";
import { safeFileName } from "../lib/video-files";

/** Take the cut to Premiere Pro or DaVinci Resolve: its timeline with every file. */
export function ExportForEditors({ productionId, title }: { productionId: string; title: string }) {
  const inElectron = useIsElectron();
  const [note, setNote] = useState<{ text: string; bad?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const label = "Export for Premiere and Resolve";
  const name = `${title} for editors`;

  async function save() {
    setBusy(true);
    setNote({ text: "Exporting. A long film takes a few minutes." });
    try {
      const saved = await electronSaveExport({ productionId, name, editors: true });
      setNote(saved?.error ? { text: saved.error, bad: true } : saved?.path ? { text: `Saved to ${saved.path}` } : null);
    } catch {
      setNote({ text: "That did not work. Try again.", bad: true });
    } finally {
      setBusy(false);
    }
  }

  if (!inElectron) {
    return (
      <a className="secondary-button" href={studioEditorExportUrl(productionId)} download={`${safeFileName(name)}.zip`}>
        {label}
      </a>
    );
  }
  return (
    <>
      <button type="button" className="secondary-button" disabled={busy} onClick={() => void save()}>
        {busy ? "Exporting…" : label}
      </button>
      {note && (
        <span role={note.bad ? "alert" : "status"} className={note.bad ? "video-actions-error" : "muted"}>
          {note.text}
        </span>
      )}
    </>
  );
}
