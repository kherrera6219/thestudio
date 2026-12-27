"use client";

import { useState } from "react";

import { useConfirm } from "../../components/dialog-provider";
import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import { listBackups, restoreBackup, triggerBackup, type StudioBackup, type StudioBackups } from "../../lib/api-client";
import { shellOpenArtifactDir } from "../../lib/electron-bridge";
import { formatDateTime, formatFileSize } from "../../lib/format";
import { useIsElectron } from "../../lib/use-is-electron";
import { useLoadData } from "../../lib/use-load-data";

const POLL_MS = 3000;

function describe(backup: StudioBackup): string {
  const productions = `${backup.productions} ${backup.productions === 1 ? "production" : "productions"}`;
  const files = `${backup.media_files} media ${backup.media_files === 1 ? "file" : "files"}`;
  if (backup.with_media) return `${productions}, ${files}`;
  const moment = backup.name.startsWith("studio-before-update-") ? "an update" : "a restore";
  return `${productions}, saved before ${moment}, without media`;
}

/** Copy the whole studio to a folder on this PC, and bring a copy back. */
export function BackupPanel({ title }: { title: string }) {
  const [state, setState] = useState<StudioBackups | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Apart from `error`, because the reload after a refused start would clear it at once.
  const [refused, setRefused] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const inElectron = useIsElectron();
  const confirm = useConfirm();
  const job = state?.job ?? null;
  const running = starting || job?.status === "running";

  const load = async () => {
    try {
      setState(await listBackups());
      setError(null);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Unable to load the backups.");
    }
  };
  useLoadData(load, { intervalMs: running ? POLL_MS : undefined, key: running });

  const start = async (run: () => Promise<unknown>) => {
    setStarting(true);
    setRefused(null);
    try {
      await run();
      await load();
    } catch (startError) {
      setRefused(startError instanceof Error ? startError.message : "That did not start.");
    } finally {
      setStarting(false);
    }
  };

  const restore = async (backup: StudioBackup) => {
    const confirmed = await confirm({
      title: "Restore this backup?",
      message:
        `Everything in the studio goes back to ${formatDateTime(backup.created_at)}. Productions made or ` +
        "changed after that are replaced. Money already spent stays counted. The current state is saved as a backup first.",
      confirmText: "Restore",
      dangerous: true,
    });
    if (confirmed) await start(() => restoreBackup(backup.name));
  };

  return (
    <Panel
      title={title}
      description="A backup holds every production, script, clip and finished video. API keys are not in it: enter those again on a new PC."
    >
      <div className="inline-actions">
        <button type="button" className="primary-button" disabled={running} onClick={() => void start(triggerBackup)}>
          {running && job?.kind !== "restore" ? "Backing up…" : "Back up now"}
        </button>
        {inElectron && state && state.backups.length > 0 && (
          <button type="button" className="secondary-button" onClick={() => void shellOpenArtifactDir(state.folder)}>
            Open the backup folder
          </button>
        )}
      </div>
      {state && (
        <p className="help-text">
          Backups are saved in <span className="mono-id">{state.folder}</span>. Copy one to another drive to keep it
          safe if this PC fails.
        </p>
      )}
      <div aria-live="polite">
        {job?.status === "running" && (
          <SystemMessage tone="info" title={job.kind === "restore" ? "Restoring…" : "Backing up…"}>
            This can take several minutes when there is a lot of video. Keep the studio running.
          </SystemMessage>
        )}
        {job?.status === "finished" && (
          <SystemMessage tone="success" title={job.kind === "restore" ? "The backup is restored" : "The backup is ready"}>
            {job.kind === "restore"
              ? "Reload other open pages to see the restored productions."
              : "It is at the top of the list."}
          </SystemMessage>
        )}
        {job?.status === "failed" && (
          <SystemMessage
            tone="critical"
            title={job.kind === "restore" ? "The restore did not work" : "The backup did not work"}
          >
            {job.error}
          </SystemMessage>
        )}
        {refused && (
          <SystemMessage tone="critical" title="It did not start">
            {refused}
          </SystemMessage>
        )}
        {error && (
          <SystemMessage tone="warning" title="Backups are unavailable">
            {error}
          </SystemMessage>
        )}
      </div>
      {state && state.backups.length > 0 && (
        <div className="table-wrap" tabIndex={0} aria-label="Backups">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Made</th>
                <th scope="col">Holds</th>
                <th scope="col">Size</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {state.backups.map((backup) => (
                <tr key={backup.name}>
                  <td>{formatDateTime(backup.created_at)}</td>
                  <td>{describe(backup)}</td>
                  <td>{formatFileSize(backup.bytes)}</td>
                  <td>
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={running}
                      aria-label={`Restore the backup of ${formatDateTime(backup.created_at)}`}
                      onClick={() => void restore(backup)}
                    >
                      Restore
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
