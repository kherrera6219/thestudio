/** What the studio is doing: its health, its agents, its alerts and its log of decisions. */
import { newReference, REFERENCE_HEADER } from "../reference";
import type {
  GatewayHealth,
  LiveStateStreamEvent,
  OperationsAgentIntegrationsSnapshot,
  OperationsAgentsSnapshot,
  OperationsAlertRecord,
  OperationsSummary,
  ProductionActivityEvent,
} from "../types";
import type { ApiSchemas } from "../types/api";
import { ApiError, apiError, fetchJson, missionApiUrl } from "./request";

export function missionStateStreamUrl(params?: {
  missionId?: string;
  includeAgentEvents?: boolean;
}): string {
  const searchParams = new URLSearchParams();
  if (params?.missionId) {
    searchParams.set("mission_id", params.missionId);
  }
  if (params?.includeAgentEvents === false) {
    searchParams.set("include_agent_events", "false");
  }
  const query = searchParams.toString();
  const base = missionApiUrl("/v1/stream/state");
  return query ? `${base}?${query}` : base;
}

export function parseLiveStateStreamMessage(raw: string): LiveStateStreamEvent | null {
  try {
    const parsed = JSON.parse(raw) as LiveStateStreamEvent;
    if (!parsed || typeof parsed !== "object") return null;
    if (typeof parsed.event_type !== "string" || typeof parsed.stream_id !== "string") return null;
    return parsed;
  } catch {
    return null;
  }
}

export async function getGatewayHealth(): Promise<GatewayHealth> {
  return fetchJson<GatewayHealth>(missionApiUrl("/health"));
}

export async function getGatewayReadyState(): Promise<{ ready: boolean; detail?: string }> {
  try {
    await fetchJson(missionApiUrl("/readyz"));
    return { ready: true };
  } catch (error: unknown) {
    if (error instanceof ApiError) {
      return { ready: false, detail: error.message };
    }
    return { ready: false, detail: "Readiness check failed." };
  }
}

export async function getOperationsSummary(): Promise<OperationsSummary> {
  return fetchJson<OperationsSummary>(missionApiUrl("/v1/operations/summary"));
}

export type HealthItem = ApiSchemas["HealthItem"];

/** Asked every few seconds, also while the studio is down. */
export async function getStudioHealth(): Promise<ApiSchemas["StudioHealth"]> {
  return fetchJson(missionApiUrl("/v1/operations/health"));
}

export async function getOperationsAgents(): Promise<OperationsAgentsSnapshot> {
  return fetchJson<OperationsAgentsSnapshot>(missionApiUrl("/v1/operations/agents"));
}

export async function getOperationsAgentIntegrations(): Promise<OperationsAgentIntegrationsSnapshot> {
  return fetchJson<OperationsAgentIntegrationsSnapshot>(missionApiUrl("/v1/operations/agent-integrations"));
}

/** The newest change of each production; the last one's `cursor` asks for older ones. */
export async function listOperationsEvents(limit: number, cursor?: string): Promise<ProductionActivityEvent[]> {
  const older = cursor ? `&cursor=${encodeURIComponent(cursor)}` : "";
  return fetchJson<ProductionActivityEvent[]>(missionApiUrl(`/v1/operations/events?limit=${limit}${older}`));
}

export async function listOperationsAlerts(limit: number): Promise<OperationsAlertRecord[]> {
  return fetchJson<OperationsAlertRecord[]>(missionApiUrl(`/v1/operations/alerts?limit=${limit}`));
}

export async function updateAlertState(
  alertId: string,
  state: "acknowledged" | "resolved",
): Promise<ApiSchemas["AlertState"]> {
  return fetchJson<ApiSchemas["AlertState"]>(
    missionApiUrl(`/v1/operations/alerts/${encodeURIComponent(alertId)}/state`),
    {
      method: "POST",
      body: JSON.stringify({ state }),
    },
  );
}


/** Whether the log of decisions is whole and unchanged. */
export type DecisionCheck = ApiSchemas["DecisionCheck"];

export async function listDecisions(
  given: { productionId?: string; before?: number } = {},
): Promise<ApiSchemas["DecisionPage"]> {
  const query = new URLSearchParams({ limit: "20" });
  if (given.productionId) query.set("production_id", given.productionId);
  if (given.before) query.set("before", String(given.before));
  return fetchJson(missionApiUrl(`/v1/audit?${query.toString()}`));
}

export async function checkDecisions(): Promise<DecisionCheck> {
  return fetchJson(missionApiUrl("/v1/audit/verify"), { timeoutMs: 60_000 });
}

/** The signed log, byte for byte: a changed byte breaks its signature. */
export async function exportDecisions(): Promise<Blob> {
  const reference = newReference();
  const headers = { [REFERENCE_HEADER]: reference };
  const response = await fetch(missionApiUrl("/v1/audit/export"), { cache: "no-store", headers });
  if (!response.ok) throw await apiError(response, reference);
  return response.blob();
}
