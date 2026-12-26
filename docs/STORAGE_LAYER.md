# Storage Layer Reference

Document number: TS-4.02
Document version: 2.5
Last updated: 2026-12-26
Status: Canonical
Audience: Developers and maintainers

How the orchestrator stores productions, media records, spend and heartbeats in
PostgreSQL. Media bytes live in the object store; this layer stores their URIs and
digests.

## Modules

| Module | Holds |
|---|---|
| `storage_core.py` | Connections, the pool, schema migration, JSON and time helpers, database diagnostics |
| `storage_productions.py` | Productions, scenes, shots, takes and assets; brief lock, script outcome, estimate approval, purges |
| `storage_changes.py` | Writes the changes a client agreed to after a screening, in one transaction |
| `storage_spend.py` | Spend reservations for media and text calls, the monthly cap, settlement and the spend summary |
| `storage_benchmark.py` | Writing benchmark runs |
| `storage_agents.py` | Role heartbeats, agent action events and audit-table pruning |
| `storage.py` | Re-exports `storage_core` and the heartbeat functions for older imports |

All functions are synchronous (psycopg 3); async code calls them with
`asyncio.to_thread`.

## `storage_core.py`

- **Pool:** `init_connection_pool(settings)` opens a `psycopg_pool.ConnectionPool` on
  `POSTGRES_URL` (normally PgBouncer) sized by `DB_POOL_MIN_SIZE` and `DB_POOL_MAX_SIZE`,
  with server-side prepared statements off (PgBouncer transaction pooling cannot keep
  them). `get_connection()` borrows a connection. Each one is asked `SELECT 1` first (one round
  trip, 2 s limit: `check_answers`), so a dead one is replaced and never handed out. A
  request waits 5 s at most for a connection, then gets a 503.
- **Migrations:** `ensure_db_schema(settings)` applies `migrations/V*.sql` in order over a
  direct connection on `MIGRATION_POSTGRES_URL`, under a session advisory lock, so two
  orchestrators cannot migrate at once. Each script and its version row are one transaction.
  Existing data is backed up first, and data from a newer version is refused. Add a migration as the next `V0NN_name.sql`; never
  edit an applied one.
- **Helpers:** `factory_json_dumps` (JSON with datetimes and decimals), `_json_to_dict`,
  `_json_to_list`, `_to_iso`. `get_database_diagnostics` feeds the Databases page.

## Tables

| Table | Migration | Key columns |
|---|---|---|
| `productions` | V015 | `production_id`, `title`, `tier`, `status`, `target_runtime_s`, `brief_json`, `brief_locked_at`, `cost_estimate_usd`, `cost_cap_usd`, `cost_actual_usd`, `metadata_json` |
| `production_scenes` | V015 | `scene_id`, `production_id`, `ordinal`, `title`, `summary`, `metadata_json` (chapter, act) |
| `production_shots` | V015 | `shot_id`, `scene_id`, `ordinal`, `description`, `duration_s`, `style`, `location`, `camera`, `dialogue`, `characters_json`, `status`, `selected_take_id`, `metadata_json` (narration, references) |
| `production_takes` | V015 | `take_id`, `shot_id`, `take_number`, `asset_id`, `provider`, `model`, `prompt`, `status`, `score`, `review_notes`, `cost_usd` |
| `production_assets` | V015 | `asset_id`, `shot_id`, `kind` (image, video, voice, music, sfx, caption, master), `role`, `uri`, `content_digest`, `mime_type`, `duration_s`, `width`, `height`, `provider`, `model`, `cost_usd`, `metadata_json` |
| `studio_spend_reservations` | V016, V019, V020, V021 | `reservation_id`, `production_id` (empty for work outside a production, and once the production is deleted), `production_ref` and `production_title` (who it was for, set by triggers), `purpose`, `amount_usd`, `actual_usd`, `status`, `period` (month), `settled_at`, `submitted_at` (sent to the provider; empty for text calls), `provider`, `provider_job_id` |
| `studio_benchmark_runs` | V017 | `run_id`, `label`, `average_score`, `results_json`, `models_json` |
| `knowledge_packs`, `knowledge_revisions`, `knowledge_documents` | V018 | The film playbooks: the active revision per pack, each published revision, and its documents with scopes (`roles`, `content_types`, `visual_styles`, `tiers`) and a full-text `search` column. Written by `storage_knowledge.py` |
| Agent heartbeats, action events, LLM usage and cost ledger, audit tables | V001–V014 | Carried over from theFactory and still used |
| Mission, pod, logic node, review approval and project tables | V001–V012 | theFactory's; unused and left in place (no drop migration) |

## `storage_productions.py`

- `create_production`, `get_production`, `list_productions`, `update_production`.
- `production_progress` reads the facts for the status sheet (shots, references, assets).
- Every change that depends on the current row takes `SELECT … FOR UPDATE` on the
  production first (`_lock_production_row`), so status moves and charges are serialized.
- Status moves are checked against `PRODUCTION_TRANSITIONS`
  (`studio/production_records.py`). `delivered` also needs the approving review in the
  same write (`check_delivery`).
- Records only the studio writes are listed in `RESERVED_METADATA_KEYS`; the edit and create
  routes refuse them. Add any new `update_production(metadata=...)` key there.
- `lock_production_brief` stores the brief, estimate and cap and moves to `brief_locked`;
  `record_script_outcome` stores the script result and the shot-list estimate;
  `approve_estimate` raises the cap after the shot-list hold, or while a shoot is stopped
  at it.
- `replace_shot_plan` only works before generation (`PLAN_EDITABLE_STATUSES`).
- `record_asset` and `record_take` charge the production in the same transaction
  (`_charge`, `_charge_reserved`), and refuse a charge over the cap.
- `mark_asset_purged` swaps a deleted file's URI for `purged://…` and keeps the row.
- `list_reference_assets` serves reference search across productions and series.

## `storage_spend.py`

- `reserve(settings, production_id, amount_usd, purpose=...)` locks the production row, sums what is
  settled and reserved this month (`_month_committed`) and refuses with `SpendRefused`
  (`scope` = `production` or `monthly`) if the job would cross either cap.
- `mark_submitted` commits the time and provider just before a paid order goes out, and
  `save_provider_job` adds the provider's id for it.
- `settle_in_transaction` settles a reservation with the actual cost alongside the asset
  write; `settle_without_asset` charges a job that was sent and left no asset, `release` is
  for jobs that cost nothing; `settle_interrupted` closes reservations left by a crash or
  restart at the reserved amount. Async callers go through `spend_settling.finish`, which
  completes the write even when the task is cancelled.
- `monthly_cap()` reads `STUDIO_MONTHLY_CAP_USD` (a value that is not an amount stops spending); `spend_summary` feeds `/v1/studio/spend`.

## `storage_agents.py`

`upsert_agent_heartbeat`, `get_agent_heartbeat`, `list_agent_heartbeats`,
`insert_agent_action_event` (content digest per event), `list_recent_agent_events` and
`prune_audit_tables` (`AUDIT_RETENTION_DAYS`, `make prune-audit`).

## Rules

- Keep every spend change and every status move inside a row-locked transaction.
- Never store provider keys in any column, including `metadata_json`.
- New tables get a new migration file and tests in `tests/services/`. Storage tests run on
  a real PostgreSQL (the fixture starts one with `initdb`, or set `STUDIO_PG_TEST_DSN`).

## Related

[SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md), [OBJECT_STORE_MIGRATION.md](OBJECT_STORE_MIGRATION.md),
[MODELS_AND_DOMAIN_SCHEMA.md](MODELS_AND_DOMAIN_SCHEMA.md).
