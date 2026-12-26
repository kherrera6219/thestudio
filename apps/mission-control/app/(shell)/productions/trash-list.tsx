"use client";

import { useState } from "react";
import Link from "next/link";

import { useConfirm } from "../../components/dialog-provider";
import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { MoreProductions, ProductionFilterBar } from "../../components/production-list-tools";
import { EmptyState, StatusBadge, SystemMessage } from "../../components/status";
import {
  deleteStudioProductionForGood,
  restoreStudioProduction,
  type StudioProductionEntry,
} from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import { usd } from "../../lib/studio";
import { useProductions } from "../../lib/use-productions";

function timeLeft(days: number | null | undefined): string {
  if (days === null || days === undefined) return "Kept until you delete it";
  if (days === 0) return "Removed soon";
  return days === 1 ? "1 day left" : `${days} days left`;
}

/** Productions that were deleted: put them back, or delete them for good. */
export function TrashList() {
  const [query, setQuery] = useState("");
  const list = useProductions({ query, trash: true });
  const [working, setWorking] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<{ text: string; open?: string } | null>(null);
  const confirm = useConfirm();

  async function run(film: StudioProductionEntry, work: () => Promise<unknown>, said: { text: string; open?: string }) {
    setWorking(film.production_id);
    setProblem(null);
    setDone(null);
    try {
      await work();
      setDone(said);
      await list.reload();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "That did not work. Try again.");
    } finally {
      setWorking(null);
    }
  }

  const putBack = (film: StudioProductionEntry) =>
    run(film, () => restoreStudioProduction(film.production_id), {
      text: `"${film.title}" is back in Productions.`,
      open: film.production_id,
    });

  async function deleteForGood(film: StudioProductionEntry) {
    const sure = await confirm({
      title: "Delete this production for good?",
      message:
        `"${film.title}": its script, pictures, clips and finished films are deleted from this PC. ` +
        "This can't be undone. What it cost and what was approved stay in your records, and backups " +
        "you made earlier still hold it until you delete them.",
      confirmText: "Delete for good",
      dangerous: true,
    });
    if (sure) {
      await run(film, () => deleteStudioProductionForGood(film.production_id), {
        text: `"${film.title}" was deleted for good.`,
      });
    }
  }

  return (
    <>
      <p className="muted">
        Deleted productions wait here before they are removed for good. Until then, Undo brings one back as it was.
      </p>
      <ProductionFilterBar query={query} onQuery={setQuery} />
      {problem && (
        <SystemMessage tone="critical" title="That did not work">
          {problem}
          <OperatorAuthErrorAction error={problem} />
        </SystemMessage>
      )}
      {done && (
        <SystemMessage tone="success" title={done.text}>
          {done.open && <Link href={`/productions/detail?id=${encodeURIComponent(done.open)}`}>Open it</Link>}
        </SystemMessage>
      )}
      {list.loading && <p className="muted">Loading the trash...</p>}
      {list.error && (
        <SystemMessage tone="critical" title="The trash is unavailable">
          {list.error}
          <OperatorAuthErrorAction error={list.error} />
        </SystemMessage>
      )}
      {!list.loading && !list.error && list.productions.length === 0 && (
        <EmptyState title={query.trim() ? "Nothing in the trash matches" : "The trash is empty"} compact>
          {query.trim() ? "Try other words." : "To delete a production, open it and choose Move to trash."}
        </EmptyState>
      )}
      <ul className="card-list" aria-label="Trash" aria-busy={list.busy}>
        {list.productions.map((film) => (
          <li key={film.production_id} className="info-card">
            <div className="panel-title-row">
              <h3>{film.title}</h3>
              <StatusBadge tone={(film.days_left ?? 30) <= 3 ? "warning" : "neutral"}>
                {timeLeft(film.days_left)}
              </StatusBadge>
            </div>
            <dl className="card-meta">
              <div>
                <dt>Spent</dt>
                <dd>{usd(film.cost_actual_usd ?? 0)}</dd>
              </div>
              {film.deleted_at && (
                <div>
                  <dt>Deleted</dt>
                  <dd>{formatDateTime(film.deleted_at)}</dd>
                </div>
              )}
            </dl>
            <div className="inline-actions">
              <button
                type="button"
                className="secondary-button"
                aria-label={`Undo: put ${film.title} back`}
                disabled={working !== null}
                onClick={() => void putBack(film)}
              >
                Undo
              </button>
              <button
                type="button"
                className="secondary-button"
                aria-label={`Delete ${film.title} for good`}
                disabled={working !== null}
                onClick={() => void deleteForGood(film)}
              >
                Delete for good
              </button>
            </div>
          </li>
        ))}
      </ul>
      <MoreProductions
        shown={list.productions.length}
        total={list.total}
        busy={list.busy}
        onMore={() => void list.more()}
      />
    </>
  );
}
