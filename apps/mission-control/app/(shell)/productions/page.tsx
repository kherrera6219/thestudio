"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { EmptyState, MetricCard, StatusBadge, SystemMessage } from "../../components/status";
import {
  createStudioProduction,
  getStudioSpend,
  listStudioProductions,
  type StudioProduction,
  type StudioSpend,
} from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import { productionStatusLabel, productionStatusTone, usd } from "../../lib/studio";

export default function ProductionsPage() {
  const router = useRouter();
  const [productions, setProductions] = useState<StudioProduction[]>([]);
  const [spend, setSpend] = useState<StudioSpend | null>(null);
  const [title, setTitle] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listStudioProductions(), getStudioSpend().catch(() => null)])
      .then(([list, month]) => {
        if (!cancelled) {
          setProductions(list);
          setSpend(month);
        }
      })
      .catch((loadError: unknown) => {
        if (!cancelled) {
          setError(loadError instanceof Error ? loadError.message : "Unable to load productions.");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function create() {
    const name = title.trim();
    if (!name) {
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const created = await createStudioProduction(name);
      router.push(`/productions/detail?id=${encodeURIComponent(created.production_id)}`);
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : "Unable to create the production.");
      setCreating(false);
    }
  }

  return (
    <div className="page shell-page">
      <PageHeader
        compact
        eyebrow="Studio"
        title="Productions"
        description="Bring an idea to the Producer, lock the brief and budget, then let the studio make it."
      />

      <Panel title="New production">
        <form
          className="inline-actions"
          onSubmit={(event) => {
            event.preventDefault();
            void create();
          }}
        >
          <label htmlFor="new-production-title" className="sr-only">
            Working title
          </label>
          <input
            id="new-production-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="Working title, for example: Paper Boat"
            maxLength={300}
          />
          <button type="submit" className="primary-button" disabled={creating || !title.trim()}>
            {creating ? "Creating..." : "Start with the Producer"}
          </button>
        </form>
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

      <Panel title="All productions">
        {loading && <p className="muted">Loading productions...</p>}
        {error && (
          <SystemMessage tone="critical" title="Productions are unavailable">
            {error}
            <OperatorAuthErrorAction error={error} />
          </SystemMessage>
        )}
        {!loading && !error && productions.length === 0 && (
          <EmptyState title="No productions yet" compact>
            Start one above. The Producer will ask what it needs to write the brief.
          </EmptyState>
        )}
        <ul className="card-list" aria-label="Productions">
          {productions.map((production) => (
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
                    {usd(production.cost_actual_usd)} of {usd(production.cost_cap_usd)}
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
      </Panel>
    </div>
  );
}
