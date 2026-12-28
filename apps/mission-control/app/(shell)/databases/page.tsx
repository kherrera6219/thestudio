"use client";

import { useEffect, useState } from "react";

import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage } from "../../components/status";
import { errorWords, getGatewayHealth, getOperationsSummary } from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import type { GatewayHealth, OperationsSummary } from "../../lib/types";
import { useLastRefreshed } from "../../lib/use-last-refreshed";
import { SchemaPanel } from "./schema-panel";
import { buildCards } from "./stores";
import { StoresPanel } from "./stores-panel";

const REFRESH_MS = 10_000;

const isNetworkError = (reason: unknown): boolean =>
  reason instanceof Error && (reason.message === "Failed to fetch" || reason.message.includes("NetworkError"));

/** What the stores say of themselves, asked every ten seconds. */
function useStores() {
  const [summary, setSummary] = useState<OperationsSummary | null>(null);
  const [health, setHealth] = useState<GatewayHealth | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [checkedAt, setCheckedAt] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;

    const load = async () => {
      const answers = await Promise.allSettled([getOperationsSummary(), getGatewayHealth()]);
      if (cancelled) return;
      setLoading(false);
      const [failed] = answers.flatMap((answer) => (answer.status === "rejected" ? [answer.reason as unknown] : []));
      const away = answers.some((answer) => answer.status === "rejected" && isNetworkError(answer.reason));
      setOffline(away);
      setError(failed && !away ? errorWords(failed, "Unable to load database health.") : null);
      if (away) return;
      const [summaryAnswer, healthAnswer] = answers;
      if (summaryAnswer.status === "fulfilled") setSummary(summaryAnswer.value);
      if (healthAnswer.status === "fulfilled") setHealth(healthAnswer.value);
      setCheckedAt(new Date().toISOString());
    };

    void load();
    const intervalId = window.setInterval(() => void load(), REFRESH_MS);
    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [reloadKey]);

  const reload = () => setReloadKey((key) => key + 1);
  const retry = () => {
    setLoading(true);
    reload();
  };
  return { summary, health, loading, error, offline, checkedAt, reload, retry };
}

function Ready({ name, ready }: { name: string; ready: boolean | undefined }) {
  return (
    <li>
      <strong>{name}</strong>
      <StatusBadge tone={ready ? "healthy" : "critical"}>{ready ? "Ready" : "Unavailable"}</StatusBadge>
    </li>
  );
}

export default function DatabasesPage() {
  const { summary, health, loading, error, offline, checkedAt, reload, retry } = useStores();
  const lastRefreshed = useLastRefreshed(checkedAt);
  return (
    <div className="page shell-page">
      <PageHeader
        title="Databases"
        description="Where the studio keeps its productions, media and messages, and whether each store is up."
      />

      <Panel
        title="Overview"
        actions={lastRefreshed ? <span className="last-refreshed">Updated {lastRefreshed}</span> : undefined}
      >
        {loading && <p className="muted">Asking each store…</p>}
        {offline && (
          <SystemMessage tone="warning" title="The studio is not running">
            Start theStudio to see how its stores are. Health says what stopped.
          </SystemMessage>
        )}
        {error && (
          <SystemMessage tone="critical" title="Database health could not be loaded">
            {error}
          </SystemMessage>
        )}
        {!loading && !offline && !error && (
          <ul className="summary-list">
            <Ready name="The database" ready={summary?.runtime.db_ready} />
            <Ready name="The live-update store" ready={health?.redis_healthy} />
            <li>
              <strong>Checked at</strong>
              <span>{summary ? formatDateTime(summary.generated_at) : "n/a"}</span>
            </li>
          </ul>
        )}
      </Panel>

      <StoresPanel cards={buildCards(summary, health)} onRetry={retry} />
      <SchemaPanel diagnostics={summary?.database_diagnostics ?? null} onPruned={reload} />
    </div>
  );
}
