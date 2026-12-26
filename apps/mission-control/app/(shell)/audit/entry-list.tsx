import Link from "next/link";

import { formatDateTime } from "../../lib/format";
import { plainName } from "../../lib/producer";
import type { AuditEntry } from "./entries";

const PAGE_SIZE = 30;

const SEVERITY: Record<AuditEntry["severity"], string> = { critical: "✕", warning: "!", info: "·" };

/** How far a list of this length goes, and what is on the page that is shown. */
export function pageOf(entries: AuditEntry[], page: number) {
  const pages = Math.max(1, Math.ceil(entries.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const start = current * PAGE_SIZE;
  return { pages, current, start, visible: entries.slice(start, start + PAGE_SIZE) };
}

export function LoadingEntries() {
  return (
    <ul aria-label="Loading audit entries" style={{ listStyle: "none", padding: 0, margin: 0 }}>
      {Array.from({ length: 5 }, (_, i) => (
        <li key={`skel-${i}`} className="audit-entry-skeleton">
          <span className="skeleton-line" style={{ width: "60%" }} />
          <span className="skeleton-line" style={{ width: "40%", marginTop: "6px" }} />
        </li>
      ))}
    </ul>
  );
}

export function EntryList({
  total,
  shown: { pages, current, start, visible },
  onPage,
}: {
  total: number;
  shown: ReturnType<typeof pageOf>;
  onPage: (page: number) => void;
}) {
  return (
    <>
      <p className="muted history-count">
        Showing {start + 1}–{start + visible.length} of {total} entries
      </p>
      <ol className="audit-log-list" aria-label="Audit entries">
        {visible.map((entry) => (
          <Entry key={entry.id} entry={entry} />
        ))}
      </ol>
      {pages > 1 && (
        <div className="pagination-bar">
          <button
            type="button"
            className="secondary-button"
            disabled={current === 0}
            onClick={() => onPage(current - 1)}
          >
            ← Prev
          </button>
          <span className="muted">
            Page {current + 1} of {pages}
          </span>
          <button
            type="button"
            className="secondary-button"
            disabled={current >= pages - 1}
            onClick={() => onPage(current + 1)}
          >
            Next →
          </button>
        </div>
      )}
    </>
  );
}

function Entry({ entry }: { entry: AuditEntry }) {
  return (
    <li className={`audit-entry audit-${entry.severity}`}>
      <div className="audit-entry-header">
        <span className={`audit-sev-marker sev-${entry.severity}`} role="img" aria-label={plainName(entry.severity)}>
          {SEVERITY[entry.severity]}
        </span>
        <span className="audit-entry-title">{entry.title}</span>
        <span className="audit-entry-category muted">{entry.category}</span>
        <time className="audit-entry-ts muted" dateTime={entry.ts}>
          {formatDateTime(entry.ts)}
        </time>
      </div>
      <p className="audit-entry-detail muted">
        {entry.detail}
        {entry.productionId ? (
          <>
            {" · "}
            <Link href={`/productions/detail?id=${encodeURIComponent(entry.productionId)}`}>Open production</Link>
          </>
        ) : null}
      </p>
    </li>
  );
}
