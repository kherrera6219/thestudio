/**
 * Client-side download utilities (5C).
 *
 * Both helpers work in the browser via the Blob + object-URL pattern.
 * In a future Electron port, replace the anchor-click path with
 * `window.electronAPI.showSaveDialog(blob)` via the IPC bridge.
 */

/** Save a file exactly as it came. */
export function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  // Revoke after a tick so the browser has time to initiate the download.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Download any JSON-serialisable value as a pretty-printed .json file. */
export function downloadJson(data: unknown, filename: string): void {
  const blob = new Blob([JSON.stringify(data, null, 2)], {
    type: "application/json",
  });
  triggerDownload(blob, filename.endsWith(".json") ? filename : `${filename}.json`);
}

/** Download plain text as a .txt file, with characters Windows refuses taken out of the name. */
export function downloadText(text: string, filename: string): void {
  const safe = filename.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").trim() || "file";
  triggerDownload(new Blob([text], { type: "text/plain;charset=utf-8" }), `${safe}.txt`);
}

/**
 * Download an array of flat objects as a .csv file.
 * Column order matches the keys of the first row.
 * Every value is quoted, with quotes inside it doubled, as spreadsheets expect (RFC 4180).
 */
export function downloadCsv(rows: Record<string, unknown>[], filename: string): void {
  if (rows.length === 0) return;
  const headers = Object.keys(rows[0]);
  const escape = (v: unknown) => `"${String(v ?? "").replaceAll('"', '""')}"`;
  const lines = [
    headers.join(","),
    ...rows.map((row) => headers.map((h) => escape(row[h])).join(",")),
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/csv" });
  triggerDownload(blob, filename.endsWith(".csv") ? filename : `${filename}.csv`);
}
