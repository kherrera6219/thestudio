/** A production change or a live message as a row of the table. */
import { roleName } from "../../lib/names";
import type { BusEventRecord, LiveStateStreamEvent, ProductionActivityEvent } from "../../lib/types";

// Which lane a production's stage belongs to: the brief is a directive, the shoot is
// production, review is audit, delivery is knowledge, a cancellation is the user's call.
function deriveProtocol(eventType: string): BusEventRecord["protocol"] {
  if (eventType.includes("IN_PRODUCTION")) {
    return "BETA";
  }
  if (eventType.includes("IN_REVIEW")) {
    return "DELTA";
  }
  if (eventType.includes("CANCELLED")) {
    return "OMEGA";
  }
  if (eventType.includes("DELIVERED")) {
    return "SIGMA";
  }
  return "ALPHA";
}

export function mapEventToBusRecord(event: ProductionActivityEvent, index: number): BusEventRecord {
  const productionId = event.production_id;
  const protocol = deriveProtocol(event.event_type);
  return {
    id: `${productionId}-${event.event_type}-${event.ts}-${index}`,
    ts: event.ts,
    protocol,
    producer: "orchestrator",
    consumer: "derived (not a bus consumer)",
    message_type: event.event_type,
    topic: `production.status.${event.new_state.toLowerCase()}`,
    summary: event.title || "A production",
    subject: productionId,
    priority: event.run_status?.startsWith("shoot_") ? "HIGH" : "NORMAL",
    payload: {
      production_id: productionId,
      previous_state: event.previous_state,
      new_state: event.new_state,
      run_status: event.run_status ?? null,
      event_type: event.event_type,
      timestamp: event.ts,
    },
  };
}

/** What a live message is about: a film by its title, or a role by its name. */
function subjectOf({ mission_id: missionId, payload }: LiveStateStreamEvent): { summary: string; subject?: string } {
  const role = typeof payload.agent_id === "string" ? payload.agent_id : undefined;
  const title = typeof payload.title === "string" ? payload.title : "";
  const summary = title || (role ? roleName(role) : missionId ? "A production" : "The studio");
  return { summary, subject: missionId ?? role };
}

export function mapLiveStreamToBusRecord(event: LiveStateStreamEvent): BusEventRecord | null {
  const eventType = event.event_type.trim();
  if (!eventType) {
    return null;
  }
  const state = (event.state ?? "").toUpperCase();
  return {
    id: `${event.stream_id}-${eventType}`,
    ts: event.created_at ?? new Date().toISOString(),
    protocol: deriveProtocol(eventType),
    producer: event.producer ?? "orchestrator",
    consumer: "derived (not a bus consumer)",
    message_type: eventType,
    topic: event.topic ?? `mission.state.${state.toLowerCase()}`,
    ...subjectOf(event),
    priority: state === "FAILED" ? "HIGH" : "NORMAL",
    payload: event.payload,
  };
}
