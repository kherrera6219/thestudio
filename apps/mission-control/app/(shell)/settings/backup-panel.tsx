"use client";

import { useState } from "react";

import { useConfirm } from "../../components/dialog-provider";
import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import {
  errorWords,
  getUpkeep,
  listBackups,
  type MaintenanceJob,
  restoreBackup,
  type StudioBackup,
  type StudioBackups,
  triggerBackup,
  triggerRestoreTest,
  type UpkeepTask,
} from "../../lib/api-client";
import { shellOpenArtifactDir } from "../../lib/electron-bridge";
import { formatDateTime, formatFileSize } from "../../lib/format";
import { withReference } from "../../lib/reference";
import { useIsElectron } from "../../lib/use-is-electron";
import { useLoadData } from "../../lib/use-load-data";
import { Facts, type Loaded } from "./backup-facts";
import { SecondCopy } from "./second-copy";

const POLL_MS = 3000;
const IDLE_POLL_MS = 60_000;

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

/** The backups, looked at often while something is copied, and the work that a button starts. */
function useBackups() {
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Apart from `error`, because the reload after a refused start would clear it at once.
  const [refused, setRefused] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  // How work ended is only news to someone who saw it run.
  const [watched, setWatched] = useState(false);
  const job = loaded?.state.job ?? null;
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

  return { loaded, job, running, watched: watched && !starting, refused, error, load, start };
}

/** Copy the whole studio to a folder on this PC, and bring a copy back. */
export function BackupPanel({ title }: { title: string }) {
  const { loaded, job, running, watched, refused, error, load, start } = useBackups();
  const inElectron = useIsElectron();
  const confirm = useConfirm();
  const state = loaded?.state;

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
      <News
        job={job}
        watched={watched}
        tasks={loaded?.upkeep?.tasks ?? []}
        refused={refused}
        error={error}
      />
      {state && <BackupList state={state} running={running} onRestore={(backup) => void restore(backup)} />}
      <SecondCopy onBroughtBack={() => void load()} />
    </Panel>
  );
}

/** How the last work went, and what the studio's own upkeep could not do. */
function News({
  job,
  watched,
  tasks,
  refused,
  error,
}: {
  job: MaintenanceJob | null;
  watched: boolean;
  tasks: UpkeepTask[];
  refused: string | null;
  error: string | null;
}) {
  const reported = watched && job?.status === "failed" ? job.kind : null;
  return (
    <div aria-live="polite">
      {job && <JobNews job={job} watched={watched} />}
      {tasks
        .filter((task) => task.error && task.task !== reported)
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
  );
}

function JobNews({ job, watched }: { job: MaintenanceJob; watched: boolean }) {
  const words = JOB_WORDS[job.kind];
  if (job.status === "running") {
    return (
      <SystemMessage tone="info" title={words.running}>
        This can take several minutes when there is a lot of video. Keep the studio running.
      </SystemMessage>
    );
  }
  if (!watched) return null;
  return job.status === "failed" ? (
    <SystemMessage tone="critical" title={words.failed}>
      {withReference(job.error ?? "", job.request_id)}
    </SystemMessage>
  ) : (
    <SystemMessage tone="success" title={words.done}>
      {words.doneMore}
    </SystemMessage>
  );
}

function BackupList({
  state,
  running,
  onRestore,
}: {
  state: StudioBackups;
  running: boolean;
  onRestore: (backup: StudioBackup) => void;
}) {
  return (
    <>
      <p className="help-text">
        Backups are saved in <span className="mono-id">{state.folder}</span>. The studio keeps one for each of the last
        7 days and 4 weeks. The ones you make stay until you delete their folder.
      </p>
      {state.backups.length > 0 && (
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
                      onClick={() => onRestore(backup)}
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
    </>
  );
}
