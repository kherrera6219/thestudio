"use client";

import { useMemo, useState } from "react";

import { Panel } from "../../components/panel";
import { TechnicalName } from "../../components/technical-name";
import { formatDateTime } from "../../lib/format";
import { plainName } from "../../lib/producer";
import type { OperationsAgentRecord } from "../../lib/types";
import { visibleRows } from "../../lib/visible-rows";
import { firstLines, type LogEntry, type LogLevel } from "./crew-log";
import { Persona, runsAsText } from "./persona";

const LOG_HEIGHT_PX = 280;
const LOG_ROW_HEIGHT_PX = 54;
const LEVELS = [
  { level: "ALL", label: "All" },
  { level: "INFO", label: "Info" },
  { level: "WARNING", label: "Warning" },
  { level: "ERROR", label: "Error" },
] as const;

/** One role: what it does now, what it reported, and who it is. */
export function RoleDetails({
  agent,
  log,
  onClose,
}: {
  agent: OperationsAgentRecord;
  log: LogEntry[];
  onClose: () => void;
}) {
  return (
    <Panel
      title={`About the ${agent.name}`}
      actions={
        <button type="button" className="secondary-button" onClick={onClose}>
          Close
        </button>
      }
    >
      <TechnicalName code={agent.agent_id} />
      <dl>
        <div>
          <dt>Name</dt>
          <dd>{agent.name}</dd>
        </div>
        <div>
          <dt>Role</dt>
          <dd>{agent.role}</dd>
        </div>
        <div>
          <dt>Department</dt>
          <dd>{plainName(agent.pod)}</dd>
        </div>
        <div>
          <dt>How it works</dt>
          <dd>{runsAsText(agent)}</dd>
        </div>
        <div>
          <dt>Status</dt>
          <dd>{plainName(agent.state)}</dd>
        </div>
        <div>
          <dt>Waiting for it</dt>
          <dd>{agent.queue_depth}</dd>
        </div>
        <div>
          <dt>Workload</dt>
          <dd>{agent.workload_pct}%</dd>
        </div>
        <div>
          <dt>Last heartbeat</dt>
          <dd>{formatDateTime(agent.last_heartbeat_iso)}</dd>
        </div>
      </dl>
      <RoleLog agent={agent} log={log} />
      <Persona agent={agent} />
    </Panel>
  );
}

function RoleLog({ agent, log }: { agent: OperationsAgentRecord; log: LogEntry[] }) {
  const [level, setLevel] = useState<"ALL" | LogLevel>("ALL");
  const [scrollTop, setScrollTop] = useState(0);

  // Scroll the log back to the top when the agent or level filter changes
  // (reset during render, so the old offset never paints for the new list).
  const viewKey = `${agent.agent_id}|${level}`;
  const [lastViewKey, setLastViewKey] = useState(viewKey);
  if (viewKey !== lastViewKey) {
    setLastViewKey(viewKey);
    setScrollTop(0);
  }

  const entries = useMemo(() => {
    const found = log.filter(
      (entry) => entry.agentId === agent.agent_id && (level === "ALL" || entry.level === level),
    );
    return found.length > 0 ? found : firstLines(agent);
  }, [log, agent, level]);
  const view = visibleRows(entries, scrollTop, { height: LOG_HEIGHT_PX, rowHeight: LOG_ROW_HEIGHT_PX });

  return (
    <>
      <div className="inline-actions">
        <span className="muted">Log level</span>
        {LEVELS.map((option) => (
          <button
            key={option.level}
            type="button"
            className={`secondary-button ${level === option.level ? "active-tab" : ""}`}
            onClick={() => setLevel(option.level)}
          >
            {option.label}
          </button>
        ))}
      </div>
      <p className="muted">
        {entries.length} log {entries.length === 1 ? "entry" : "entries"}, newest first. Scroll for older ones.
      </p>
      <div
        className="virtual-log-shell"
        role="region"
        aria-label={`Log of the ${agent.name}`}
        tabIndex={0}
        style={{ maxHeight: `${LOG_HEIGHT_PX}px` }}
        onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
      >
        <ul className="virtual-log-list">
          {view.topSpacerHeight > 0 && (
            <li
              className="virtual-log-spacer"
              aria-hidden="true"
              style={{ height: `${view.topSpacerHeight}px` }}
            />
          )}
          {view.rows.map((entry) => (
            <li key={entry.id} className={`virtual-log-item level-${entry.level.toLowerCase()}`}>
              <div className="virtual-log-meta">
                <strong>{formatDateTime(entry.ts)}</strong>
                <span>{plainName(entry.level)}</span>
                <span>
                  {plainName(entry.eventType)} <TechnicalName code={entry.eventType} />
                </span>
              </div>
              <p>{entry.message}</p>
            </li>
          ))}
          {view.bottomSpacerHeight > 0 && (
            <li
              className="virtual-log-spacer"
              aria-hidden="true"
              style={{ height: `${view.bottomSpacerHeight}px` }}
            />
          )}
        </ul>
      </div>
    </>
  );
}
