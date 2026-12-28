/**
 * The plain names of the studio's services, the same on every screen and in Windows. In the
 * order they start: every service of deploy/docker-compose.yaml.
 */
export const SERVICE_LABELS: Record<string, string> = {
  postgres: "The database",
  pgbouncer: "The database's doorkeeper",
  redis: "The live-update store",
  "object-store": "The media store",
  "protocol-bus-mcp": "The crew's message bus",
  "render-worker": "The film renderer",
  orchestrator: "The studio service",
  "api-gateway": "The gateway",
  "mission-control": "The console",
  dashboard: "The status page",
  jaeger: "The tracing service",
};
