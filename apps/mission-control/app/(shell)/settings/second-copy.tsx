"use client";

import { useState } from "react";

import { useConfirm } from "../../components/dialog-provider";
import { StatusBadge, SystemMessage, type StatusTone } from "../../components/status";
import { electronSecondCopy, type BackupMirrorStatus, type SecondCopyAction } from "../../lib/electron-bridge";
import { formatDateTime } from "../../lib/format";
import { useIsElectron } from "../../lib/use-is-electron";
import { useLoadData } from "../../lib/use-load-data";

const POLL_MS = 2000;
const IDLE_POLL_MS = 30_000;

const BADGES: Record<BackupMirrorStatus["state"], { tone: StatusTone; text: string }> = {
  none: { tone: "neutral", text: "Not set up" },
  away: { tone: "neutral", text: "Not connected" },
  copying: { tone: "info", text: "Copying" },
  bringing_back: { tone: "info", text: "Copying to this PC" },
  failed: { tone: "critical", text: "Did not work" },
  ok: { tone: "healthy", text: "Up to date" },
};

const backups = (count: number) => `${count} ${count === 1 ? "backup" : "backups"}`;

function explain(status: BackupMirrorStatus): string {
  const percent = status.progress === null ? "" : ` ${Math.floor(status.progress * 100)}% done.`;
  const last = status.lastOkAt ? ` The last copy was finished on ${formatDateTime(status.lastOkAt)}.` : " Nothing has been copied yet.";
  switch (status.state) {
    case "none":
      return "Your backups are only on this PC. Choose another drive, or a folder that OneDrive, Dropbox or Google Drive keeps in the cloud.";
    case "copying":
      return `The backups are being copied.${percent}`;
    case "bringing_back":
      return `The backups are being copied to this PC.${percent}`;
    case "away":
      return `The drive or folder is not there right now. Copying goes on by itself when it is back.${last}`;
    default:
      return `${backups(status.copies)} there.${last}`;
  }
}

/** A second copy of the backups on another drive. The desktop app makes it. */
export function SecondCopy({ onBroughtBack }: { onBroughtBack: () => void }) {
  const inElectron = useIsElectron();
  const [status, setStatus] = useState<BackupMirrorStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const confirm = useConfirm();
  const busy = status?.state === "copying" || status?.state === "bringing_back";

  const ask = async (action: SecondCopyAction) => {
    try {
      const answer = await electronSecondCopy(action);
      if (status?.state === "bringing_back" && answer?.broughtBack) onBroughtBack();
      setStatus(answer);
      if (action !== "status") setError(null);
    } catch (askError) {
      // Electron puts the name of the call in front of what went wrong.
      const text = askError instanceof Error ? askError.message : "That did not work.";
      setError(text.replace(/^Error invoking remote method '[^']*': (?:\w*Error: )?/, ""));
    }
  };
  useLoadData(() => (inElectron ? ask("status") : undefined), {
    intervalMs: inElectron ? (busy ? POLL_MS : IDLE_POLL_MS) : undefined,
    key: `${inElectron} ${busy}`,
  });

  const stop = async () => {
    const confirmed = await confirm({
      title: "Stop making a second copy?",
      message: "New backups are then only on this PC. What was copied stays where it is.",
      confirmText: "Stop copying",
    });
    if (confirmed) await ask("forget");
  };

  return (
    <section className="second-copy" aria-labelledby="second-copy-title">
      <h3 id="second-copy-title">Second copy</h3>
      {!inElectron && (
        <p className="help-text">
          The desktop app can keep a second copy of the backups on another drive or in a synced folder. In a
          browser this is not available: copy the backup folder yourself.
        </p>
      )}
      {status && (
        <>
          <p>
            <StatusBadge tone={BADGES[status.state].tone}>{BADGES[status.state].text}</StatusBadge> {explain(status)}
          </p>
          {status.folder && (
            <p className="help-text">
              In <span className="mono-id">{status.folder}</span>. Anyone who can open that place can see your films;
              the backups are not locked with a password.
            </p>
          )}
          <div aria-live="polite">
            {status.error && (
              <SystemMessage tone="critical" title="The second copy did not work">
                {status.error}
              </SystemMessage>
            )}
            {status.overdueDays > 0 && status.folder && !busy && (
              <SystemMessage tone="warning" title={`No second copy for ${status.overdueDays} days`}>
                {status.state === "away" ? "Plug in the drive, or choose another place." : "If this PC fails, newer work is lost."}
              </SystemMessage>
            )}
            {status.overdueDays > 0 && !status.folder && !status.declined && (
              <SystemMessage
                tone="info"
                title="A second copy keeps your films safe if this PC fails"
                action={
                  <button type="button" className="secondary-button" onClick={() => void ask("decline")}>
                    No, thanks
                  </button>
                }
              >
                It takes one click to choose a place. The studio does the rest.
              </SystemMessage>
            )}
            {status.broughtBack !== null && !busy && (
              <SystemMessage tone="success" title={`${backups(status.broughtBack)} copied to this PC`}>
                Choose one in the list above to restore it.
              </SystemMessage>
            )}
          </div>
          <div className="inline-actions">
            <button type="button" className="secondary-button" disabled={busy} onClick={() => void ask("choose")}>
              {status.folder ? "Choose another place" : "Choose a place"}
            </button>
            {status.folder && (
              <>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={busy || status.state === "away"}
                  onClick={() => void ask("copy")}
                >
                  Copy now
                </button>
                {status.onlyThere > 0 && (
                  <button type="button" className="secondary-button" disabled={busy} onClick={() => void ask("bring_back")}>
                    Bring {backups(status.onlyThere)} to this PC
                  </button>
                )}
                <button type="button" className="secondary-button" onClick={() => void stop()}>
                  Stop
                </button>
              </>
            )}
          </div>
        </>
      )}
      {error && (
        <SystemMessage tone="critical" title="That did not work">
          {error}
        </SystemMessage>
      )}
    </section>
  );
}
