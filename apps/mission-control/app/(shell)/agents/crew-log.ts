/** What the crew reported, line by line, for the log of one role. */
import { plainName } from "../../lib/producer";
import type { LiveStateStreamEvent, OperationsAgentRecord, OperationsAgentsSnapshot } from "../../lib/types";

export type LogLevel = "INFO" | "WARNING" | "ERROR";

export type LogEntry = {
  id: string;
  ts: string;
  agentId: string;
  level: LogLevel;
  eventType: string;
  message: string;
};

function levelOfState(agent: OperationsAgentRecord): LogLevel {
  if (agent.state === "ERROR") {
    return "ERROR";
  }
  return agent.queue_depth >= 5 || agent.workload_pct >= 85 ? "WARNING" : "INFO";
}

function levelOfEvent(eventType: string): LogLevel {
  if (eventType.includes("ERROR") || eventType.includes("FAILED")) {
    return "ERROR";
  }
  return eventType.includes("WARN") || eventType.includes("PAUSED") ? "WARNING" : "INFO";
}

/** One line for each role from a look at the whole crew. */
export function crewLines({ generated_at: at, agents }: OperationsAgentsSnapshot): LogEntry[] {
  return agents.map((agent) => ({
    id: `heartbeat-${at}-${agent.agent_id}`,
    ts: at,
    agentId: agent.agent_id,
    level: levelOfState(agent),
    eventType: "AGENT_HEARTBEAT",
    message: [
      plainName(agent.state),
      `${agent.workload_pct}% busy`,
      agent.queue_depth > 0 ? `${agent.queue_depth} waiting` : "",
    ]
      .filter(Boolean)
      .join(", "),
  }));
}

/** The line for a message from the live stream; null when it is not about the crew. */
export function streamLine(event: LiveStateStreamEvent): LogEntry | null {
  const eventType = event.event_type.toUpperCase();
  if (!eventType.startsWith("AGENT_") && !eventType.startsWith("MISSION_")) {
    return null;
  }
  const { agent_id: agentId, assigned_agent_id: assignedId, message } = event.payload;
  const named = [agentId, assignedId].find((id): id is string => typeof id === "string");
  return {
    id: `stream-${event.stream_id}`,
    ts: event.created_at ?? new Date().toISOString(),
    agentId: named ?? "system",
    level: levelOfEvent(eventType),
    eventType,
    message: typeof message === "string" ? message : `${plainName(eventType)}, as it happened.`,
  };
}

/** What to show for a role that has reported nothing yet. */
export function firstLines(agent: OperationsAgentRecord): LogEntry[] {
  const count = agent.active_production_ids.length;
  const line = (eventType: string, message: string): LogEntry => ({
    id: `fallback-${eventType}-${agent.agent_id}`,
    ts: new Date().toISOString(),
    agentId: agent.agent_id,
    level: "INFO",
    eventType,
    message,
  });
  return [
    line("AGENT_SELECTED", "Nothing reported yet."),
    line(
      "AGENT_ASSIGNMENTS",
      count === 0 ? "Working on no production." : `Working on ${count} ${count === 1 ? "production" : "productions"}.`,
    ),
    line("AGENT_SPECIALTIES", `Specialties: ${agent.specialties.map(plainName).join(", ") || "none"}`),
  ];
}
