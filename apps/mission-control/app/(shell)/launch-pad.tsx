"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";

import { PageHeader } from "../components/page-header";
import { Panel } from "../components/panel";
import { EmptyState, MetricCard, StatusBadge, SystemMessage } from "../components/status";
import {
  getGatewayHealth,
  getGatewayReadyState,
  getStudioSpend,
  listStudioProductions,
  type StudioProduction,
  type StudioSpend,
} from "../lib/api-client";
import { productionStatusLabel, productionStatusTone, usd } from "../lib/studio";
import { useLastRefreshed } from "../lib/use-last-refreshed";
import type { GatewayHealth } from "../lib/types";

const POLL_INTERVAL_MS = 10_000;

export type ProductionCounts = {
  total: number;
  briefing: number;
  inProduction: number;
  toScreen: number;
  delivered: number;
};

export function countProductions(productions: StudioProduction[]): ProductionCounts {
  const by = (status: string) => productions.filter((p) => p.status === status).length;
  return {
    total: productions.length,
    briefing: by("draft") + by("brief_locked"),
    inProduction: by("in_production"),
    toScreen: by("in_review"),
    delivered: by("delivered"),
  };
}

export default function LaunchPad() {
  const [productions, setProductions] = useState<StudioProduction[]>([]);
  const [spend, setSpend] = useState<StudioSpend | null>(null);
  const [health, setHealth] = useState<GatewayHealth | null>(null);
  const [readyState, setReadyState] = useState<{ ready: boolean; detail?: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastFetchAt, setLastFetchAt] = useState<string | null>(null);
  const lastRefreshedLabel = useLastRefreshed(lastFetchAt);

  const counts = useMemo(() => countProductions(productions), [productions]);
  const toScreen = useMemo(() => productions.filter((p) => p.status === "in_review"), [productions]);

  const loadData = useCallback(async () => {
    setError(null);
    try {
      const [list, month, healthData, ready] = await Promise.all([
        listStudioProductions(),
        getStudioSpend().catch(() => null),
        getGatewayHealth().catch(() => null),
        getGatewayReadyState().catch(() => null),
      ]);
      setProductions(list);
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

  useEffect(() => {
    void loadData();
    const interval = window.setInterval(() => void loadData(), POLL_INTERVAL_MS);
    return () => window.clearInterval(interval);
  }, [loadData]);

  return (
    <div className="page shell-page">
      <PageHeader
        compact
        eyebrow="Home"
        title="Studio"
        description="Bring an idea to the Producer, watch the studio make it, then screen and approve the cut."
        actions={
          <div className="inline-actions">
            <Link href="/productions" className="primary-button shell-link-button">
              New production
            </Link>
            <Link href="/screening" className="secondary-button shell-link-button">
              Screening room
            </Link>
          </div>
        }
      />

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
          <MetricCard label="Productions" value={error ? "-" : counts.total} loading={loading} tone="info" />
          <MetricCard label="Briefing" value={error ? "-" : counts.briefing} loading={loading} />
          <MetricCard label="In production" value={error ? "-" : counts.inProduction} loading={loading} tone="warning" />
          <MetricCard
            label="Ready to screen"
            value={error ? "-" : counts.toScreen}
            loading={loading}
            tone={counts.toScreen > 0 ? "critical" : "neutral"}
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
      </Panel>

      <Panel title="Runtime Health">
        <ul className="summary-list">
          <li>
            <strong>Gateway readiness</strong>
            <StatusBadge tone={readyState?.ready ? "healthy" : "critical"}>
              {readyState?.ready ? "Ready" : readyState?.detail ?? "Unavailable"}
            </StatusBadge>
          </li>
          <li>
            <strong>Redis</strong>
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

      <Panel title="Shortcuts">
        <div className="shortcut-grid">
          <Link href="/productions" className="shortcut-card">
            <h3>Productions</h3>
            <p>Talk to the Producer, lock the brief and budget, and follow the shoot.</p>
          </Link>
          <Link href="/screening" className="shortcut-card">
            <h3>Screening</h3>
            <p>Watch each cut, approve it for delivery or send notes.</p>
          </Link>
          <Link href="/agents" className="shortcut-card">
            <h3>Crew</h3>
            <p>See the studio roster and what each role is doing.</p>
          </Link>
          <Link href="/settings" className="shortcut-card">
            <h3>Settings</h3>
            <p>Provider keys, media models and spend caps.</p>
          </Link>
        </div>
      </Panel>
    </div>
  );
}
