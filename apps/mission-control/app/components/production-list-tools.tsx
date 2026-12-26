"use client";

import { productionStatusLabel } from "../lib/studio";

const STATUSES = ["draft", "brief_locked", "in_production", "in_review", "delivered", "cancelled"];

/** Search and status above a list of productions. */
export function ProductionFilterBar({
  query,
  onQuery,
  status,
  onStatus,
  statuses = STATUSES,
  allValue = "",
}: {
  query: string;
  onQuery: (query: string) => void;
  status?: string;
  onStatus?: (status: string) => void;
  statuses?: readonly string[];
  /** The status filter that stands for "any". */
  allValue?: string;
}) {
  return (
    <div className="history-filters production-filters" role="search" aria-label="Find a production">
      <input
        type="search"
        className="table-search"
        placeholder="Search by title or idea"
        aria-label="Search productions"
        value={query}
        maxLength={200}
        onChange={(event) => onQuery(event.target.value)}
      />
      {onStatus && (
        <select aria-label="Status" value={status} onChange={(event) => onStatus(event.target.value)}>
          <option value={allValue}>Any status</option>
          {statuses.map((name) => (
            <option key={name} value={name}>
              {productionStatusLabel(name)}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}

/** How much of the list is shown, and a button for the rest. */
export function MoreProductions({
  shown,
  total,
  busy,
  onMore,
}: {
  shown: number;
  total: number;
  busy: boolean;
  onMore: () => void;
}) {
  if (shown === 0) return null;
  return (
    <div className="pagination-bar">
      <span className="muted" role="status">
        {shown < total ? `Showing ${shown} of ${total}` : total === 1 ? "1 production" : `All ${total} productions`}
      </span>
      {shown < total && (
        <button type="button" className="secondary-button" onClick={onMore} disabled={busy}>
          {busy ? "Loading…" : "Show more"}
        </button>
      )}
    </div>
  );
}
