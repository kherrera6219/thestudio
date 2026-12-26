"use client";

import { useState } from "react";
import Link from "next/link";

import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import { plainName } from "../../lib/producer";
import type { OperationsAgentRecord } from "../../lib/types";
import { CrewTable } from "./crew-table";
import { RoleDetails } from "./role-details";
import { ServicesPanel } from "./services-panel";
import { useCrew } from "./use-crew";

export default function AgentsPage() {
  const { snapshot, log, loading, error, loadedAt, stream } = useCrew();
  const [selectedAgent, setSelectedAgent] = useState<OperationsAgentRecord | null>(null);

  return (
    <div className="page shell-page">
      <PageHeader
        title="Crew"
        description="The studio's roles, how each one does its job, and who is working on a production now."
      />

      {/* Suppress snapshot + distribution panels entirely when telemetry is unavailable */}
      {error && (
        <SystemMessage
          tone="critical"
          title="Agent telemetry is unavailable"
          action={
            <Link href="/settings" className="secondary-button shell-link-button">
              Configure in Settings →
            </Link>
          }
        >
          {error} Ensure the backend gateway is running and API keys are configured.
        </SystemMessage>
      )}

      {!error && <Panel title="At a glance">
        {loading && <p className="muted">Loading studio workload summary...</p>}
        {!loading && snapshot && (
          <ul className="summary-list">
            <li>
              <strong>Roles on the crew</strong>
              <span>{snapshot.total_agents}</span>
            </li>
            <li>
              <strong>Productions in progress</strong>
              <span>{snapshot.production_backlog.active}</span>
            </li>
            <li>
              <strong>Waiting on you</strong>
              <span>{snapshot.production_backlog.waiting_on_you.length}</span>
            </li>
            <li>
              <strong>Delivered</strong>
              <span>{snapshot.production_backlog.status_counts.delivered ?? 0}</span>
            </li>
          </ul>
        )}
      </Panel>}

      <CrewTable snapshot={snapshot} loading={loading} loadedAt={loadedAt} onSelect={setSelectedAgent} />

      <Panel title="Departments">
        {!loading && snapshot && (
          <ul className="summary-list">
            {Object.entries(snapshot.pod_counts).map(([pod, count]) => (
              <li key={pod}>
                <strong>{plainName(pod)}</strong>
                <span>{count === 1 ? "1 role" : `${count} roles`}</span>
              </li>
            ))}
            {Object.keys(snapshot.pod_counts).length === 0 && (
              <li>
                <strong>No departments</strong>
                <span>The roster is currently unavailable.</span>
              </li>
            )}
          </ul>
        )}
      </Panel>

      {!error && <ServicesPanel snapshot={snapshot} stream={stream} />}

      {selectedAgent && <RoleDetails agent={selectedAgent} log={log} onClose={() => setSelectedAgent(null)} />}
    </div>
  );
}
