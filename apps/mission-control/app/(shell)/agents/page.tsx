"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";

import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { EmptyState, StatusBadge, SystemMessage } from "../../components/status";
import {
  getOperationsAgents,
  missionStateStreamUrl,
  parseLiveStateStreamMessage,
} from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import { useLastRefreshed } from "../../lib/use-last-refreshed";
import type { OperationsAgentRecord, OperationsAgentsSnapshot } from "../../lib/types";
import { useLoadData } from "../../lib/use-load-data";

const POLL_INTERVAL_MS = 2000;
const STREAM_REFRESH_DEBOUNCE_MS = 500;
const AGENT_LOG_HEIGHT_PX = 280;
const AGENT_LOG_ROW_HEIGHT_PX = 54;
const AGENT_LOG_OVERSCAN_ROWS = 8;
const MAX_AGENT_LOG_ENTRIES = 2500;

type AgentLogLevel = "INFO" | "WARNING" | "ERROR";

type AgentLogEntry = {
  id: string;
  ts: string;
  agentId: string;
  level: AgentLogLevel;
  eventType: string;
  message: string;
};

function mapAgentStateToLevel(agent: OperationsAgentRecord): AgentLogLevel {
  if (agent.state === "ERROR") {
    return "ERROR";
  }
  if (agent.queue_depth >= 5 || agent.workload_pct >= 85) {
    return "WARNING";
  }
  return "INFO";
}

function inferEventLevel(eventType: string): AgentLogLevel {
  const normalized = eventType.toUpperCase();
  if (normalized.includes("ERROR") || normalized.includes("FAILED")) {
    return "ERROR";
  }
  if (normalized.includes("WARN") || normalized.includes("PAUSED")) {
    return "WARNING";
  }
  return "INFO";
}

export default function AgentsPage() {
  const [viewMode, setViewMode] = useState<"working" | "all">("all");
  const [tierFilter, setTierFilter] = useState<string>("ALL");
  const [podFilter, setPodFilter] = useState<string>("ALL");
  const [stateFilter, setStateFilter] = useState<string>("ALL");
  const [snapshot, setSnapshot] = useState<OperationsAgentsSnapshot | null>(null);
  const [selectedAgent, setSelectedAgent] = useState<OperationsAgentRecord | null>(null);
  const [logLevel, setLogLevel] = useState<"ALL" | "INFO" | "WARNING" | "ERROR">("ALL");
  const [agentLogs, setAgentLogs] = useState<AgentLogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastSnapshotAt, setLastSnapshotAt] = useState<string | null>(null);
  const [transportMode, setTransportMode] = useState<"stream" | "poll">("poll");
  const [streamEventsSeen, setStreamEventsSeen] = useState(0);
  const [streamErrors, setStreamErrors] = useState(0);
  const [pollFallbackTicks, setPollFallbackTicks] = useState(0);
  const [agentLogScrollTop, setAgentLogScrollTop] = useState(0);
  const lastStreamRefreshRef = useRef(0);
  const lastSnapshotLabel = useLastRefreshed(lastSnapshotAt);

  const load = useCallback(async () => {
    setError(null);
    try {
      const data = await getOperationsAgents();
      setSnapshot(data);
      setLastSnapshotAt(new Date().toISOString());
      const generatedAt = data.generated_at;
      const heartbeatLogs: AgentLogEntry[] = data.agents.map((agent) => ({
        id: `heartbeat-${generatedAt}-${agent.agent_id}`,
        ts: generatedAt,
        agentId: agent.agent_id,
        level: mapAgentStateToLevel(agent),
        eventType: "AGENT_HEARTBEAT",
        message: `state=${agent.state} queue=${agent.queue_depth} workload=${agent.workload_pct}%`,
      }));
      setAgentLogs((current) => [...heartbeatLogs, ...current].slice(0, MAX_AGENT_LOG_ENTRIES));
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Unable to load agent telemetry.");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoadData(load);

  useEffect(() => {
    const startPollingFallback = () => {
      setTransportMode("poll");
      void load();
      const intervalId = window.setInterval(() => {
        setPollFallbackTicks((count) => count + 1);
        void load();
      }, POLL_INTERVAL_MS);
      return () => window.clearInterval(intervalId);
    };

    if (typeof window === "undefined" || typeof window.EventSource === "undefined") {
      return startPollingFallback();
    }

    const eventSource = new EventSource(
      missionStateStreamUrl({
        includeAgentEvents: true,
      }),
    );
    let closeFallback: (() => void) | null = null;
    let streamOpen = false;

    eventSource.onopen = () => {
      streamOpen = true;
      setTransportMode("stream");
      if (closeFallback) {
        closeFallback();
        closeFallback = null;
      }
    };

    eventSource.onerror = () => {
      setStreamErrors((count) => count + 1);
      if (!streamOpen) {
        if (!closeFallback) {
          closeFallback = startPollingFallback();
        }
        return;
      }
      streamOpen = false;
      eventSource.close();
      if (!closeFallback) {
        closeFallback = startPollingFallback();
      }
    };

    eventSource.addEventListener("state_event", (streamEvent: MessageEvent<string>) => {
      const parsed = parseLiveStateStreamMessage(streamEvent.data);
      if (!parsed) {
        return;
      }
      const eventType = parsed.event_type.toUpperCase();
      if (!eventType.startsWith("AGENT_") && !eventType.startsWith("MISSION_")) {
        return;
      }
      setStreamEventsSeen((count) => count + 1);
      const payload = parsed.payload;
      const payloadAgentId =
        typeof payload.agent_id === "string"
          ? payload.agent_id
          : typeof payload.assigned_agent_id === "string"
            ? payload.assigned_agent_id
            : "system";
      const payloadMessage =
        typeof payload.message === "string"
          ? payload.message
          : `${eventType.toLowerCase()} observed via live state stream.`;
      setAgentLogs((current) =>
        [
          {
            id: `stream-${parsed.stream_id}`,
            ts: parsed.created_at ?? new Date().toISOString(),
            agentId: payloadAgentId,
            level: inferEventLevel(eventType),
            eventType,
            message: payloadMessage,
          },
          ...current,
        ].slice(0, MAX_AGENT_LOG_ENTRIES),
      );
      const now = Date.now();
      if ((now - lastStreamRefreshRef.current) < STREAM_REFRESH_DEBOUNCE_MS) {
        return;
      }
      lastStreamRefreshRef.current = now;
      void load();
    });

    return () => {
      eventSource.close();
      if (closeFallback) {
        closeFallback();
      }
    };
  }, [load]);

  // Scroll the log back to the top when the agent or level filter changes
  // (reset during render, so the old offset never paints for the new list).
  const logViewKey = `${selectedAgent?.agent_id ?? ""}|${logLevel}`;
  const [lastLogViewKey, setLastLogViewKey] = useState(logViewKey);
  if (logViewKey !== lastLogViewKey) {
    setLastLogViewKey(logViewKey);
    setAgentLogScrollTop(0);
  }

  const agents = useMemo(() => snapshot?.agents ?? [], [snapshot]);

  const tiers = useMemo(() => {
    const discovered = new Set<string>();
    agents.forEach((item) => discovered.add(item.tier));
    return ["ALL", ...Array.from(discovered).sort()];
  }, [agents]);

  const pods = useMemo(() => {
    const discovered = new Set<string>();
    agents.forEach((item) => discovered.add(item.pod));
    return ["ALL", ...Array.from(discovered).sort()];
  }, [agents]);

  const states = useMemo(() => {
    const discovered = new Set<string>();
    agents.forEach((item) => discovered.add(item.state));
    return ["ALL", ...Array.from(discovered).sort()];
  }, [agents]);

  const filteredAgents = useMemo(
    () =>
      agents.filter((agent) => {
        if (viewMode === "working" && agent.active_production_ids.length === 0) {
          return false;
        }
        if (tierFilter !== "ALL" && agent.tier !== tierFilter) {
          return false;
        }
        if (podFilter !== "ALL" && agent.pod !== podFilter) {
          return false;
        }
        if (stateFilter !== "ALL" && agent.state !== stateFilter) {
          return false;
        }
        return true;
      }),
    [agents, viewMode, tierFilter, podFilter, stateFilter],
  );


  const selectedAgentLogs = useMemo(() => {
    if (!selectedAgent) {
      return [] as AgentLogEntry[];
    }
    const scoped = agentLogs.filter((entry) => entry.agentId === selectedAgent.agent_id);
    return scoped.filter((entry) => (logLevel === "ALL" ? true : entry.level === logLevel));
  }, [agentLogs, selectedAgent, logLevel]);

  const visibleAgentLogs = useMemo(() => {
    if (!selectedAgent) {
      return [] as AgentLogEntry[];
    }
    if (selectedAgentLogs.length > 0) {
      return selectedAgentLogs;
    }
    return [
      {
        id: `fallback-selected-${selectedAgent.agent_id}`,
        ts: new Date().toISOString(),
        agentId: selectedAgent.agent_id,
        level: "INFO" as AgentLogLevel,
        eventType: "AGENT_SELECTED",
        message: "Agent selected for inspection.",
      },
      {
        id: `fallback-assignments-${selectedAgent.agent_id}`,
        ts: new Date().toISOString(),
        agentId: selectedAgent.agent_id,
        level: "INFO" as AgentLogLevel,
        eventType: "AGENT_ASSIGNMENTS",
        message: `Working on: ${selectedAgent.active_production_ids.join(", ") || "no productions"}`,
      },
      {
        id: `fallback-specialties-${selectedAgent.agent_id}`,
        ts: new Date().toISOString(),
        agentId: selectedAgent.agent_id,
        level: "INFO" as AgentLogLevel,
        eventType: "AGENT_SPECIALTIES",
        message: `Specialty scope: ${selectedAgent.specialties.join(", ")}`,
      },
    ];
  }, [selectedAgent, selectedAgentLogs]);

  const virtualizedAgentLogs = useMemo(() => {
    const totalRows = visibleAgentLogs.length;
    if (totalRows === 0) {
      return {
        rows: [] as AgentLogEntry[],
        topSpacerHeight: 0,
        bottomSpacerHeight: 0,
      };
    }
    const visibleRows = Math.ceil(AGENT_LOG_HEIGHT_PX / AGENT_LOG_ROW_HEIGHT_PX);
    const startIndexRaw = Math.max(
      0,
      Math.floor(agentLogScrollTop / AGENT_LOG_ROW_HEIGHT_PX) - AGENT_LOG_OVERSCAN_ROWS,
    );
    const startIndex = Math.min(totalRows - 1, startIndexRaw);
    const endExclusive = Math.min(totalRows, startIndex + visibleRows + AGENT_LOG_OVERSCAN_ROWS * 2);
    return {
      rows: visibleAgentLogs.slice(startIndex, endExclusive),
      topSpacerHeight: startIndex * AGENT_LOG_ROW_HEIGHT_PX,
      bottomSpacerHeight: Math.max(0, (totalRows - endExclusive) * AGENT_LOG_ROW_HEIGHT_PX),
    };
  }, [visibleAgentLogs, agentLogScrollTop]);

  return (
    <div className="page shell-page">
      <PageHeader
        compact
        eyebrow="Agents"
        title="Studio Crew"
        description="The studio's roles, how each one does its job, and who is working on a production now."
      />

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
          <label>
            Tier
            <select value={tierFilter} onChange={(event) => setTierFilter(event.target.value)}>
              {tiers.map((tier) => (
                <option key={tier} value={tier}>
                  {tier === "ALL" ? "All tiers" : tier}
                </option>
              ))}
            </select>
          </label>
          <label>
            Department
            <select value={podFilter} onChange={(event) => setPodFilter(event.target.value)}>
              {pods.map((pod) => (
                <option key={pod} value={pod}>
                  {pod === "ALL" ? "All departments" : pod}
                </option>
              ))}
            </select>
          </label>
          <label>
            State
            <select value={stateFilter} onChange={(event) => setStateFilter(event.target.value)}>
              {states.map((state) => (
                <option key={state} value={state}>
                  {state === "ALL" ? "All states" : state}
                </option>
              ))}
            </select>
          </label>
        </div>
      </Panel>

      <Panel title="Runtime Dependencies">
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
        {!error && snapshot && (
          <div role="alert" aria-live="polite">
            {!snapshot.runtime.consumer_running && (
              <p className="warning-box">
                The message bus listener is not running. Productions still run, but the activity feed may be out of date.
              </p>
            )}
            {!snapshot.runtime.protocol_ready && (
              <p className="warning-box">
                Message checks are unavailable, so messages between services are not validated.
              </p>
            )}
            {!snapshot.runtime.redis_ready && (
              <p className="warning-box">
                Redis is unavailable — event streaming and state bus features are degraded.
              </p>
            )}
            {!snapshot.runtime.db_ready && (
              <p className="error-box">
                Database is unavailable — all production operations are blocked.
              </p>
            )}
          </div>
        )}
        {!error && (
          <ul className="summary-list">
            <li>
              <strong>Redis</strong>
              <StatusBadge tone={snapshot?.runtime.redis_ready ? "healthy" : "critical"}>
                {snapshot?.runtime.redis_ready ? "Healthy" : "Unavailable"}
              </StatusBadge>
            </li>
            <li>
              <strong>Database</strong>
              <StatusBadge tone={snapshot?.runtime.db_ready ? "healthy" : "critical"}>
                {snapshot?.runtime.db_ready ? "Ready" : "Unavailable"}
              </StatusBadge>
            </li>
            <li>
              <strong>Protocol validation</strong>
              <StatusBadge tone={snapshot?.runtime.protocol_ready ? "healthy" : "warning"}>
                {snapshot?.runtime.protocol_ready ? "Ready" : "Unavailable"}
              </StatusBadge>
            </li>
            <li>
              <strong>Message bus listener</strong>
              <StatusBadge tone={snapshot?.runtime.consumer_running ? "healthy" : "warning"}>
                {snapshot?.runtime.consumer_running ? "Running" : "Not running"}
              </StatusBadge>
            </li>
            <li>
              <strong>Topology mode</strong>
              <StatusBadge tone={snapshot?.topology_mode === "full-dedicated" ? "healthy" : snapshot?.topology_mode === "dedicated" ? "warning" : "neutral"}>
                {snapshot?.topology_mode ?? "condensed"}
              </StatusBadge>
            </li>
            <li>
              <strong>Transport mode</strong>
              <StatusBadge tone={transportMode === "stream" ? "healthy" : "warning"}>
                {transportMode}
              </StatusBadge>
            </li>
            <li>
              <strong>Stream events</strong>
              <span>{streamEventsSeen}</span>
            </li>
            <li>
              <strong>Stream errors</strong>
              <span>{streamErrors > 0 ? streamErrors : "—"}</span>
            </li>
            <li>
              <strong>Poll fallback ticks</strong>
              <span>{pollFallbackTicks > 0 ? pollFallbackTicks : "—"}</span>
            </li>
          </ul>
        )}
      </Panel>

      {/* Suppress snapshot + distribution panels entirely when telemetry is unavailable */}
      {!error && <Panel title="Studio and Production Snapshot">
        {loading && <p className="muted">Loading studio workload summary...</p>}
        {!loading && snapshot && (
          <ul className="summary-list">
            <li>
              <strong>Total agents</strong>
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

      {!error && <Panel title="State Distribution">
        {!loading && snapshot && (
          <ul className="summary-list">
            {Object.entries(snapshot.state_counts).map(([state, count]) => (
              <li key={state}>
                <strong>{state}</strong>
                <span>{count} agent(s)</span>
              </li>
            ))}
          </ul>
        )}
      </Panel>}

      <Panel
        title="Agent Grid"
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
              Full agent roster with state, queue depth, workload, and specialization.
            </caption>
            <thead>
              <tr>
                <th scope="col">Agent</th>
                <th scope="col">Tier</th>
                <th scope="col">Department</th>
                <th scope="col">State</th>
                <th scope="col">Queue</th>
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
                  onSelect={() => setSelectedAgent(agent)}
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

      <Panel title="Departments">
        {!loading && snapshot && (
          <ul className="summary-list">
            {Object.entries(snapshot.pod_counts).map(([pod, count]) => (
              <li key={pod}>
                <strong>{pod}</strong>
                <span>{count} agent(s)</span>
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

      {selectedAgent && (
        <Panel
          title={`Agent Detail - ${selectedAgent.agent_id}`}
          actions={
            <button type="button" className="secondary-button" onClick={() => setSelectedAgent(null)}>
              Close
            </button>
          }
        >
          <dl>
            <div>
              <dt>Name</dt>
              <dd>{selectedAgent.name}</dd>
            </div>
            <div>
              <dt>Role</dt>
              <dd>{selectedAgent.role}</dd>
            </div>
            <div>
              <dt>Department</dt>
              <dd>{selectedAgent.pod}</dd>
            </div>
            <div>
              <dt>How it works</dt>
              <dd>{runsAsText(selectedAgent)}</dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>{selectedAgent.state}</dd>
            </div>
            <div>
              <dt>Queue Depth</dt>
              <dd>{selectedAgent.queue_depth}</dd>
            </div>
            <div>
              <dt>Workload</dt>
              <dd>{selectedAgent.workload_pct}%</dd>
            </div>
            <div>
              <dt>Last Heartbeat</dt>
              <dd>{formatDateTime(selectedAgent.last_heartbeat_iso)}</dd>
            </div>
          </dl>
          <div className="inline-actions">
            <span className="muted">Log Level</span>
            <button
              type="button"
              className={`secondary-button ${logLevel === "ALL" ? "active-tab" : ""}`}
              onClick={() => setLogLevel("ALL")}
            >
              All
            </button>
            <button
              type="button"
              className={`secondary-button ${logLevel === "INFO" ? "active-tab" : ""}`}
              onClick={() => setLogLevel("INFO")}
            >
              Info
            </button>
            <button
              type="button"
              className={`secondary-button ${logLevel === "WARNING" ? "active-tab" : ""}`}
              onClick={() => setLogLevel("WARNING")}
            >
              Warning
            </button>
            <button
              type="button"
              className={`secondary-button ${logLevel === "ERROR" ? "active-tab" : ""}`}
              onClick={() => setLogLevel("ERROR")}
            >
              Error
            </button>
          </div>
          <p className="muted">
            Rendering {virtualizedAgentLogs.rows.length} of {visibleAgentLogs.length} log entries (windowed).
          </p>
          <div
            className="virtual-log-shell"
            style={{ maxHeight: `${AGENT_LOG_HEIGHT_PX}px` }}
            onScroll={(event) => setAgentLogScrollTop(event.currentTarget.scrollTop)}
          >
            <ul className="virtual-log-list">
              {virtualizedAgentLogs.topSpacerHeight > 0 && (
                <li
                  className="virtual-log-spacer"
                  aria-hidden="true"
                  style={{ height: `${virtualizedAgentLogs.topSpacerHeight}px` }}
                />
              )}
              {virtualizedAgentLogs.rows.map((entry) => (
                <li key={entry.id} className={`virtual-log-item level-${entry.level.toLowerCase()}`}>
                  <div className="virtual-log-meta">
                    <strong>{formatDateTime(entry.ts)}</strong>
                    <span>{entry.level}</span>
                    <span>{entry.eventType}</span>
                  </div>
                  <p>{entry.message}</p>
                </li>
              ))}
              {virtualizedAgentLogs.bottomSpacerHeight > 0 && (
                <li
                  className="virtual-log-spacer"
                  aria-hidden="true"
                  style={{ height: `${virtualizedAgentLogs.bottomSpacerHeight}px` }}
                />
              )}
            </ul>
          </div>
          <h3 className="section-title">Persona</h3>
          <p className="muted">{personaNote(selectedAgent)}</p>
          <dl>
            <div>
              <dt>Job Title</dt>
              <dd>{selectedAgent.persona_profile.job_role.title}</dd>
            </div>
            <div>
              <dt>Scope</dt>
              <dd>{selectedAgent.persona_profile.job_role.scope}</dd>
            </div>
            <div>
              <dt>Primary Protocol</dt>
              <dd>
                {selectedAgent.persona_profile.protocol.primary_code} (
                {selectedAgent.persona_profile.protocol.primary_name})
              </dd>
            </div>
            <div>
              <dt>Model Routing</dt>
              <dd>
                {String(selectedAgent.persona_profile.api_configuration.model_routing.provider)}/
                {String(selectedAgent.persona_profile.api_configuration.model_routing.model)}
              </dd>
            </div>
          </dl>
          <PersonaList title="Background" items={selectedAgent.persona_profile.education_certifications} />
          <PersonaList title="Traits" items={selectedAgent.persona_profile.traits_skills} />
          <PersonaList title="How they work" items={selectedAgent.persona_profile.methods_procedures} />
          <PersonaList title="What good work looks like" items={selectedAgent.persona_profile.quality_standards} />
          <PersonaList title="What they avoid" items={selectedAgent.persona_profile.avoid} />
          <PersonaList title="Works with" items={selectedAgent.persona_profile.tools} />
          {(selectedAgent.persona_profile.project_guidance ?? []).length > 0 && (
            <>
              <h4 className="section-title">By kind of production</h4>
              <ul className="persona-list">
                {(selectedAgent.persona_profile.project_guidance ?? []).map((item) => (
                  <li key={`${item.kind}-${item.key}`}>
                    <strong>{item.key.replaceAll("_", " ")}:</strong> {item.text}
                  </li>
                ))}
              </ul>
            </>
          )}
          <h4 className="section-title">Master Instruction</h4>
          <p className="muted">{selectedAgent.persona_profile.master_instruction}</p>
          <h4 className="section-title">Standards Alignment</h4>
          <ul className="summary-list">
            {selectedAgent.persona_profile.standards_alignment.map((item) => (
              <li key={item.standard_id}>
                <strong>
                  {item.framework} ({item.version})
                </strong>
                <span>{item.role_mapping}</span>
              </li>
            ))}
          </ul>
          <h4 className="section-title">Evidence Sources</h4>
          <ul className="summary-list">
            {selectedAgent.persona_profile.evidence_sources.map((source) => (
              <li key={source.source_id}>
                <strong>{source.organization}</strong>
                <span>
                  <a href={source.url} target="_blank" rel="noreferrer noopener">
                    {source.title}
                  </a>{" "}
                  ({source.version}) - verified {formatDateTime(source.last_verified)}
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
}

function PersonaList({ title, items = [] }: { title: string; items?: string[] }) {
  if (items.length === 0) return null;
  return (
    <>
      <h4 className="section-title">{title}</h4>
      <ul className="persona-list">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </>
  );
}

/** Whether an AI model reads this persona today, or it only describes a fixed step. */
function personaNote(agent: OperationsAgentRecord): string {
  switch (agent.runs_as) {
    case "model":
      return "These are the instructions its AI model gets on every call.";
    case "shared":
      return `The ${agent.done_by ?? "lead role"} does this work, and its AI model gets this role's methods too.`;
    case "step":
      return "This role runs as a fixed studio step, so no AI model reads this persona today.";
    default:
      return "";
  }
}

/** How the role's job gets done, in plain words. */
function runsAsText(agent: OperationsAgentRecord): string {
  switch (agent.runs_as) {
    case "model":
      return "Its own AI model";
    case "shared":
      return `Done by the ${agent.done_by ?? "lead role"}`;
    case "step":
      return "Studio step";
    default:
      return "Unknown";
  }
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
  const specialties = agent.specialties.length > 0 ? agent.specialties.join(", ") : "n/a";
  return (
    <tr className={rowClassName}>
      <td>
        <button type="button" className="link-button" onClick={onSelect}>
          <strong>{agent.name}</strong>
          <div className="muted">{agent.agent_id}</div>
          {agent.online === false && (
            <div className="muted">Planned (build-out PR {agent.online_in_build_pr})</div>
          )}
        </button>
      </td>
      <td>{agent.model_tier ? `${agent.tier} · ${agent.model_tier} model` : agent.tier}</td>
      <td>{agent.pod}</td>
      <td>
        <span className={`status-dot ${stateClass}`} aria-hidden="true" />
        {agent.state}
      </td>
      <td>{agent.queue_depth}</td>
      <td>{agent.workload_pct}%</td>
      <td title={specialties}>{specialties}</td>
      <td>
        <span className={`connection-chip ${agent.runs_as === "model" ? "live" : "idle"}`}>{runsAsText(agent)}</span>
      </td>
      <td>{formatDateTime(agent.last_heartbeat_iso)}</td>
    </tr>
  );
}
