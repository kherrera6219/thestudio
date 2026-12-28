# Supporting Modules Reference

Document number: TS-4.03
Document version: 2.16
Last updated: 2026-12-28
Status: Canonical
Audience: Developers and maintainers

The orchestrator modules outside the studio layer and storage. The studio layer is in
[ARCHITECTURE.md](ARCHITECTURE.md#the-studio-domain-layer) and storage in
[STORAGE_LAYER.md](STORAGE_LAYER.md). Paths are under
`services/orchestrator/orchestrator/`.

## `migrations.py` and `migrations/`

Plain SQL migrations, `V001_…sql` to `V030_…sql`, applied in version order at startup by
`apply_migrations(settings, connect=…, copy_first=…)` (called from `database_setup.ensure_db_schema`):

1. Connect straight to PostgreSQL (`MIGRATION_POSTGRES_URL`), not through PgBouncer.
2. Take advisory lock `12345678` so concurrent boots wait for each other.
3. Refuse to start if an applied script's checksum has changed, or if the database has a
   version above the newest one shipped (it was made by a newer theStudio).
4. If the database already has versions and some are new, back it up
   (`copy_first`, which is `studio_backup.before_update`). Without that backup nothing is changed.
5. Apply each new script and record its checksum in one transaction. A script may not hold
   statements that cannot run in a transaction, such as `CREATE INDEX CONCURRENTLY`.

To add one: create the next `V0NN_description.sql`. Never edit an applied file.

## `shared_runtime/http_pool.py`: connections that are used again

`shared(name)` gives the transport of a named pool, one per event loop: `studio` and `files` in the
gateway, `render-worker`, `protocol-bus`, `writing-models`, `gemini-media`, `xai-video`, `seedance-video`
and `sound-effects` in the orchestrator. Each call still has an `httpx.AsyncClient` of its own around it,
with its own time limits, headers and cookies, so nothing leaks from one call to the next. A
connection rests for at most 4 seconds, because our servers close theirs after 5.

A kept connection can be closed just as a request goes out. A GET or HEAD is then sent once more. For
everything else the caller gets `ConnectionWasClosed`: the request may have arrived, so whether to
repeat it is for the spend rules to decide, never for the pool.

`shared_runtime/trace_export.py` sends traces when a collector is there and drops them quietly when not.

## `auth.py` and `routes/_deps.py`

`require_roles(settings, allowed_roles)` builds a FastAPI dependency from the role map
`Settings.api_key_roles`. It reads `X-API-Key` (401 if missing or unknown, compared in
constant time), checks the roles (403 if none match) and returns an `AuthContext`.
`routes/_deps.py` exports `READ_AUTH_DEP` (`read`), `MUTATION_AUTH_DEP` (`mutate`, `admin`,
`worker`) and `INTERNAL_AUTH_DEP` (`internal`). It also sets whose request it is
(`storage_audit.current_actor`): the key itself, or the caller that the gateway names in
`x-studio-actor` and `x-studio-key-id`. Those headers count only next to the internal service
key. Names and fingerprints of keys: `shared_runtime/audit_identity.py`. Rate limiting is done at the gateway.

## `agent_registry.py`, `agent_personas.py`, `agent_integrations.py`

- `agent_registry.py`: the `AgentDefinition` type, `active_roster()` and `find_agent()`, both
  backed by `studio/roster.py`.
- `agent_personas.py`: each role's persona and system prompt, built from `studio/personas.py`,
  and the profile on the Agents page, which adds the role's `studio/project_guidance.py` lines.
- `agent_integrations.py`: the snapshot behind `/v1/operations/agent-integrations`: each
  role's text model (by tier), provider and model counts, protocol lanes and persona.

## `job_keeper.py`, `job_fence.py`, `job_stop.py`, `work_pools.py`

- `job_keeper.py`: `JobKeeper` claims, renews and ends the jobs of this process, closes those of
  a process that is gone, and lets running work end on SIGTERM. See
  [ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md#lifespan).
- `job_fence.py`: `current_job`, the job the running code belongs to, and the check that it is
  still held.
- `job_stop.py`: what a person's stop means to the running code. `check()` goes before anything
  new starts, `pause()` replaces a long `asyncio.sleep`, `unless_stopped()` wraps work that a
  stop cancels at once, and `all_done()` replaces `asyncio.gather`, so nothing runs on alone.
  `StopRequested` is a `BaseException`: `except Exception` cannot mistake it for a failure.
- `work_pools.py`: the threads for database calls, media files and maintenance.

## `boot.py`, `readiness.py`, `alerts.py`

- `boot.py`: logging, the check of all settings, and `SETTINGS`, once per process.
- `readiness.py`: `app.state`, whether the stores answer, and the 503 while the database is away.
- `alerts.py`: the operational alerts from what is wrong right now, and what a person has seen.

## `heartbeat_service.py`

The heartbeat loop and per-role state and workload. See
[ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md#heartbeats-and-workload).

## `llm_delegation/`, `llm_safety.py`, `llm_pricing.py`

Text model calls: provider routing, retries, circuit breaking, PII redaction, the outbound
safety check (`llm_safety.py`) and the price list (`llm_pricing.py`). What each call cost is
kept in the production's spend records and the `factory_llm_*` metrics. See
[LLM_DELEGATION.md](LLM_DELEGATION.md).

## `prompt_registry.py` and `prompt_assets/`

Versioned prompt assets, if any are added (theStudio ships none), loaded at startup and listed at `/internal/prompt-registry`. See
[PROMPT_REGISTRY_AND_ASSETS.md](PROMPT_REGISTRY_AND_ASSETS.md).

## `object_store.py`

S3 client for media and evidence: put and get with content digests, path-style URLs for
SeaweedFS, a bucket with Object Lock where the store supports it, and
`object_lock_ready()` for health. See [OBJECT_STORE_MIGRATION.md](OBJECT_STORE_MIGRATION.md).

## `protocol.py`, `protocol_bus_producer.py`, `protocol_bus_consumer.py`, `protocol_bus_emissions.py`

Validation of event envelopes against `schemas/event.envelope.schema.json`, posting
typed messages to the protocol bus, the consumer that tails lanes for the orchestrator, and
the mark on a message that is only a report. See
[PROTOCOL_ENVELOPES.md](PROTOCOL_ENVELOPES.md).

## `storage_knowledge.py` and `studio_context.py`

The film playbooks in PostgreSQL (`publish`, `search`), and the step that puts the status
sheet and matching guides ahead of a role's prompt. See
[KNOWLEDGE_LAKE_AND_EMBEDDINGS.md](KNOWLEDGE_LAKE_AND_EMBEDDINGS.md).

## `studio_backup.py`, `backup_database.py`, `backup_files.py`

`backup_database.py` copies the tables out and in, `backup_files.py` holds the shared media pool.
Behind `/internal/maintenance/backup`, `/backups` and `/restore`, and the console's
**Settings → Backups**. A backup (format 2) is a folder with a manifest and one file per table;
its media files are in `media-pool`, stored once under their SHA-256 and shared by all backups.
Format 1, with the media inside the folder, still restores, and a backup without media is still
written that way. `prune` keeps 7 daily and 4 weekly scheduled backups and removes pool files that no
manifest names; it deletes the backup first and the files later, so a crash between leaves only
files too many. Restoring checks all of them, keeps the current
database as a backup of its own, adds missing media and replaces the rows in one
transaction. A backup from an older version can be restored, one from a newer version is
refused. API keys are not part of a backup.

`before_update` makes a backup of the database alone (`studio-before-update-…`) when an
update is about to change it. While an update keeps failing and the data has not changed,
the first one is used again. Restoring a backup without media leaves all media in place.

A restore gives no money back. Rows of `studio_spend_reservations` that the backup lacks are
kept; for a row in both, the closed state wins, and of two closed ones the one that counts
for more. What was settled since is added to the restored productions' totals. A row whose
production is not in the backup keeps its id and title in `production_ref` and
`production_title`.

## `studio_maintenance.py`, `studio_restore_test.py`

`studio_maintenance.loop` looks every 30 seconds whether a task is due: daily backup, weekly restore
test, emptying the trash, pruning audit tables, cleaning up finished films (off until a person
switches it on). It begins `STUDIO_UPKEEP_DELAY_SECONDS` after a start, one task at a time in the
low-priority `work_pools.upkeep`, and never while a job runs. `overview` is what Settings shows.

`studio_restore_test.run` loads a backup with the restore's own code into a database of its own
name, checks it and drops it. Databases left over from a crash are dropped by the next test.

The second copy is the desktop app's: `apps/mission-control/electron/backup-mirror.ts`.

## `studio_health.py`

The orchestrator's items for the Health page. It measures nothing itself: services come from the
checks behind `/readyz`, backups from the upkeep's record and the backup folder, work from
`storage_jobs.needing_attention`, spending from `storage_spend.near_caps`. Each part has 3 seconds and
fails alone, as "can't be checked". The gateway (`api_gateway/studio_health.py`) adds itself and the
errors, and answers alone while the orchestrator is away.

## `own_calls.py`

`calling` gives the headers for a call to one of the studio's own services: its key, the trace and
the reference number. Calls to AI providers never use it.

## `system_maintenance.py`

`diagnostic_report` behind `/internal/maintenance/diagnostics` (and the console's
**Settings → Support file**): the state of the database and of the model providers, and how each
setting is set. A value is told only when the studio defines the possible ones
(`config.for_support`); of anything a person typed it only says that it is set.

## `orchestrator_metrics.py`, `data_plane_metrics.py`, `tracing.py`

Prometheus metrics (`studio_production_*`, request metrics, data-plane adapter metrics) and
OpenTelemetry setup. See [METRICS_SOURCE_MODULES.md](METRICS_SOURCE_MODULES.md) and
[TRACING.md](TRACING.md).

## `shared_runtime/`

Shared by the Python services: `agent_auth.py` and `agent_keys.py` (per-role service keys),
`crypto_keystore.py` and `crypto_signing.py` (signing keys), `errors.py` (`FactoryError`
and severities), `logging_config.py`, `pii_guard.py`, `prompt_guard.py`, `protocol.py`,
`atomic_io.py` and `trace_context.py` (carries trace ids inside bus messages).

Finding things again: `reference.py` holds the reference number of the request or job,
`recent_errors.py` counts errors and keeps their numbers but never their text, and
`health_items.py` has the words of the Health page.

Settings: `settings_catalog.py` defines every one, `config.py` reads and checks them,
`environments.py` names the four places the studio runs, `flags.py` lists the temporary switches
and `settings_report.py` makes what Settings shows. See
[SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md), whose tables
`scripts/generate_settings_docs.py` writes.
