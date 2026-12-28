import type { ReactNode } from "react";

import { StatusBadge } from "../../components/status";
import type { StudioBackups, StudioUpkeep, UpkeepTask } from "../../lib/api-client";
import { formatAge, formatDateTime } from "../../lib/format";

const DAY_MS = 86_400_000;

/** The backups with the studio's own upkeep, as they were at a moment. */
export type Loaded = { state: StudioBackups; upkeep: StudioUpkeep | null; at: number };

const count = (value: unknown) => (typeof value === "number" ? value.toLocaleString() : "0");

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
export function Facts({ state, upkeep, at, running, onTest }: Loaded & { running: boolean; onTest: () => void }) {
  const last = state.backups.find((backup) => backup.with_media);
  const isRecent = last !== undefined && at - new Date(last.created_at).getTime() < DAY_MS;
  const task = (name: UpkeepTask["task"]) => upkeep?.tasks.find((found) => found.task === name);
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
        <Fact label="Restore test" badge={<TestBadge test={task("restore_test")} />}>
          {testWords(task("restore_test"))}{" "}
          <button type="button" className="secondary-button" disabled={running || !last} onClick={onTest}>
            Test now
          </button>
        </Fact>
      )}
      {upkeep && <Fact label="Next backup">{nextWords(upkeep, task("backup")?.next_run_at, at)}</Fact>}
    </dl>
  );
}

function TestBadge({ test }: { test: UpkeepTask | undefined }) {
  if (test?.error) return <StatusBadge tone="critical">Failed</StatusBadge>;
  if (test?.last_ok_at) return <StatusBadge tone="healthy">Passed</StatusBadge>;
  return <StatusBadge tone="neutral">Not tested yet</StatusBadge>;
}

function testWords(test: UpkeepTask | undefined): string {
  const tried = test?.error && test.failed_at ? `Tried on ${formatDateTime(test.failed_at)}. ` : "";
  if (!test?.last_ok_at) {
    return `${tried}Once a week the studio restores its newest backup into a database of its own, to be sure that it works.`;
  }
  const { rows, media_checked: checked, media_files: files } = test.result ?? {};
  return (
    `${tried}Restore tested on ${formatDateTime(test.last_ok_at)}: ${count(rows)} records came back, ` +
    `and ${count(checked)} of ${count(files)} media files were read in full.`
  );
}

function nextWords({ on, waiting }: StudioUpkeep, next: string | null | undefined, at: number): string {
  if (!on) return "Off. STUDIO_UPKEEP switches off the studio's own backups.";
  if (next && new Date(next).getTime() > at) {
    return `After ${formatDateTime(next)}, as soon as the studio is running and no film is being made.`;
  }
  return waiting ? "As soon as the film that is being made now is done." : "In a few minutes.";
}
