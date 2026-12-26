"use client";

import { useCallback, useState } from "react";
import Link from "next/link";

import { IdeaComposer } from "../components/idea-composer";
import { PageHeader } from "../components/page-header";
import { Panel } from "../components/panel";
import { EmptyState, MetricCard, StatusBadge, SystemMessage } from "../components/status";
import {
  getGatewayHealth,
  getGatewayReadyState,
  getStudioSpend,
  listStudioProductions,
  type StudioProductionEntry,
  type StudioSpend,
} from "../lib/api-client";
import { productionStatusLabel, productionStatusTone, usd } from "../lib/studio";
import { useLastRefreshed } from "../lib/use-last-refreshed";
import type { GatewayHealth } from "../lib/types";
import { useLoadData } from "../lib/use-load-data";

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
  const [readyState, setReadyState] = useState<{ ready: boolean; detail?: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastFetchAt, setLastFetchAt] = useState<string | null>(null);
  const lastRefreshedLabel = useLastRefreshed(lastFetchAt);

  const counts = {
    total: countOf(byStatus, ...Object.keys(byStatus)),
    briefing: countOf(byStatus, "draft", "brief_locked"),
    inProduction: countOf(byStatus, "in_production"),
    toScreen: countOf(byStatus, "in_review"),
    delivered: countOf(byStatus, "delivered"),
  };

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
      setError(loadError instanceof Error ? loadError.message : "Unable to load the studio overview.");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoadData(loadData, { intervalMs: POLL_INTERVAL_MS });

  return (
    <div className="page shell-page">
      <PageHeader title="Home" />

      <IdeaComposer />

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
        {counts.toScreen > toScreen.length && toScreen.length > 0 && (
          <p className="muted">
            The newest {toScreen.length} of {counts.toScreen}. <Link href="/screening">See them all</Link>
          </p>
        )}
      </Panel>

      <Panel
        title="Productions"
        actions={lastRefreshedLabel ? <span className="last-refreshed">{lastRefreshedLabel}</span> : null}
      >
        {error && (
          <SystemMessage
            tone="critical"
            title="The studio is unavailable"
            action={
              <Link href="/settings" className="secondary-button shell-link-button">
                Open Settings
              </Link>
            }
          >
            The console is running, but the gateway did not answer. Check the runtime in Settings, then refresh.
          </SystemMessage>
        )}
        <div className="kpi-grid" aria-label="Production counts">
          <MetricCard label="Productions" value={error ? "-" : counts.total} loading={loading} />
          <MetricCard label="Briefing" value={error ? "-" : counts.briefing} loading={loading} />
          <MetricCard label="In production" value={error ? "-" : counts.inProduction} loading={loading} tone="info" />
          <MetricCard
            label="Ready to screen"
            value={error ? "-" : counts.toScreen}
            loading={loading}
            tone={counts.toScreen > 0 ? "warning" : "neutral"}
          />
          <MetricCard label="Delivered" value={error ? "-" : counts.delivered} loading={loading} tone="healthy" />
        </div>
        {spend && (
          <p className="muted">
            This month: {usd(spend.settled_usd)} spent
            {spend.monthly_cap_usd !== null ? ` of a ${usd(spend.monthly_cap_usd)} cap` : ""}.
          </p>
        )}
      </Panel>

      <Panel title="Studio services">
        <ul className="summary-list">
          <li>
            <strong>Gateway</strong>
            <StatusBadge tone={readyState?.ready ? "healthy" : "critical"}>
              {readyState?.ready ? "Ready" : readyState?.detail ?? "Unavailable"}
            </StatusBadge>
          </li>
          <li>
            <strong>Messages (Redis)</strong>
            <StatusBadge tone={health?.redis_healthy ? "healthy" : "critical"}>
              {health?.redis_healthy ? "Healthy" : "Unavailable"}
            </StatusBadge>
          </li>
          <li>
            <strong>Orchestrator</strong>
            <StatusBadge tone={health?.orchestrator_healthy ? "healthy" : "critical"}>
              {health?.orchestrator_healthy ? "Healthy" : "Unavailable"}
            </StatusBadge>
          </li>
        </ul>
      </Panel>
    </div>
  );
}
