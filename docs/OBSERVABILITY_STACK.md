# Observability Stack

Document number: TS-5.03
Document version: 2.8
Last updated: 2027-01-01
Status: Canonical
Audience: Operators, maintainers, and SRE/DevOps reviewers

Metrics, alerts, traces and logs for theStudio. Every metric and alert named here exists
in the code or in `deploy/monitoring/`; the full metric list with source modules is in
[METRICS_SOURCE_MODULES.md](METRICS_SOURCE_MODULES.md).

## Components

| Component | Host port | Purpose |
|---|---|---|
| Prometheus | 9090 | Scrapes metrics, evaluates alert rules |
| Grafana | 3001 | Dashboards. Credentials come from `GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD`; there is no admin/admin default |
| Alertmanager | 9093 | Sends alerts to `PAGER_WEBHOOK_URL`; does not start without a real address |
| Loki and Promtail | 3101 | Container logs |
| Jaeger | 16786 | Traces. Optional: only with `COMPOSE_PROFILES=tracing` (part of the main stack, not the monitoring overlay; the port needs `docker-compose.ports.yaml`, which `make up` adds) |

```bash
make monitor-up                 # docker compose -f deploy/docker-compose.monitoring.yaml up -d
make monitor-down               # keeps data; make monitor-down-wipe deletes it
curl http://localhost:9090/-/ready
curl http://localhost:9093/-/ready
curl http://localhost:3001/api/health
```

Since 2027-01-01 the stack runs Prometheus 3.17, Grafana 13.4 and Promtail 3.6 (before: 2.53, 11.1
and 3.1). Copy the `prometheus_data` and `grafana_data` volumes before the first start if you may
want to go back: the older versions may not open what the new ones save.

The monitoring stack attaches to the app's Docker network `thestudio_hgr-network`. For the
desktop installer's stack (Compose project `thestudio-app`) change the external network
name in `deploy/docker-compose.monitoring.yaml` to `thestudio-app_hgr-network`.

## Metrics

Prometheus scrapes `api-gateway`, `orchestrator` and `protocol-bus-mcp` (see
`deploy/monitoring/prometheus/prometheus.yml`).

### Productions (`orchestrator:/metrics`)

| Metric | Type | Meaning |
|---|---|---|
| `studio_production_transitions_total{from_status,to_status}` | Counter | Status changes (draft, brief_locked, in_production, in_review, delivered, cancelled) |
| `studio_production_outcomes_total{outcome}` | Counter | Productions that ended `delivered` or `cancelled` |
| `studio_productions_active{status}` | Gauge | Productions in each open status |
| `studio_production_last_transition_timestamp` | Gauge | Unix time of the latest status change; feeds `ProductionStalled` |

### Text model calls (`orchestrator:/metrics`)

| Metric | Type | Meaning |
|---|---|---|
| `factory_llm_requests_total` | Counter | Calls by provider, model and result |
| `factory_llm_tokens_total` | Counter | Tokens in and out |
| `factory_llm_estimated_cost_usd_total` | Counter | Estimated text spend |
| `factory_llm_request_duration_seconds` | Histogram | Call latency |
| `llm_fallback_total` | Counter | Fallbacks to another provider or model |

The `factory_` prefix is left from theFactory. Media spend (video, image, voice, music,
sound) is not a metric; it is recorded per production in the spend tables and shown on the
console's cost meter.

### HTTP and services

| Metric | Source |
|---|---|
| `api_gateway_http_requests_total`, `api_gateway_http_request_duration_seconds` | api-gateway |
| `api_gateway_live_stream_connections_total`, `_events_total`, `_errors_total` | api-gateway SSE |
| `factory_auth_failures_total{reason,route_prefix}` | api-gateway |
| `orchestrator_http_requests_total`, `orchestrator_http_request_duration_seconds` | orchestrator |
| `orchestrator_dependency_ready{dependency}` (`database`, `redis`; 1 or 0) | orchestrator |
| `protocol_bus_mcp_http_requests_total`, `protocol_bus_mcp_messages_queued_total`, `_deduplicated_total`, `_replayed_total`, `protocol_bus_mcp_dlq_writes_total` | protocol-bus-mcp |

### Data plane (`orchestrator:/metrics`)

`orchestrator_optional_adapter_enabled`, `_ready`, `_object_lock_enabled`,
`_operations_total` and `_operation_latency_seconds`, labelled by `adapter`
(`object_storage`).

## Alert rules

All rules are in `deploy/monitoring/prometheus/rules/thestudio-alerts.yml`.

| Alert | Severity | Condition | Runbook |
|---|---|---|---|
| `ApiGatewayDown`, `OrchestratorDown` | critical | Scrape target down | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) |
| `StudioDependencyDown` | critical | The orchestrator got no answer from the database or Redis for 2 minutes (`orchestrator_dependency_ready`) | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md#the-database-or-redis-is-away) |
| `ProtocolBusMcpDown` | critical | Scrape target down | [protocol_bus_incident_runbook.md](runbooks/protocol_bus_incident_runbook.md) |
| `ApiGateway5xxRateHigh`, `Orchestrator5xxRateHigh` | high | 5xx rate elevated | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) |
| `ApiGatewayErrorBudgetBurnFast` / `Slow`, `OrchestratorErrorBudgetBurnFast` / `Slow` | critical / high | Error budget burning | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) |
| `ProductionStalled` | high | A production is in production or in review and nothing has changed status for 2 hours | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md#a-production-is-stuck) |
| `ProductionCancellationsHigh` | warning | More than 5 cancellations in an hour | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) |
| `ObjectStorageAdapterNotReady` | high | Not ready for 5 minutes | [optional_data_plane_incident_runbook.md](runbooks/optional_data_plane_incident_runbook.md) |
| `ObjectStorageOperationErrorRateHigh` | high | Error rate over 5% | [optional_data_plane_incident_runbook.md](runbooks/optional_data_plane_incident_runbook.md) |
| `ObjectStorageOperationLatencyP95High` | warning | p95 over 1.5 s | [optional_data_plane_incident_runbook.md](runbooks/optional_data_plane_incident_runbook.md) |

The 5xx and error budget alerts leave out the health checks (`/health`, `/livez`, `/readyz`,
`/metrics`), which answer 503 for as long as a store is away.

## Tracing

`api-gateway`, `orchestrator` and `dashboard` call `configure_tracing(app, service_name=…)`
and `protocol-bus-mcp` has its own `protocol_bus/tracing.py`. Spans go over OTLP to Jaeger
(`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://jaeger:4318/v1/traces`). The orchestrator's calls to
the render worker and the message bus have a span each, and the trace goes on in the bus. The render
worker itself is not traced. AI providers never get a trace header.
Jaeger is optional: start it with `COMPOSE_PROFILES=tracing`. Without it the traces are dropped, with
one line in the log. Open `http://localhost:16786`, pick a service and find the request by time or by the
`trace_id` in its log line. Details: [TRACING.md](TRACING.md).

## Logs

Promtail ships container logs to Loki; query them in Grafana under **Explore → Loki**.

```text
{container="orchestrator"} |= "<production_id>"
{container="render-worker"} |= "ERROR"
{container=~".+"} |= "k7f3-92qd-4m8x"
{container="api-gateway"} |= "HTTP 5"
{container="api-gateway"} |= "AUDIT request" |= "status=403"
```

Each line written while a request or a job is worked on carries its **reference number**, the one
that the console shows with an error: `request_id` with `LOG_FORMAT=json`, `[ref …]` at the end of the
line otherwise. The console's own server writes the same JSON for changes and errors. A job keeps
the number, so the lines after a restart have it too.

The gateway writes one `AUDIT request` line for every request, whatever `LOG_LEVEL` says:
`request_id`, `method`, `route` (the pattern, such as `/v1/productions/{production_id}`),
`status`, `duration_ms`, `actor`, `key_id`, `role`, `client` and `trace_id`. With
`LOG_FORMAT=json` it is an object with `"audit": true`. `client` is a keyed hash: the same address
gives the same value, and the address cannot be read from it. The orchestrator writes `AUDIT
activity log` with the number and hash of each entry of the activity log.

The desktop app also writes its own log to `%APPDATA%\theStudio Console\Logs\factory.log`.

## Dashboards

Grafana provisions every JSON file in
`deploy/monitoring/grafana/provisioning/dashboards/json/`. `thestudio-overview.json` shows request rate, p95 latency, media store
health and error budget burn. `production-lifecycle.json` shows productions by status and the
text model calls.

Weekly qualification writes `docs/evidence/dora_metrics_latest.json`, which promotion and
qualification gates read alongside the metrics above.

## Pager routing

Alertmanager sends every alert to `PAGER_WEBHOOK_URL`: `critical` and `high` ones are repeated every 3
hours, the rest every 12 (`deploy/monitoring/alertmanager/alertmanager.yml`). Before it starts,
`start.sh` checks the address. When it is missing, a placeholder, an example, or points at the
container itself, Alertmanager exits with code 78 and says why in its log. Otherwise the address is
written to `/tmp/pager-webhook-url`, which the receivers read with `url_file`, because
Alertmanager does not expand environment variables. The studio and the installed app do not use
Alertmanager and start without the setting.

```bash
docker compose -f deploy/docker-compose.monitoring.yaml logs alertmanager   # why it did not start
curl http://localhost:9093/api/v2/receivers
```

## Configuration files

| File | Purpose |
|---|---|
| `deploy/monitoring/prometheus/prometheus.yml` | Scrape targets |
| `deploy/monitoring/prometheus/rules/thestudio-alerts.yml` | Alert rules |
| `deploy/monitoring/alertmanager/alertmanager.yml` | Routing and receivers |
| `deploy/monitoring/alertmanager/start.sh` | Checks the address before the start |
| `deploy/monitoring/grafana/provisioning/datasources/datasources.yml` | Prometheus and Loki sources |
| `deploy/monitoring/grafana/provisioning/dashboards/` | Dashboard provisioning |

## Checklist after starting

- [ ] Prometheus and Alertmanager `/-/ready` return 200.
- [ ] Grafana loads at `http://localhost:3001` with the overview dashboard.
- [ ] `curl http://localhost:8200/metrics` and `curl http://localhost:8201/metrics` return metrics.
- [ ] `studio_productions_active` appears in Prometheus after one production exists.
- [ ] With `COMPOSE_PROFILES=tracing`: Jaeger lists `api-gateway`, `orchestrator` and `protocol-bus-mcp`.
- [ ] Alertmanager runs; if not, its log says what is wrong with `PAGER_WEBHOOK_URL`.
