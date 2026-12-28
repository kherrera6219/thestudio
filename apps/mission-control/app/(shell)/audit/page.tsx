"use client";

import { useMemo, useState } from "react";

import { DecisionsPanel } from "../../components/decisions-panel";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { EmptyState, SystemMessage } from "../../components/status";
import { downloadCsv, downloadJson } from "../../lib/export";
import { useLastRefreshed } from "../../lib/use-last-refreshed";
import { matching, type AuditEntry } from "./entries";
import { EntryList, LoadingEntries, pageOf } from "./entry-list";
import { useActivity } from "./use-activity";

const CATEGORIES = [
  { value: "ALL", label: "All" },
  { value: "production", label: "Productions" },
  { value: "alert", label: "Alerts" },
  { value: "event", label: "Events" },
] as const;

const fileName = () => `audit-log-${new Date().toISOString().slice(0, 10)}`;

function exportAsCsv(entries: AuditEntry[]) {
  downloadCsv(
    entries.map(({ ts, category, severity, title, detail, source }) => ({
      timestamp: ts,
      category,
      severity,
      title,
      detail,
      source,
    })),
    fileName(),
  );
}

export default function AuditPage() {
  const [category, setCategory] = useState<(typeof CATEGORIES)[number]["value"]>("ALL");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const { entries, loading, error, missing, loadedAt, hasOlder, refresh, loadOlder } = useActivity(() => setPage(0));
  const lastRefreshedLabel = useLastRefreshed(loadedAt);

  const filtered = useMemo(() => matching(entries, category, search), [entries, category, search]);
  const shown = pageOf(filtered, page);

  return (
    <div className="page shell-page">
      <PageHeader
        title="Activity log"
        description="Who approved what, and every production change and alert, newest first."
      />

      <DecisionsPanel />

      <Panel
        title="Everything that happened"
        actions={
          <>
            {lastRefreshedLabel && <span className="last-refreshed">{lastRefreshedLabel}</span>}
            <button type="button" className="secondary-button" onClick={refresh} disabled={loading}>
              {loading ? "Loading…" : "Refresh"}
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={filtered.length === 0}
              onClick={() => exportAsCsv(filtered)}
            >
              CSV
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={filtered.length === 0}
              onClick={() => downloadJson(filtered, fileName())}
            >
              JSON
            </button>
          </>
        }
      >
        <div className="history-filters">
          <div className="inline-actions">
            {CATEGORIES.map(({ value, label }) => (
              <button
                key={value}
                type="button"
                className={`secondary-button${category === value ? " active-tab" : ""}`}
                aria-pressed={category === value}
                onClick={() => {
                  setCategory(value);
                  setPage(0);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <input
            type="search"
            className="table-search"
            placeholder="Search by title, detail, or source…"
            value={search}
            aria-label="Search audit log"
            onChange={(event) => {
              setSearch(event.target.value);
              setPage(0);
            }}
          />
        </div>

        {!error && missing.length > 0 && (
          <SystemMessage tone="warning" title="This log is incomplete">
            These could not be loaded: {missing.join(", ")}. Refresh to try again.
          </SystemMessage>
        )}
        {error && (
          <SystemMessage tone="critical" title="Audit data unavailable">
            {error}
          </SystemMessage>
        )}
        {loading && <LoadingEntries />}
        {!loading && filtered.length === 0 && <NothingHere empty={entries.length === 0} />}
        {filtered.length > 0 && (!loading || page > 0) && (
          <EntryList total={filtered.length} shown={shown} onPage={setPage} />
        )}
        {hasOlder && shown.current >= shown.pages - 1 && (
          <div className="pagination-bar">
            <button type="button" className="secondary-button" disabled={loading} onClick={loadOlder}>
              Load older entries
            </button>
          </div>
        )}
      </Panel>
    </div>
  );
}

function NothingHere({ empty }: { empty: boolean }) {
  return (
    <EmptyState title={empty ? "No audit entries yet" : "No entries match these filters"} compact>
      {empty
        ? "Production changes and alerts show here once the studio runs."
        : "Choose another kind or clear the search field."}
    </EmptyState>
  );
}
