# Metrics Source Modules Reference

Document number: TS-4.10
Document version: 2.1
Last updated: 2026-12-25
Status: Canonical
Audience: Developers, Operators

Every Prometheus metric theStudio defines, by the module that defines it. The tables were
generated from the source (an AST scan of every `Counter`, `Gauge` and `Histogram`
call), so names, types, labels and descriptions match the code. How the metrics are
scraped and alerted on is in [OBSERVABILITY_STACK.md](OBSERVABILITY_STACK.md).

The render worker and dashboard define no metrics of their own (the dashboard exposes the
client library's default process metrics). Media spend is not a metric: it is recorded
per production in the spend tables.

## `services/api-gateway/api_gateway/gateway_metrics.py`

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `api_gateway_http_requests_total` | Counter | `method`, `path`, `status_code` | Total HTTP requests served by api-gateway |
| `api_gateway_http_request_duration_seconds` | Histogram | `method`, `path` | HTTP request latency in seconds for api-gateway |
| `api_gateway_live_stream_connections_total` | Counter | (none) | Total SSE live-stream connections accepted by api-gateway |
| `api_gateway_live_stream_events_total` | Counter | `event_type` | Total events emitted by api-gateway live stream |
| `api_gateway_live_stream_errors_total` | Counter | `reason` | Total errors observed in api-gateway live stream |
| `factory_auth_failures_total` | Counter | `reason`, `route_prefix` | Authentication failures (`invalid_key`, `expired_token`, `insufficient_role`, `missing_auth`) |

## `services/orchestrator/orchestrator/data_plane_metrics.py`

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `orchestrator_optional_adapter_enabled` | Gauge | `adapter` | Whether an optional adapter is enabled in orchestrator settings (1=true, 0=false) |
| `orchestrator_optional_adapter_ready` | Gauge | `adapter` | Whether an optional adapter is currently ready (1=true, 0=false) |
| `orchestrator_optional_adapter_operations_total` | Counter | `adapter`, `operation`, `status` | Total optional adapter operations by operation and result |
| `orchestrator_optional_adapter_operation_latency_seconds` | Histogram | `adapter`, `operation` | Latency of optional adapter operations |
| `orchestrator_optional_adapter_mirror_writes_total` | Counter | `adapter`, `artifact`, `status` | Total mirror writes to optional adapters by artifact and result |
| `orchestrator_optional_adapter_mirror_write_latency_seconds` | Histogram | `adapter`, `artifact` | Latency of mirror writes to optional adapters |
| `object_storage_legal_hold_fallback_total` | Counter | (none) | Times a legal-hold write could not apply Object Lock because the bucket does not support it (the write is refused rather than written unprotected) |
| `orchestrator_optional_adapter_object_lock_enabled` | Gauge | `adapter` | Whether the adapter's bucket was created with Object Lock enabled (1=true, 0=false). 0 while legal holds are required means every failed-audit artifact is being refused |

## `services/orchestrator/orchestrator/llm_delegation/metrics.py`

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `factory_llm_requests_total` | Counter | `provider`, `model`, `agent_id`, `status` | Total LLM API requests |
| `factory_llm_request_duration_seconds` | Histogram | `provider`, `model` | LLM API request duration |
| `factory_llm_tokens_total` | Counter | `provider`, `model`, `token_type` | Total LLM tokens used |
| `factory_llm_estimated_cost_usd_total` | Counter | `provider`, `model` | Estimated total LLM cost in USD |

## `services/orchestrator/orchestrator/orchestrator_metrics.py`

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `orchestrator_http_requests_total` | Counter | `method`, `path`, `status_code` | Total HTTP requests served by orchestrator |
| `orchestrator_http_request_duration_seconds` | Histogram | `method`, `path` | HTTP request latency in seconds for orchestrator |
| `llm_fallback_total` | Counter | `agent_id`, `reason` | Count of silent LLM fallbacks |
| `studio_production_transitions_total` | Counter | `from_status`, `to_status` | Total production status changes |
| `studio_production_outcomes_total` | Counter | `outcome` | Productions that reached a final status |
| `studio_productions_active` | Gauge | `status` | Open productions by status |
| `studio_production_last_transition_timestamp` | Gauge | (none) | Unix timestamp of the most recent production status change |

## `services/protocol-bus-mcp/protocol_bus/mcp_server.py`

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `protocol_bus_mcp_http_requests_total` | Counter | `method`, `path`, `status_code` | Total HTTP requests served by protocol-bus MCP |
| `protocol_bus_mcp_http_request_duration_seconds` | Histogram | `method`, `path` | HTTP request latency in seconds for protocol-bus MCP |
| `protocol_bus_mcp_messages_queued_total` | Counter | `protocol` | Total protocol messages queued by MCP |
| `protocol_bus_mcp_dlq_writes_total` | Counter | `protocol` | Total dead-letter writes by MCP |
| `protocol_bus_mcp_messages_deduplicated_total` | Counter | `protocol` | Total duplicate messages rejected by MCP |
| `protocol_bus_mcp_messages_replayed_total` | Counter | `protocol` | Total replayed messages rejected by MCP |

## Notes

- Production metrics are recorded when a production changes status; recording never
  raises, so a metrics failure cannot break a production.
- `studio_production_last_transition_timestamp` feeds the `ProductionStalled` alert and
  `studio_production_outcomes_total{outcome="cancelled"}` feeds
  `ProductionCancellationsHigh`.
- The `factory_` prefix on the LLM and auth metrics is left from theFactory. Renaming
  them would break existing dashboards and alert history, so it is listed as a follow-up
  in [CURRENT_TODO.md](CURRENT_TODO.md) rather than done here.
- `llm_fallback_total` is defined but no studio code increments it.
