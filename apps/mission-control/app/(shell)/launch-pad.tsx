"use client";

import { useCallback, useState } from "react";
import Link from "next/link";

import { IdeaComposer } from "../components/idea-composer";
import { PageHeader } from "../components/page-header";
import { Panel } from "../components/panel";
import { EmptyState, MetricCard, StatusBadge, SystemMessage, type StatusTone } from "../components/status";
import { TechnicalName } from "../components/technical-name";
import {
  errorWords,
  getGatewayHealth,
  getGatewayReadyState,
  getStudioSpend,
  listStudioProductions,
  type StudioProductionEntry,
  type StudioSpend,
} from "../lib/api-client";
import { serviceName } from "../lib/names";
import { productionStatusLabel, productionStatusTone, usd } from "../lib/studio";
import { useLastRefreshed } from "../lib/use-last-refreshed";
import type { GatewayHealth } from "../lib/types";
import { useLoadData } from "../lib/use-load-data";

type ReadyState = { ready: boolean; detail?: string };

const POLL_INTERVAL_MS = 10_000;

/** How many of all productions are in these states. */
function countOf(counts: Record<string, number>, ...statuses: string[]): number {
  return statuses.reduce((sum, status) => sum + (counts[status] ?? 0), 0);
}

export default function LaunchPad() {
  const [toScreen, setToScreen] = useState<StudioProductionEntry[]>([]);
  const [byStatus, setByStatus] = useState<Record<string, number>>({});
  const [spend, setSpend] = useState<StudioSpend | null>(null);
  const [health, setHealth] = useState<GatewayHealth | null>(null);
  const [readyState, setReadyState] = useState<ReadyState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastFetchAt, setLastFetchAt] = useState<string | null>(null);
  const lastRefreshedLabel = useLastRefreshed(lastFetchAt);

  const loadData = useCallback(async () => {
    setError(null);
    try {
      const [list, month, healthData, ready] = await Promise.all([
        listStudioProductions({ status: "in_review" }),
        getStudioSpend().catch(() => null),
        getGatewayHealth().catch(() => null),
        getGatewayReadyState().catch(() => null),
      ]);
      setToScreen(list.productions);
      setByStatus(list.status_counts);
      setSpend(month);
      setHealth(healthData);
      setReadyState(ready);
      setLastFetchAt(new Date().toISOString());
    } catch (loadError) {
      setError(errorWords(loadError, "Unable to load the studio overview."));
    } finally {
      setLoading(false);
    }
  }, []);

  useLoadData(loadData, { intervalMs: POLL_INTERVAL_MS });

  return (
    <div className="page shell-page">
      <PageHeader title="Home" />

      <IdeaComposer />

      <WaitingForYou toScreen={toScreen} total={countOf(byStatus, "in_review")} />

      <Panel
        title="Productions"
        actions={lastRefreshedLabel ? <span className="last-refreshed">{lastRefreshedLabel}</span> : null}
      >
        {error && (
          <SystemMessage
            tone="critical"
            title="The studio is unavailable"
            action={
              <Link href="/health" className="secondary-button shell-link-button">
                Open Health
              </Link>
            }
          >
            The console runs, but the studio did not answer. Health says what stopped and what to do.
          </SystemMessage>
        )}
        <Counts byStatus={byStatus} loading={loading} failed={error !== null} />
        {spend && (
          <p className="muted">
            This month: {usd(spend.settled_usd)} spent
            {spend.monthly_cap_usd !== null ? ` of a ${usd(spend.monthly_cap_usd)} cap` : ""}.
          </p>
        )}
      </Panel>

      <Services health={health} readyState={readyState} />
    </div>
  );
}

function WaitingForYou({ toScreen, total }: { toScreen: StudioProductionEntry[]; total: number }) {
  return (
    <Panel title="Waiting for you">
      {toScreen.length === 0 ? (
        <EmptyState title="Nothing to screen" compact>
          Cuts that are ready for review show up here.
        </EmptyState>
      ) : (
        <ul className="attention-list">
          {toScreen.map((production) => (
            <li key={production.production_id}>
              <div className="attention-list-main">
                <Link href={`/productions/detail?id=${encodeURIComponent(production.production_id)}`}>
                  {production.title}
                </Link>
              </div>
              <p className="attention-list-reason">
                <StatusBadge tone={productionStatusTone(production.status)}>
                  {productionStatusLabel(production.status)}
                </StatusBadge>
                <Link href="/screening">Screen it</Link>
              </p>
            </li>
          ))}
        </ul>
      )}
      {total > toScreen.length && toScreen.length > 0 && (
        <p className="muted">
          The newest {toScreen.length} of {total}. <Link href="/screening">See them all</Link>
        </p>
      )}
    </Panel>
  );
}

function Counts({
  byStatus,
  loading,
  failed,
}: {
  byStatus: Record<string, number>;
  loading: boolean;
  failed: boolean;
}) {
  const toScreen = countOf(byStatus, "in_review");
  const cards: { label: string; count: number; tone?: StatusTone }[] = [
    { label: "Productions", count: countOf(byStatus, ...Object.keys(byStatus)) },
    { label: "Briefing", count: countOf(byStatus, "draft", "brief_locked") },
    { label: "In production", count: countOf(byStatus, "in_production"), tone: "info" },
    { label: "Ready to screen", count: toScreen, tone: toScreen > 0 ? "warning" : "neutral" },
    { label: "Delivered", count: countOf(byStatus, "delivered"), tone: "healthy" },
  ];
  return (
    <div className="kpi-grid" aria-label="Production counts">
      {cards.map(({ label, count, tone }) => (
        <MetricCard key={label} label={label} value={failed ? "-" : count} loading={loading} tone={tone} />
      ))}
    </div>
  );
}

function Services({ health, readyState }: { health: GatewayHealth | null; readyState: ReadyState | null }) {
  const services = [
    { code: "api-gateway", up: readyState?.ready, words: readyState?.ready ? "Ready" : readyState?.detail },
    { code: "redis", up: health?.redis_healthy },
    { code: "orchestrator", up: health?.orchestrator_healthy },
  ];
  return (
    <Panel title="Studio services">
      <ul className="summary-list">
        {services.map(({ code, up, words }) => (
          <li key={code}>
            <strong>
              {serviceName(code)} <TechnicalName code={code} />
            </strong>
            <StatusBadge tone={up ? "healthy" : "critical"}>{words ?? (up ? "Healthy" : "Unavailable")}</StatusBadge>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
