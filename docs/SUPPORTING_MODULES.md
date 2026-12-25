# Supporting Modules Reference

Document number: TS-4.03
Document version: 2.5
Last updated: 2026-12-25
Status: Canonical
Audience: Developers and maintainers

The orchestrator modules outside the studio layer and storage. The studio layer is in
[ARCHITECTURE.md](ARCHITECTURE.md#the-studio-domain-layer) and storage in
[STORAGE_LAYER.md](STORAGE_LAYER.md). Paths are under
`services/orchestrator/orchestrator/`.

## `migrations.py` and `migrations/`

Plain SQL migrations, `V001_…sql` to `V019_…sql`, applied in version order at startup by
`apply_migrations(settings, connect=…)` (called from `storage_core.ensure_db_schema`):

1. Connect straight to PostgreSQL (`MIGRATION_POSTGRES_URL`), not through PgBouncer.
2. Take advisory lock `12345678` so concurrent boots wait for each other.
3. Apply each script not yet in `schema_migrations`, recording its checksum.
4. Refuse to start if an applied script's checksum has changed.

To add one: create the next `V0NN_description.sql`. Never edit an applied file.

## `auth.py` and `routes/_deps.py`

`require_roles(settings, allowed_roles)` builds a FastAPI dependency from the role map
`Settings.api_key_roles`. It reads `X-API-Key` (401 if missing or unknown, compared in
constant time), checks the roles (403 if none match) and returns an `AuthContext`.
`routes/_deps.py` exports `READ_AUTH_DEP` (`read`), `MUTATION_AUTH_DEP` (`mutate`, `admin`,
`worker`) and `INTERNAL_AUTH_DEP` (`internal`). Rate limiting is done at the gateway.

## `agent_registry.py`, `agent_personas.py`, `agent_integrations.py`

- `agent_registry.py`: the `AgentDefinition` type, `active_roster()` and `find_agent()`, both
  backed by `studio/roster.py`.
- `agent_personas.py`: each role's persona and system prompt, built from `studio/personas.py`,
  and the profile on the Agents page, which adds the role's `studio/project_guidance.py` lines.
- `agent_integrations.py`: the snapshot behind `/v1/operations/agent-integrations`: each
  role's text model (by tier), provider and model counts, protocol lanes and persona.

## `heartbeat_service.py`

The heartbeat loop and per-role state and workload. See
[ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md#heartbeats-and-workload).

## `llm_delegation/`, `llm_safety.py`, `llm_cost_ledger.py`, `broker_throttle.py`

Text model calls: provider routing, retries, circuit breaking, PII redaction and the
outbound safety check (`llm_safety.py`), token and cost recording in `llm_usage_events`
(`llm_cost_ledger.py`), and the `rho` lane throttle that backs off concurrency after
provider `429` bursts (`broker_throttle.py`). See [LLM_DELEGATION.md](LLM_DELEGATION.md).

## `prompt_registry.py` and `prompt_assets/`

Versioned prompt assets, if any are added (theStudio ships none), loaded at startup and listed at `/internal/prompt-registry`. See
[PROMPT_REGISTRY_AND_ASSETS.md](PROMPT_REGISTRY_AND_ASSETS.md).

## `object_store.py`

S3 client for media and evidence: put and get with content digests, path-style URLs for
SeaweedFS, Object Lock retention and legal hold where the bucket supports it, and
`object_lock_ready()` for health. See [OBJECT_STORE_MIGRATION.md](OBJECT_STORE_MIGRATION.md).

## `protocol.py`, `protocol_bus_producer.py`, `protocol_bus_consumer.py`, `protocol_bus_emissions.py`

Envelope building and validation against `schemas/event.envelope.schema.json`, posting
typed messages to the protocol bus, the consumer that tails lanes for the orchestrator, and
the markers that tell telemetry emissions apart from load-bearing messages. See
[PROTOCOL_ENVELOPES.md](PROTOCOL_ENVELOPES.md).

## `storage_knowledge.py` and `studio_context.py`

The film playbooks in PostgreSQL (`publish`, `search`), and the step that puts the status
sheet and matching guides ahead of a role's prompt. See
[KNOWLEDGE_LAKE_AND_EMBEDDINGS.md](KNOWLEDGE_LAKE_AND_EMBEDDINGS.md).

## `qdrant_store.py`, `neo4j_store.py`, `knowledge_embeddings.py`

Clients for Qdrant, Neo4j and embedding providers. They back the readiness checks; studio
code does not write to these stores yet. See
[KNOWLEDGE_LAKE_AND_EMBEDDINGS.md](KNOWLEDGE_LAKE_AND_EMBEDDINGS.md).

## `studio_backup.py`

Behind `/internal/maintenance/backup`, `/backups` and `/restore`, and the console's
**Settings → Backups**. A backup is a folder with a manifest, one file per table and every
stored media file, each with its SHA-256. Restoring checks all of them, keeps the current
database as a backup of its own, adds missing media and replaces the rows in one
transaction. A backup from an older version can be restored, one from a newer version is
refused. API keys are not part of a backup.

## `system_maintenance.py`

`diagnostic_report` behind `/internal/maintenance/diagnostics` (and the console's
**Settings → Maintenance**, which saves it as a file): settings without secrets, the state
of the database and of the model providers.

## `orchestrator_metrics.py`, `data_plane_metrics.py`, `tracing.py`

Prometheus metrics (`studio_production_*`, request metrics, data-plane adapter metrics) and
OpenTelemetry setup. See [METRICS_SOURCE_MODULES.md](METRICS_SOURCE_MODULES.md) and
[TRACING.md](TRACING.md).

## `shared_runtime/`

Shared by the Python services: `agent_auth.py` and `agent_keys.py` (per-role service keys),
`crypto_keystore.py` and `crypto_signing.py` (signing keys), `errors.py` (`FactoryError`
and severities), `logging_config.py`, `pii_guard.py`, `prompt_guard.py`, `protocol.py`,
`atomic_io.py`. `mission_types.py` and `thefactory_common/` are theFactory leftovers.
