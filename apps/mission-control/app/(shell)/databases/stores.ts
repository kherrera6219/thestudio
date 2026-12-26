/** The stores the studio keeps things in, each as a card. */
import { formatDateTime } from "../../lib/format";
import { serviceName } from "../../lib/names";
import type { GatewayHealth, OperationsSummary } from "../../lib/types";

export type DatabaseCard = {
  id: string;
  name: string;
  engine: string;
  status: "healthy" | "degraded" | "planned";
  details: string;
  lastWrite: string;
};

function runtimeFlag(
  summary: OperationsSummary | null,
  key: "object_storage_ready" | "jaeger_ready",
): boolean | null {
  const value = summary?.runtime[key];
  return typeof value === "boolean" ? value : null;
}

function adapterCard(params: {
  id: string;
  name: string;
  engine: string;
  ready: boolean | null;
  healthyDetails: string;
  degradedDetails: string;
  disabledDetails: string;
  lastWrite: string;
}): DatabaseCard {
  return {
    id: params.id,
    name: params.name,
    engine: params.engine,
    status: params.ready === null ? "planned" : params.ready ? "healthy" : "degraded",
    details:
      params.ready === null
        ? params.disabledDetails
        : params.ready
          ? params.healthyDetails
          : params.degradedDetails,
    lastWrite: params.ready === null ? "switched off" : params.lastWrite,
  };
}

export function buildCards(summary: OperationsSummary | null, health: GatewayHealth | null): DatabaseCard[] {
  const redisHealthy = Boolean(health?.redis_healthy);
  const dbHealthy = Boolean(summary?.runtime.db_ready);
  const lastWrite = summary?.generated_at
    ? formatDateTime(summary.generated_at)
    : "not yet";

  return [
    {
      id: "redis",
      name: serviceName("redis"),
      engine: "Redis",
      status: redisHealthy ? "healthy" : "degraded",
      details: redisHealthy ? "Messages and live updates get through." : "It does not answer.",
      lastWrite,
    },
    {
      id: "postgresql",
      name: serviceName("postgres"),
      engine: "PostgreSQL",
      status: dbHealthy ? "healthy" : "degraded",
      details: dbHealthy ? "Productions and history are being saved." : "It does not answer.",
      lastWrite,
    },
    adapterCard({
      id: "object-storage",
      name: serviceName("object-store"),
      engine: "Object Storage",
      ready: runtimeFlag(summary, "object_storage_ready"),
      healthyDetails: "Pictures, sound and films are being saved.",
      degradedDetails: "It is switched on but not ready.",
      disabledDetails: "Switched off in the settings file.",
      lastWrite,
    }),
    adapterCard({
      id: "jaeger",
      name: serviceName("jaeger"),
      engine: "Jaeger",
      ready: runtimeFlag(summary, "jaeger_ready"),
      healthyDetails: "It records how long each step takes.",
      degradedDetails: "It does not answer.",
      disabledDetails: "Switched off in the settings file.",
      lastWrite,
    }),
  ];
}
