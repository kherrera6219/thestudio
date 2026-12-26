"use client";

import { useState } from "react";

import { useConfirm } from "../../components/dialog-provider";
import { Panel } from "../../components/panel";
import { StatusBadge } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import { errorWords, pruneAuditTables } from "../../lib/api-client";
import { tableName } from "../../lib/names";
import type { OperationsSummary } from "../../lib/types";

type Diagnostics = NonNullable<OperationsSummary["database_diagnostics"]>;

/** What the database holds, and the one thing here that a person can clear out. */
export function SchemaPanel({ diagnostics, onPruned }: { diagnostics: Diagnostics | null; onPruned: () => void }) {
  return (
    <Panel title="What the database holds">
      {diagnostics ? (
        <>
          <Facts diagnostics={diagnostics} />
          <table className="data-table" aria-label="Records in each table, about">
            <thead>
              <tr>
                <th scope="col">What</th>
                <th scope="col">Records</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(diagnostics.table_counts).map(([table, count]) => (
                <tr key={table}>
                  <td>
                    {tableName(table)} <TechnicalName code={table} />
                  </td>
                  <td>{count.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <OldRecords onPruned={onPruned} />
        </>
      ) : (
        <p className="muted">This shows once the database answers.</p>
      )}
    </Panel>
  );
}

function Facts({ diagnostics }: { diagnostics: Diagnostics }) {
  const { pool } = diagnostics;
  return (
    <ul className="summary-list">
      <li>
        <strong>Version of its layout</strong>
        <span>
          V{diagnostics.latest_migration_version} ({diagnostics.migration_count} applied)
        </span>
      </li>
      <li>
        <strong>Connections</strong>
        <StatusBadge tone={pool.initialized ? "healthy" : "warning"}>
          {pool.initialized ? "Ready" : "Not ready"}
        </StatusBadge>
      </li>
      <li>
        <strong>Connections open</strong>
        <span>
          {pool.pool_size ?? "n/a"} open / {pool.pool_available ?? "n/a"} idle (min {pool.min_size}, max{" "}
          {pool.max_size})
        </span>
      </li>
      <li>
        <strong>Requests waiting</strong>
        <span>{pool.requests_waiting ?? 0}</span>
      </li>
      <li>
        <strong>Event records are kept for</strong>
        <span>{diagnostics.retention_days_default} days</span>
      </li>
    </ul>
  );
}

function OldRecords({ onPruned }: { onPruned: () => void }) {
  const confirm = useConfirm();
  const [pruning, setPruning] = useState(false);
  const [result, setResult] = useState<string | null>(null);

  async function prune() {
    const confirmed = await confirm({
      title: "Delete old event records?",
      message:
        "What the crew and the services reported is deleted when it is older than the days shown here. " +
        "Who approved what, your productions and what they cost are kept. This can't be undone.",
      confirmText: "Delete old records",
      dangerous: true,
    });
    if (!confirmed) return;
    setPruning(true);
    setResult(null);
    try {
      const { total_rows_deleted: deleted, retention_days: days } = await pruneAuditTables();
      setResult(
        deleted === 0
          ? `Nothing is older than ${days} days.`
          : `${deleted.toLocaleString()} event records older than ${days} days deleted.`,
      );
      onPruned();
    } catch (reason) {
      setResult(`The old records were not deleted: ${errorWords(reason, "unexpected error")}`);
    } finally {
      setPruning(false);
    }
  }

  return (
    <>
      <p className="muted" style={{ marginTop: "1rem" }}>
        The crew&apos;s signs of life fill the event tables over time. The log of approvals is never shortened.
      </p>
      <div style={{ display: "flex", alignItems: "center", gap: "1rem" }}>
        <button type="button" className="secondary-button" disabled={pruning} onClick={() => void prune()}>
          {pruning ? "Deleting old records…" : "Delete old event records"}
        </button>
        {result && (
          <span role="status" className="muted">
            {result}
          </span>
        )}
      </div>
    </>
  );
}
