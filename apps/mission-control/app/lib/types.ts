import type { ApiSchemas } from "./types/api";

/** One production's latest status change, newest first, from /v1/operations/events. */
export type ProductionActivityEvent = ApiSchemas["ActivityEvent"];

export type LiveStateStreamEvent = ApiSchemas["StreamEvent"];

export type BusEventRecord = {
  id: string;
  ts: string;
  protocol: "ALPHA" | "BETA" | "DELTA" | "SIGMA" | "OMEGA" | "RHO";
  producer: string;
  consumer?: string;
  message_type?: string;
  topic: string;
  summary: string;
  /** The code of what it is about: a production or a role. */
  subject?: string;
  priority: "NORMAL" | "HIGH";
  payload?: Record<string, unknown>;
};

export type AlertRecord = {
  id: string;
  title: string;
  severity: "critical" | "high" | "medium" | "low";
  state: "open" | "acknowledged" | "resolved";
  source: string;
  createdAt: string;
  recommendation: string;
};

export type GatewayHealth = ApiSchemas["GatewayHealth"];

export type ProtocolBusLaneName = "alpha" | "beta" | "delta" | "sigma" | "omega" | "rho";

export type ProtocolBusLaneActivitySnapshot = ApiSchemas["LaneSnapshot"];

export type OperationsSummary = ApiSchemas["OperationsSummary"];

export type OperationsAlertRecord = ApiSchemas["Alert"];

export type OperationsAgentRecord = ApiSchemas["CrewMember"];

export type OperationsAgentsSnapshot = ApiSchemas["Crew"];

export type OperationsAgentIntegrationsSnapshot = ApiSchemas["CrewIntegrations"];
