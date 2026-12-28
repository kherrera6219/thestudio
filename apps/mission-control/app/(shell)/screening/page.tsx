"use client";

import { useState } from "react";

import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { MoreProductions, ProductionFilterBar } from "../../components/production-list-tools";
import { EmptyState, StatusBadge, SystemMessage } from "../../components/status";
import type { StudioProductionEntry } from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import { productionStatusLabel, productionStatusTone } from "../../lib/studio";
import { useProductions } from "../../lib/use-productions";
import { ScreeningProduction } from "./screening-production";

const SCREENING_STATUSES = ["in_review", "in_production", "delivered"];
const ALL = SCREENING_STATUSES.join(",");

export default function ScreeningPage() {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState(ALL);
  const list = useProductions({ query, status });
  const { productions } = list;
  const [picked, setPicked] = useState<{ id: string; title: string } | null>(null);
  const filtered = Boolean(query.trim()) || status !== ALL;
  const waiting = productions.find((p) => p.status === "in_review");

  // The first one that waits opens by itself; after that a search must not change what plays.
  if (!picked && waiting && !filtered) {
    setPicked({ id: waiting.production_id, title: waiting.title });
  }
  const selectedId = picked?.id ?? null;

  return (
    <div className="page shell-page">
      <PageHeader
        title="Screening room"
        description="Watch each rendered cut, then approve it for delivery or send it back with notes."
      />

      <Panel title="Productions">
        <ProductionFilterBar
          query={query}
          onQuery={setQuery}
          status={status}
          onStatus={setStatus}
          statuses={SCREENING_STATUSES}
          allValue={ALL}
        />
        <ListState list={list} filtered={filtered} />
        <ul className="card-list" aria-label="Productions">
          {productions.map((production) => (
            <ProductionCard
              key={production.production_id}
              production={production}
              selected={production.production_id === selectedId}
              onPick={() => setPicked({ id: production.production_id, title: production.title })}
            />
          ))}
        </ul>
        <MoreProductions
          shown={productions.length}
          total={list.total}
          busy={list.busy}
          onMore={() => void list.more()}
        />
      </Panel>

      {selectedId && (
        <ScreeningProduction
          key={selectedId}
          productionId={selectedId}
          title={picked?.title ?? "Video"}
          onStatusChange={list.reload}
        />
      )}
    </div>
  );
}

function ListState({
  list: { productions, loading, error },
  filtered,
}: {
  list: ReturnType<typeof useProductions>;
  filtered: boolean;
}) {
  return (
    <>
      {loading && <p className="muted">Loading productions...</p>}
      {error && (
        <SystemMessage tone="critical" title="Productions are unavailable">
          {error}
          <OperatorAuthErrorAction error={error} />
        </SystemMessage>
      )}
      {!loading && !error && productions.length === 0 && (
        <EmptyState title={filtered ? "No production matches" : "Nothing to screen yet"} compact>
          {filtered
            ? "Try other words, or any status."
            : "Productions appear here once they are shooting, in review or delivered."}
        </EmptyState>
      )}
    </>
  );
}

function ProductionCard({
  production,
  selected,
  onPick,
}: {
  production: StudioProductionEntry;
  selected: boolean;
  onPick: () => void;
}) {
  return (
    <li
      className={`info-card${selected ? " selected" : ""}`}
    >
      <div className="panel-title-row">
        <h3>
          <button
            type="button"
            className="link-button"
            onClick={onPick}
            aria-pressed={selected}
          >
            {production.title}
          </button>
        </h3>
        <StatusBadge tone={productionStatusTone(production.status)}>
          {productionStatusLabel(production.status)}
        </StatusBadge>
      </div>
      <p className="muted">Updated {formatDateTime(production.updated_at)}</p>
    </li>
  );
}
