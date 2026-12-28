"use client";

import { useState, type ReactNode } from "react";

import { useConfirm } from "../../components/dialog-provider";
import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage } from "../../components/status";
import {
  errorWords,
  getUpkeep,
  listBackups,
  type MaintenanceJob,
  restoreBackup,
  type StudioBackup,
  type StudioBackups,
  type StudioUpkeep,
  triggerBackup,
  triggerRestoreTest,
  type UpkeepTask,
} from "../../lib/api-client";
import { shellOpenArtifactDir } from "../../lib/electron-bridge";
import { formatAge, formatDateTime, formatFileSize } from "../../lib/format";
import { withReference } from "../../lib/reference";
import { useIsElectron } from "../../lib/use-is-electron";
import { useLoadData } from "../../lib/use-load-data";
import { SecondCopy } from "./second-copy";

const POLL_MS = 3000;
const IDLE_POLL_MS = 60_000;
const DAY_MS = 86_400_000;

const MADE_BY: Record<StudioBackup["kind"], string> = {
  scheduled: "daily backup",
  manual: "made by you",
  before_update: "saved before an update, without media",
  before_restore: "saved before a restore, without media",
};

const JOB_WORDS: Record<MaintenanceJob["kind"], { running: string; done: string; doneMore: string; failed: string }> = {
  backup: {
    running: "Backing up…",
    done: "The backup is ready",
    doneMore: "It is at the top of the list.",
    failed: "The backup did not work",
  },
  restore: {
    running: "Restoring…",
    done: "The backup is restored",
    doneMore: "Reload other open pages to see the restored productions.",
    failed: "The restore did not work",
  },
  restore_test: {
    running: "Testing the newest backup…",
    done: "The restore test passed",
    doneMore: "The newest backup can be restored.",
    failed: "The restore test did not pass",
  },
};

/** What each part of the upkeep is called when it goes wrong. */
const TASK_FAILED: Record<UpkeepTask["task"], string> = {
  backup: "The daily backup did not work",
  restore_test: "The restore test did not pass",
  trash: "The trash could not be emptied",
  history: "Old records could not be removed",
  media_cleanup: "The clean-up of finished films did not work",
};

function describe(backup: StudioBackup): string {
  const productions = `${backup.productions} ${backup.productions === 1 ? "production" : "productions"}`;
  const files = `${backup.media_files} media ${backup.media_files === 1 ? "file" : "files"}`;
  return [productions, ...(backup.with_media ? [files] : []), MADE_BY[backup.kind]].join(", ");
}

function size(backup: StudioBackup): string {
  const whole = formatFileSize(backup.bytes);
  return backup.added_bytes < backup.bytes ? `${whole}, ${formatFileSize(backup.added_bytes)} of it new` : whole;
}

const count = (value: unknown) => (typeof value === "number" ? value.toLocaleString() : "0");

type Loaded = { state: StudioBackups; upkeep: StudioUpkeep | null; at: number };

/** Copy the whole studio to a folder on this PC, and bring a copy back. */
export function BackupPanel({ title }: { title: string }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Apart from `error`, because the reload after a refused start would clear it at once.
  const [refused, setRefused] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  // How work ended is only news to someone who saw it run.
  const [watched, setWatched] = useState(false);
  const inElectron = useIsElectron();
  const confirm = useConfirm();
  const state = loaded?.state ?? null;
  const upkeep = loaded?.upkeep ?? null;
  const job = state?.job ?? null;
  const running = starting || job?.status === "running";

  const load = async () => {
    const [backups, known] = await Promise.allSettled([listBackups(), getUpkeep()]);
    if (backups.status === "rejected") {
      const reason: unknown = backups.reason;
      setError(errorWords(reason, "Unable to load the backups."));
      return;
    }
    if (backups.value.job?.status === "running") setWatched(true);
    setLoaded({ state: backups.value, upkeep: known.status === "fulfilled" ? known.value : null, at: Date.now() });
    setError(null);
  };
  useLoadData(load, { intervalMs: running ? POLL_MS : IDLE_POLL_MS, key: running });

  const start = async (run: () => Promise<unknown>) => {
    setStarting(true);
    setWatched(true);
    setRefused(null);
    try {
      await run();
      await load();
    } catch (startError) {
      setRefused(errorWords(startError, "That did not start."));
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

  const words = job ? JOB_WORDS[job.kind] : null;
  const failures = (upkeep?.tasks ?? []).filter((task) => task.error);

  return (
    <Panel
      id="backups"
      title={title}
      description="A backup holds every production, script, clip and finished video. API keys are not in it: enter those again on a new PC."
    >
      {loaded && <Facts {...loaded} running={running} onTest={() => void start(triggerRestoreTest)} />}
      <div className="inline-actions">
        <button type="button" className="primary-button" disabled={running} onClick={() => void start(triggerBackup)}>
          {running && (job?.kind ?? "backup") === "backup" ? "Backing up…" : "Back up now"}
        </button>
        {inElectron && state && state.backups.length > 0 && (
          <button type="button" className="secondary-button" onClick={() => void shellOpenArtifactDir(state.folder)}>
            Open the backup folder
          </button>
        )}
      </div>
      <div aria-live="polite">
        {job?.status === "running" && words && (
          <SystemMessage tone="info" title={words.running}>
            This can take several minutes when there is a lot of video. Keep the studio running.
          </SystemMessage>
        )}
        {watched && !starting && job?.status === "finished" && words && (
          <SystemMessage tone="success" title={words.done}>
            {words.doneMore}
          </SystemMessage>
        )}
        {watched && !starting && job?.status === "failed" && words && (
          <SystemMessage tone="critical" title={words.failed}>
            {withReference(job.error ?? "", job.request_id)}
          </SystemMessage>
        )}
        {failures
          .filter((task) => !(watched && job?.status === "failed" && job.kind === task.task))
          .map((task) => (
            <SystemMessage key={task.task} tone="warning" title={TASK_FAILED[task.task]}>
              {task.error}
              {task.next_run_at && ` The studio tries again by itself after ${formatDateTime(task.next_run_at)}.`}
            </SystemMessage>
          ))}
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
      {state && (
        <p className="help-text">
          Backups are saved in <span className="mono-id">{state.folder}</span>. The studio keeps one for each of the last
          7 days and 4 weeks. The ones you make stay until you delete their folder.
        </p>
      )}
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
                  <td>{size(backup)}</td>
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
      <SecondCopy onBroughtBack={() => void load()} />
    </Panel>
  );
}

function Fact({ label, badge, children }: { label: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>
        {badge} {children}
      </dd>
    </div>
  );
}

/** The state of the backups at a glance: how old, whether tested, and what is next. */
function Facts({ state, upkeep, at, running, onTest }: Loaded & { running: boolean; onTest: () => void }) {
  const last = state.backups.find((backup) => backup.with_media);
  const isRecent = last !== undefined && at - new Date(last.created_at).getTime() < DAY_MS;
  const task = (name: UpkeepTask["task"]) => upkeep?.tasks.find((found) => found.task === name);
  const test = task("restore_test");
  const next = task("backup")?.next_run_at;
  return (
    <dl className="brief-list backup-facts" aria-label="Backups at a glance">
      <Fact
        label="Last backup"
        badge={
          <StatusBadge tone={isRecent ? "healthy" : "warning"}>
            {isRecent ? "Up to date" : last ? "Older than a day" : "None yet"}
          </StatusBadge>
        }
      >
        {last ? `${formatDateTime(last.created_at)} (${formatAge(last.created_at, at)})` : "Nothing is backed up."}
      </Fact>
      {upkeep && (
        <Fact
          label="Restore test"
          badge={
            <StatusBadge tone={test?.error ? "critical" : test?.last_ok_at ? "healthy" : "neutral"}>
              {test?.error ? "Failed" : test?.last_ok_at ? "Passed" : "Not tested yet"}
            </StatusBadge>
          }
        >
          {test?.error && test.failed_at && `Tried on ${formatDateTime(test.failed_at)}. `}
          {test?.last_ok_at
            ? `Restore tested on ${formatDateTime(test.last_ok_at)}: ${count(test.result?.rows)} records came back, ` +
              `and ${count(test.result?.media_checked)} of ${count(test.result?.media_files)} media files were read in full.`
            : "Once a week the studio restores its newest backup into a database of its own, to be sure that it works."}{" "}
          <button type="button" className="secondary-button" disabled={running || !last} onClick={onTest}>
            Test now
          </button>
        </Fact>
      )}
      {upkeep && (
        <Fact label="Next backup">
          {!upkeep.on
            ? "Off. STUDIO_UPKEEP switches off the studio's own backups."
            : next && new Date(next).getTime() > at
              ? `After ${formatDateTime(next)}, as soon as the studio is running and no film is being made.`
              : upkeep.waiting
                ? "As soon as the film that is being made now is done."
                : "In a few minutes."}
        </Fact>
      )}
    </dl>
  );
}
