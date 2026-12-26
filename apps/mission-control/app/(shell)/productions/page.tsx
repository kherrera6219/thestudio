"use client";

import { useState } from "react";
import Link from "next/link";

import { IdeaComposer } from "../../components/idea-composer";
import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { MoreProductions, ProductionFilterBar } from "../../components/production-list-tools";
import { EmptyState, MetricCard, StatusBadge, SystemMessage } from "../../components/status";
import { getStudioSpend, type StudioSpend } from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import { productionStatusLabel, productionStatusTone, usd } from "../../lib/studio";
import { useLoadData } from "../../lib/use-load-data";
import { useProductions } from "../../lib/use-productions";
import { TrashList } from "./trash-list";

function ProductionList() {
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const list = useProductions({ query, status });
  const filtered = Boolean(query.trim() || status);

  return (
    <>
      <ProductionFilterBar query={query} onQuery={setQuery} status={status} onStatus={setStatus} />
      {list.loading && <p className="muted">Loading productions...</p>}
      {list.error && (
        <SystemMessage tone="critical" title="Productions are unavailable">
          {list.error}
          <OperatorAuthErrorAction error={list.error} />
        </SystemMessage>
      )}
      {!list.loading && !list.error && list.productions.length === 0 && (
        <EmptyState title={filtered ? "No production matches" : "No productions yet"} compact>
          {filtered
            ? "Try other words, or any status."
            : "Say what you want to make above, and the Producer takes it from there."}
        </EmptyState>
      )}
      <ul className="card-list" aria-label="Productions" aria-busy={list.busy}>
        {list.productions.map((production) => (
          <li key={production.production_id} className="info-card">
            <div className="panel-title-row">
              <h3>
                <Link href={`/productions/detail?id=${encodeURIComponent(production.production_id)}`}>
                  {production.title}
                </Link>
              </h3>
              <StatusBadge tone={productionStatusTone(production.status)}>
                {productionStatusLabel(production.status)}
              </StatusBadge>
            </div>
            <dl className="card-meta">
              <div>
                <dt>Spent</dt>
                <dd>
                  {usd(production.cost_actual_usd ?? 0)}
                  {production.cost_cap_usd ? ` of ${usd(production.cost_cap_usd)}` : ", no cap yet"}
                </dd>
              </div>
              <div>
                <dt>Updated</dt>
                <dd>{formatDateTime(production.updated_at)}</dd>
              </div>
            </dl>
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

export default function ProductionsPage() {
  const [showTrash, setShowTrash] = useState(false);
  const [spend, setSpend] = useState<StudioSpend | null>(null);
  useLoadData(async () => setSpend(await getStudioSpend().catch(() => null)));

  const tab = (trash: boolean, label: string) => (
    <button
      type="button"
      className={`secondary-button${showTrash === trash ? " active-tab" : ""}`}
      aria-pressed={showTrash === trash}
      onClick={() => setShowTrash(trash)}
    >
      {label}
    </button>
  );

  return (
    <div className="page shell-page">
      <PageHeader title="Productions" />

      <IdeaComposer />

      <Panel
        title={showTrash ? "Trash" : "All productions"}
        actions={
          <div className="inline-actions" role="group" aria-label="Show">
            {tab(false, "Productions")}
            {tab(true, "Trash")}
          </div>
        }
      >
        {showTrash ? <TrashList /> : <ProductionList />}
      </Panel>

      {spend && (
        <Panel title={`Spend this month (${spend.period})`}>
          <div className="kpi-grid" aria-label="Monthly spend">
            <MetricCard label="Spent" value={usd(spend.settled_usd)} />
            <MetricCard label="Held for running jobs" value={usd(spend.reserved_usd)} />
            <MetricCard
              label="Monthly cap"
              value={spend.monthly_cap_usd === null ? "None set" : usd(spend.monthly_cap_usd)}
              tone={spend.remaining_usd !== null && spend.remaining_usd <= 0 ? "critical" : "neutral"}
              detail={spend.remaining_usd === null ? undefined : `${usd(spend.remaining_usd)} left`}
            />
          </div>
        </Panel>
      )}
    </div>
  );
}
