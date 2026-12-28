"use client";

import { useState } from "react";

import { useConfirm } from "../../components/dialog-provider";
import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import {
  chooseMediaCleanup,
  errorWords,
  getUpkeep,
  type MediaCleanupChoice,
  type MediaCleanupPreview,
  previewMediaCleanup,
  type UpkeepTask,
} from "../../lib/api-client";
import { formatDateTime, formatFileSize } from "../../lib/format";
import { useLoadData } from "../../lib/use-load-data";

const files = (count: number) => `${count} ${count === 1 ? "file" : "files"}`;
const plain = (text: string) => text.replaceAll("_", " ");

/** The number of days that was typed, and whether it is one the studio takes. */
function daysOf(text: string): { days: number; valid: boolean } {
  const days = /^\d{1,4}$/.test(text.trim()) ? Number(text) : NaN;
  return { days, valid: days >= 1 && days <= 3650 };
}

/** Delete by itself what finished films no longer use. Off until the person switches it on. */
export function MediaCleanupPanel({ title }: { title: string }) {
  const [saved, setSaved] = useState<MediaCleanupChoice | null>(null);
  const [task, setTask] = useState<UpkeepTask | null>(null);
  const [typed, setTyped] = useState<string | null>(null);
  const [preview, setPreview] = useState<MediaCleanupPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirm = useConfirm();

  const text = typed ?? String(saved?.days ?? 30);
  const { days, valid } = daysOf(text);
  // A list for another number of days would promise the wrong files.
  const shown = preview?.days === days ? preview : null;

  const load = async () => {
    const upkeep = await getUpkeep();
    setSaved(upkeep.media_cleanup);
    setTask(upkeep.tasks.find((found) => found.task === "media_cleanup") ?? null);
  };

  const attempt = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await work();
      setError(null);
    } catch (reason) {
      setError(errorWords(reason, "That did not work."));
    } finally {
      setBusy(false);
    }
  };
  useLoadData(() => attempt(load));

  const save = (choice: MediaCleanupChoice) =>
    attempt(async () => {
      await chooseMediaCleanup(choice);
      setTyped(null);
      await load();
    });

  const switchOn = () =>
    attempt(async () => {
      const list = await previewMediaCleanup(days);
      setPreview(list);
      const agreed = await confirm({
        title: saved?.enabled ? "Change the clean-up?" : "Clean up finished films by itself?",
        message:
          `Every day the studio deletes the unused takes and older renders of films that were delivered ${days} or more days ago. ` +
          `Today that is ${files(list.files)} (${formatFileSize(list.bytes)}). The first clean-up is a day from now. ` +
          "Deleted files can only come back from a backup.",
        confirmText: saved?.enabled ? "Change" : "Switch on",
        dangerous: true,
      });
      if (agreed) await chooseMediaCleanup({ enabled: true, days });
      if (agreed) setTyped(null);
      await load();
    });

  return (
    <Panel
      title={title}
      description="A finished film keeps takes and renders that it no longer uses. The studio can delete those some time after delivery. The film itself, its references and its storyboard always stay."
    >
      {saved && (
        <>
          <label className="inline-toggle cleanup-switch">
            <input
              type="checkbox"
              role="switch"
              checked={saved.enabled}
              disabled={busy || (!saved.enabled && !valid)}
              onChange={() => void (saved.enabled ? save({ ...saved, enabled: false }) : switchOn())}
            />
            Clean up finished films automatically
          </label>
          <DaysForm
            text={text}
            valid={valid}
            busy={busy}
            changed={saved.enabled && days !== saved.days}
            onType={setTyped}
            onPreview={() => void attempt(async () => setPreview(await previewMediaCleanup(days)))}
            onSave={() => void switchOn()}
          />
          {saved.enabled && task && <LastRun task={task} />}
          {shown && <Preview list={shown} />}
        </>
      )}
      {error && (
        <SystemMessage tone="critical" title="That did not work">
          {error}
        </SystemMessage>
      )}
    </Panel>
  );
}

function DaysForm({
  text,
  valid,
  busy,
  changed,
  onType,
  onPreview,
  onSave,
}: {
  text: string;
  valid: boolean;
  busy: boolean;
  /** Another number than the one that is in use. */
  changed: boolean;
  onType: (text: string) => void;
  onPreview: () => void;
  onSave: () => void;
}) {
  return (
    <>
      <div className="inline-actions">
        <label htmlFor="cleanup-days">Days after delivery</label>
        <input
          id="cleanup-days"
          className="cleanup-days"
          type="text"
          inputMode="numeric"
          value={text}
          aria-invalid={!valid}
          aria-describedby={valid ? undefined : "cleanup-days-problem"}
          onChange={(event) => onType(event.target.value)}
        />
        <button
          type="button"
          className="secondary-button"
          disabled={busy || !valid}
          onClick={onPreview}
        >
          Show what would be deleted
        </button>
        {changed && (
          <button type="button" className="secondary-button" disabled={busy || !valid} onClick={onSave}>
            Save
          </button>
        )}
      </div>
      {!valid && (
        <p id="cleanup-days-problem" className="help-text" role="alert">
          Enter a whole number of days from 1 to 3650.
        </p>
      )}
    </>
  );
}

function LastRun({ task }: { task: UpkeepTask }) {
  return (
    <p className="help-text">
      {task.last_ok_at
        ? `Last clean-up on ${formatDateTime(task.last_ok_at)}: ${files(Number(task.result?.deleted ?? 0))} deleted. `
        : "Nothing has been deleted yet. "}
      {task.next_run_at && `The next one runs after ${formatDateTime(task.next_run_at)}.`}
    </p>
  );
}

function Preview({ list }: { list: MediaCleanupPreview }) {
  if (list.problems.length > 0) {
    return (
      <SystemMessage tone="warning" title="The storage settings have a mistake">
        Nothing is deleted until this is fixed. {list.problems.join(". ")}.
      </SystemMessage>
    );
  }
  if (list.files === 0) {
    return (
      <SystemMessage tone="info" title="Nothing to delete">
        No film was delivered {list.days} or more days ago with files that it no longer uses.
      </SystemMessage>
    );
  }
  return (
    <>
      <p role="status">
        {files(list.files)}, {formatFileSize(list.bytes)}. Exactly these would be deleted today:
      </p>
      <div className="table-wrap cleanup-list" tabIndex={0} aria-label="Files that would be deleted">
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">Film</th>
              <th scope="col">File</th>
              <th scope="col">Why</th>
              <th scope="col">Size</th>
            </tr>
          </thead>
          <tbody>
            {list.films.flatMap((film) =>
              film.files.map((file) => (
                <tr key={file.asset_id}>
                  <td>{film.title}</td>
                  <td>
                    {plain(file.kind)}
                    {file.shot_id ? `, shot ${file.shot_id}` : ""} <TechnicalName code={file.asset_id} />
                  </td>
                  <td>{plain(file.reason)}</td>
                  <td>{formatFileSize(file.bytes)}</td>
                </tr>
              )),
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
