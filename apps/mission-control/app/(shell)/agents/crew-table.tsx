"use client";

import { useMemo, useState } from "react";
import Link from "next/link";

import { Panel } from "../../components/panel";
import { EmptyState } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import { formatDateTime } from "../../lib/format";
import { plainName } from "../../lib/producer";
import type { OperationsAgentRecord, OperationsAgentsSnapshot } from "../../lib/types";
import { useLastRefreshed } from "../../lib/use-last-refreshed";
import { runsAsText } from "./persona";

const FILTERS = [
  { key: "tier", label: "Tier", all: "All tiers" },
  { key: "pod", label: "Department", all: "All departments" },
  { key: "state", label: "State", all: "All states" },
] as const;

type Chosen = Record<(typeof FILTERS)[number]["key"], string>;

/** Every role with what it does now, and the filters above it. */
export function CrewTable({
  snapshot,
  loading,
  loadedAt,
  onSelect,
}: {
  snapshot: OperationsAgentsSnapshot | null;
  loading: boolean;
  loadedAt: string | null;
  onSelect: (agent: OperationsAgentRecord) => void;
}) {
  const [viewMode, setViewMode] = useState<"working" | "all">("all");
  const [chosen, setChosen] = useState<Chosen>({ tier: "ALL", pod: "ALL", state: "ALL" });
  const lastSnapshotLabel = useLastRefreshed(loadedAt);
  const agents = useMemo(() => snapshot?.agents ?? [], [snapshot]);

  const filteredAgents = useMemo(
    () =>
      agents.filter(
        (agent) =>
          (viewMode === "all" || agent.active_production_ids.length > 0) &&
          FILTERS.every(({ key }) => chosen[key] === "ALL" || agent[key] === chosen[key]),
      ),
    [agents, viewMode, chosen],
  );

  return (
    <>
      <Panel title="Filters">
        <div className="inline-actions" style={{ marginBottom: "0.75rem" }}>
          <span className="muted">View mode</span>
          <button
            type="button"
            className={`secondary-button ${viewMode === "all" ? "active-tab" : ""}`}
            onClick={() => setViewMode("all")}
            title="Show every role on the roster"
          >
            All roles
          </button>
          <button
            type="button"
            className={`secondary-button ${viewMode === "working" ? "active-tab" : ""}`}
            onClick={() => setViewMode("working")}
            title="Show only roles with a step running on a production"
          >
            Working now
          </button>
        </div>
        <div className="filters-grid">
          {FILTERS.map(({ key, label, all }) => (
            <label key={key}>
              {label}
              <select
                value={chosen[key]}
                onChange={(event) => setChosen((current) => ({ ...current, [key]: event.target.value }))}
              >
                <option value="ALL">{all}</option>
                {[...new Set(agents.map((agent) => agent[key]))].sort().map((value) => (
                  <option key={value} value={value}>
                    {plainName(value)}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      </Panel>

      <Panel
        title="Roles"
        actions={lastSnapshotLabel ? <span className="last-refreshed">{lastSnapshotLabel}</span> : undefined}
      >
        <p className="muted">
          {filteredAgents.length === agents.length
            ? `${agents.length} agents.`
            : `${filteredAgents.length} of ${agents.length} agents match the filters.`}{" "}
          A role shows as busy only while one of its steps is running.
          Last snapshot: {snapshot ? formatDateTime(snapshot.generated_at) : "n/a"}.
        </p>
        <div className="table-wrap">
          <table className="data-table">
            <caption className="sr-only">
              Full agent roster with state, workload, and specialization.
            </caption>
            <thead>
              <tr>
                <th scope="col">Agent</th>
                <th scope="col">Tier</th>
                <th scope="col">Department</th>
                <th scope="col">State</th>
                <th scope="col">Workload</th>
                <th scope="col">Specialties</th>
                <th scope="col">How it works</th>
                <th scope="col">Last heartbeat</th>
              </tr>
            </thead>
            <tbody>
              {filteredAgents.map((agent) => (
                <AgentRow
                  key={agent.agent_id}
                  agent={agent}
                  onSelect={() => onSelect(agent)}
                />
              ))}
            </tbody>
          </table>
        </div>
        {filteredAgents.length === 0 && !loading && agents.length === 0 && (
          <EmptyState
            title="No runtime agents available"
            action={
              <Link href="/settings" className="secondary-button shell-link-button">
                Check Settings
              </Link>
            }
          >
            Ensure the backend gateway is running and reachable, then verify the API base URL.
          </EmptyState>
        )}
        {filteredAgents.length === 0 && !loading && agents.length > 0 && (
          <EmptyState title="No agents match these filters" compact>
            Try All roles, or clear the tier, department and state filters.
          </EmptyState>
        )}
      </Panel>
    </>
  );
}

function AgentRow({
  agent,
  onSelect,
  rowClassName,
}: {
  agent: OperationsAgentRecord;
  onSelect: () => void;
  rowClassName?: string;
}) {
  const stateClass = agent.state.toLowerCase();
  const specialties = agent.specialties.map(plainName).join(", ") || "n/a";
  return (
    <tr className={rowClassName}>
      <td>
        <button type="button" className="link-button" onClick={onSelect}>
          <strong>{agent.name}</strong>
          <TechnicalName code={agent.agent_id} />
          {agent.online === false && (
            <div className="muted">Planned (build-out PR {agent.online_in_build_pr})</div>
          )}
        </button>
      </td>
      <td>{plainName(agent.model_tier ? `${agent.tier}, ${agent.model_tier} model` : agent.tier)}</td>
      <td>{plainName(agent.pod)}</td>
      <td>
        <span className={`status-dot ${stateClass}`} aria-hidden="true" />
        {plainName(agent.state)}
      </td>
      <td>{agent.workload_pct}%</td>
      <td title={specialties}>{specialties}</td>
      <td>
        <span className={`connection-chip ${agent.runs_as === "model" ? "live" : "idle"}`}>{runsAsText(agent)}</span>
      </td>
      <td>{formatDateTime(agent.last_heartbeat_iso)}</td>
    </tr>
  );
}
