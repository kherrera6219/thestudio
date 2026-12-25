"use client";

import { useCallback, useState } from "react";

import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { EmptyState, StatusBadge, SystemMessage } from "../../components/status";
import { listStudioProductions, type StudioProduction } from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import { productionStatusLabel, productionStatusTone } from "../../lib/studio";
import { useLoadData } from "../../lib/use-load-data";
import { ScreeningProduction } from "./screening-production";

const SCREENING_STATUSES = ["in_review", "in_production", "delivered"] as const;

export default function ScreeningPage() {
  const [productions, setProductions] = useState<StudioProduction[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [planningIds, setPlanningIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadProductions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const lists = await Promise.all(SCREENING_STATUSES.map((status) => listStudioProductions(status)));
      const all = lists.flat().sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1));
      setProductions(all);
      setSelectedId((current) => current ?? all.find((p) => p.status === "in_review")?.production_id ?? null);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Unable to load productions.");
      setProductions([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useLoadData(loadProductions);

  function setPlanning(productionId: string, planning: boolean) {
    setPlanningIds((ids) => [...ids.filter((id) => id !== productionId), ...(planning ? [productionId] : [])]);
  }

  return (
    <div className="page shell-page">
      <PageHeader
        title="Screening room"
        description="Watch each rendered cut, then approve it for delivery or send it back with notes."
      />

      <Panel title="Productions">
        {loading && <p className="muted">Loading productions...</p>}
        {error && (
          <SystemMessage tone="critical" title="Productions are unavailable">
            {error}
            <OperatorAuthErrorAction error={error} />
          </SystemMessage>
        )}
        {!loading && !error && productions.length === 0 && (
          <EmptyState title="Nothing to screen yet" compact>
            Productions appear here once they are shooting, in review or delivered.
          </EmptyState>
        )}
        <ul className="card-list" aria-label="Productions">
          {productions.map((production) => (
            <li
              key={production.production_id}
              className={`info-card${production.production_id === selectedId ? " selected" : ""}`}
            >
              <div className="panel-title-row">
                <h3>
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => setSelectedId(production.production_id)}
                    aria-pressed={production.production_id === selectedId}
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
          ))}
        </ul>
      </Panel>

      {selectedId && (
        <ScreeningProduction
          key={selectedId}
          productionId={selectedId}
          title={productions.find((p) => p.production_id === selectedId)?.title ?? "Video"}
          planning={planningIds.includes(selectedId)}
          onPlanning={(planning) => setPlanning(selectedId, planning)}
          onStatusChange={loadProductions}
        />
      )}
    </div>
  );
}
