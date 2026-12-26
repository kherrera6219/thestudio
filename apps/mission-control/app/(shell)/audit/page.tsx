"use client";

import { useMemo, useState } from "react";
import Link from "next/link";

import { DecisionsPanel } from "../../components/decisions-panel";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { EmptyState, SystemMessage } from "../../components/status";
import { useLastRefreshed } from "../../lib/use-last-refreshed";
import {
  listOperationsAlerts,
  listOperationsEvents,
  listStudioProductions,
  type StudioProductionEntry,
} from "../../lib/api-client";
import { downloadCsv, downloadJson } from "../../lib/export";
import { formatDateTime, humanizeState } from "../../lib/format";
import { productionStatusLabel } from "../../lib/studio";
import type { OperationsAlertRecord, ProductionActivityEvent } from "../../lib/types";
import { useLoadData } from "../../lib/use-load-data";

type AuditEntry = {
  id: string;
  ts: string;
  category: "production" | "alert" | "event";
  severity: "info" | "warning" | "critical";
  title: string;
  detail: string;
  source: string;
  productionId?: string;
};

function productionToEntry(p: StudioProductionEntry): AuditEntry {
  return {
    id: `production-${p.production_id}`,
    ts: p.updated_at,
    category: "production",
    severity: p.status === "cancelled" ? "critical" : p.status === "in_review" ? "warning" : "info",
    title: `Production: ${p.title}`,
    detail: `Now ${productionStatusLabel(p.status)}`,
    source: "studio",
    productionId: p.production_id,
  };
}

function alertToEntry(a: OperationsAlertRecord): AuditEntry {
  const sev: AuditEntry["severity"] =
    a.severity === "critical" || a.severity === "high" ? "critical"
    : a.severity === "medium" ? "warning"
    : "info";
  return {
    id: `alert-${a.alert_id}`,
    ts: a.created_at,
    category: "alert",
    severity: sev,
    title: a.title,
    detail: `${a.state} · ${a.source}`,
    source: a.source,
  };
}

function eventToEntry(
  ev: ProductionActivityEvent,
  titles: Map<string, string>,
): AuditEntry {
  const sev: AuditEntry["severity"] =
    ev.new_state.toUpperCase() === "CANCELLED" ? "warning"
    : ev.run_status?.startsWith("shoot_") ? "warning"
    : "info";
  const transition =
    ev.previous_state && ev.previous_state !== ev.new_state
      ? `${humanizeState(ev.previous_state)} → ${humanizeState(ev.new_state)}`
      : humanizeState(ev.new_state);
  const name = ev.title || titles.get(ev.production_id) || ev.production_id.slice(0, 12);
  const run = ev.run_status ? ` · run: ${humanizeState(ev.run_status)}` : "";
  return {
    id: `event-${ev.production_id}-${ev.ts}`,
    ts: ev.ts,
    category: "event",
    severity: sev,
    title: name,
    detail: `${transition}${run}`,
    source: ev.production_id,
    productionId: ev.production_id,
  };
}

const CATEGORY_LABELS = [
  { value: "ALL", label: "All" },
  { value: "production", label: "Productions" },
  { value: "alert", label: "Alerts" },
  { value: "event", label: "Events" },
] as const;

type CategoryFilter = (typeof CATEGORY_LABELS)[number]["value"];

const PAGE_SIZE = 30;
const CHANGES = 100;

export default function AuditPage() {
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  // Where the productions and changes that are not loaded yet start.
  const [older, setOlder] = useState<{ films: string | null; events: string | null }>({ films: null, events: null });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState<string[]>([]);
  const [lastFetchAt, setLastFetchAt] = useState<string | null>(null);
  const [category, setCategory] = useState<CategoryFilter>("ALL");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);

  const lastRefreshedLabel = useLastRefreshed(lastFetchAt);

  /** The first page of everything, or what comes after `from`. */
  async function load(from?: typeof older) {
    setLoading(true);
    setError(null);
    try {
      const [films, alerts, events] = await Promise.allSettled([
        from && !from.films ? null : listStudioProductions({ limit: CHANGES, cursor: from?.films }),
        from ? [] : listOperationsAlerts(50),
        from && !from.events ? [] : listOperationsEvents(CHANGES, from?.events ?? undefined),
      ]);

      const failed = [
        films.status === "rejected" ? "productions" : "",
        alerts.status === "rejected" ? "alerts" : "",
        events.status === "rejected" ? "production changes" : "",
      ].filter(Boolean);
      setMissing(failed);

      const productionList = (films.status === "fulfilled" && films.value?.productions) || [];
      const titles = new Map(productionList.map((p) => [p.production_id, p.title] as const));
      const productionEntries = productionList.map(productionToEntry);
      const alertEntries =
        alerts.status === "fulfilled" ? alerts.value.map(alertToEntry) : [];
      const eventEntries =
        events.status === "fulfilled"
          ? events.value.map((ev) => eventToEntry(ev, titles))
          : [];

      const last = events.status === "fulfilled" && events.value.length === CHANGES ? events.value.at(-1) : undefined;
      setOlder({
        films: (films.status === "fulfilled" && films.value?.next_cursor) || null,
        events: last?.cursor ?? null,
      });

      const found = [...productionEntries, ...alertEntries, ...eventEntries];
      const inOrder = (list: AuditEntry[]) =>
        [...new Map(list.map((entry) => [entry.id, entry])).values()].sort(
          (a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime(),
        );

      if (failed.length === 3) {
        setError("All audit data sources are unavailable. Start the local runtime to populate this log.");
      }

      setEntries((shown) => inOrder(from ? [...shown, ...found] : found));
      if (!from) {
        setLastFetchAt(new Date().toISOString());
        setPage(0);
      }
    } catch (loadError) {
      setError(
        loadError instanceof Error
          ? loadError.message
          : "Unable to load audit log.",
      );
    } finally {
      setLoading(false);
    }
  }

  useLoadData(() => load());

  const filtered = useMemo(() => {
    const q = search.toLowerCase().trim();
    return entries.filter((e) => {
      if (category !== "ALL" && e.category !== category) return false;
      if (!q) return true;
      return (
        e.title.toLowerCase().includes(q) ||
        e.detail.toLowerCase().includes(q) ||
        e.source.toLowerCase().includes(q)
      );
    });
  }, [entries, category, search]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages - 1);
  const visible = filtered.slice(safePage * PAGE_SIZE, safePage * PAGE_SIZE + PAGE_SIZE);

  function handleCategory(cat: CategoryFilter) {
    setCategory(cat);
    setPage(0);
  }

  function handleSearch(q: string) {
    setSearch(q);
    setPage(0);
  }

  function exportAsCsv() {
    downloadCsv(
      filtered.map((e) => ({
        timestamp: e.ts,
        category: e.category,
        severity: e.severity,
        title: e.title,
        detail: e.detail,
        source: e.source,
      })),
      `audit-log-${new Date().toISOString().slice(0, 10)}`,
    );
  }

  function exportAsJson() {
    downloadJson(filtered, `audit-log-${new Date().toISOString().slice(0, 10)}`);
  }

  const severityIcon: Record<AuditEntry["severity"], string> = {
    critical: "✕",
    warning: "!",
    info: "·",
  };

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
            {lastRefreshedLabel && (
              <span className="last-refreshed">{lastRefreshedLabel}</span>
            )}
            <button
              type="button"
              className="secondary-button"
              onClick={() => void load()}
              disabled={loading}
            >
              {loading ? "Loading…" : "Refresh"}
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={filtered.length === 0}
              onClick={exportAsCsv}
            >
              CSV
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={filtered.length === 0}
              onClick={exportAsJson}
            >
              JSON
            </button>
          </>
        }
      >
        {/* Filters */}
        <div className="history-filters">
          <div className="inline-actions">
            {CATEGORY_LABELS.map((cat) => (
              <button
                key={cat.value}
                type="button"
                className={`secondary-button${category === cat.value ? " active-tab" : ""}`}
                onClick={() => handleCategory(cat.value)}
              >
                {cat.label}
              </button>
            ))}
          </div>
          <input
            type="search"
            className="table-search"
            placeholder="Search by title, detail, or source…"
            value={search}
            aria-label="Search audit log"
            onChange={(e) => handleSearch(e.target.value)}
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

        {/* Loading skeletons */}
        {loading && (
          <ul aria-label="Loading audit entries" style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {Array.from({ length: 5 }, (_, i) => (
              <li key={`skel-${i}`} className="audit-entry-skeleton">
                <span className="skeleton-line" style={{ width: "60%" }} />
                <span className="skeleton-line" style={{ width: "40%", marginTop: "6px" }} />
              </li>
            ))}
          </ul>
        )}

        {!loading && filtered.length === 0 && (
          <EmptyState
            title={entries.length === 0 ? "No audit entries yet" : "No entries match these filters"}
            compact
          >
            {entries.length === 0
              ? "Start the local runtime to begin collecting production events, alerts, and system activity."
              : "Adjust the category filter or clear the search field."}
          </EmptyState>
        )}

        {visible.length > 0 && (!loading || page > 0) && (
          <>
            <p className="muted history-count">
              Showing {safePage * PAGE_SIZE + 1}–
              {Math.min(safePage * PAGE_SIZE + PAGE_SIZE, filtered.length)} of {filtered.length} entries
            </p>
            <ol className="audit-log-list" aria-label="Audit entries">
              {visible.map((entry) => (
                <li key={entry.id} className={`audit-entry audit-${entry.severity}`}>
                  <div className="audit-entry-header">
                    <span
                      className={`audit-sev-marker sev-${entry.severity}`}
                      aria-label={entry.severity}
                    >
                      {severityIcon[entry.severity]}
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
                        <Link href={`/productions/detail?id=${encodeURIComponent(entry.productionId)}`}>
                          Open production
                        </Link>
                      </>
                    ) : null}
                  </p>
                </li>
              ))}
            </ol>

            {totalPages > 1 && (
              <div className="pagination-bar">
                <button
                  type="button"
                  className="secondary-button"
                  disabled={safePage === 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                >
                  ← Prev
                </button>
                <span className="muted">
                  Page {safePage + 1} of {totalPages}
                </span>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={safePage >= totalPages - 1}
                  onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                >
                  Next →
                </button>
              </div>
            )}
          </>
        )}
        {(older.films || older.events) && safePage >= totalPages - 1 && (
          <div className="pagination-bar">
            <button type="button" className="secondary-button" disabled={loading} onClick={() => void load(older)}>
              Load older entries
            </button>
          </div>
        )}
      </Panel>
    </div>
  );
}
