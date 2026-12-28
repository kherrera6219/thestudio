# Storage Layer Reference

Document number: TS-4.02
Document version: 2.11
Last updated: 2026-12-26
Status: Canonical
Audience: Developers and maintainers

How the orchestrator stores productions, media records, spend and heartbeats in
PostgreSQL. Media bytes live in the object store; this layer stores their URIs and
digests.

## Modules

| Module | Holds |
|---|---|
| `storage_core.py` | Connections, the pool, JSON and time helpers, database diagnostics |
| `database_setup.py` | Makes the database ready at a start: the copy, the migrations, the account's rights. It stands above storage, because it makes a backup |
| `database_access.py` | The studio's limited database account: makes it and sets its rights at every start |
| `storage_productions.py` | Productions: brief lock, script outcome, estimate approval, progress |
| `storage_shots.py` | The plan: scenes and shots |
| `storage_takes.py` | Takes, and which one is chosen |
| `storage_assets.py` | Stored files: recording, purging, reference search |
| `storage_rows.py` | What those four share: columns, rows to records, locks, charging a production |
| `storage_paging.py` | The place in a list (`cursor`) from which the next page goes on |
| `studio_deletion.py` | The trash, deleting for good, the files that follow, and what a restore may not bring back |
| `studio_files.py` | Which production a stored file belongs to, and the locks around using another one's file |
| `studio_export.py` | One production as a zip, made while it is sent |
| `storage_changes.py` | Writes the changes a client agreed to after a screening, in one transaction |
| `storage_spend.py` | Spend reservations for media and text calls, the monthly cap, settlement and the spend summary |
| `storage_jobs.py` | Which work is running: claims, leases, stop requests and closing the jobs of a process that is gone |
| `storage_job_views.py` | Reads about jobs: what runs, how runs ended, what needs attention |
| `storage_audit.py` | The activity log: one entry per decision, the check of the whole log, the signed export |
| `storage_benchmark.py` | Writing benchmark runs |
| `storage_backlog.py` | How many productions have each status, and which may wait for a person: counted by the database, for the pages that ask every few seconds |
| `storage_agents.py` | Role heartbeats, runtime events and audit-table pruning |
| `storage.py` | Re-exports `storage_core` and the heartbeat functions for older imports |

All functions are synchronous (psycopg 3); async code calls them with
`asyncio.to_thread`, which has 20 threads of its own. Work on media files runs in
`work_pools.media` (8 threads) and backups in `work_pools.maintenance` (2), so they never use
up the threads the database calls need.

## `storage_core.py`

- **Pool:** `init_connection_pool(settings)` opens a `psycopg_pool.ConnectionPool` on
  `POSTGRES_URL` (normally PgBouncer) sized by `DB_POOL_MIN_SIZE` and `DB_POOL_MAX_SIZE`,
  with server-side prepared statements off (PgBouncer transaction pooling cannot keep
  them). `get_connection()` borrows a connection. Each one is asked `SELECT 1` first (one round
  trip, 2 s limit: `check_answers`), so a dead one is replaced and never handed out. A
  request waits 5 s at most for a connection, then gets a 503.
- **Migrations:** `database_setup.ensure_db_schema(settings)` applies `migrations/V*.sql` in order over a
  direct connection on `MIGRATION_POSTGRES_URL`, under a session advisory lock, so two
  orchestrators cannot migrate at once. Each script and its version row are one transaction.
  Existing data is backed up first, and data from a newer version is refused. Add a migration as the next `V0NN_name.sql`; never
  edit an applied one.
- **Owner:** `db_connect` and `owner_transaction` use the database's owner
  (`MIGRATION_POSTGRES_URL`): for migrations, backups, restores and audit retention only.
- **Helpers:** `factory_json_dumps` (JSON with datetimes and decimals), `_json_to_dict`,
  `_json_to_list`, `_to_iso`. `get_database_diagnostics` feeds the Databases page.

## `database_access.py`

The pool works as a limited account (`studio_app`). After the migrations, on every start,
`apply` runs as the owner in one transaction. It makes the account if it is missing (also in a
database from an older version), gives it the password from `POSTGRES_URL`, and sets its rights:

| Tables | The studio may |
|---|---|
| All others, also those of later versions | Read, add, change and delete rows |
| Audit tables (`APPEND_ONLY`: `agent_action_events`, `llm_usage_events`, `studio_audit` and others) | Read and add rows |
| `studio_spend_reservations` | Read and add rows, and change what is known later (status, actual cost). Not the amount, month, production or job, and never delete |
| Tables whose deleted rows would take audit rows along (`missions`) | Everything but delete |
| `schema_migrations` | Read |

There is no DDL, no `TRUNCATE`, no temporary table and no way to become the owner: memberships,
role attributes and ownership that the account should not have are removed, and functions with
the owner's rights (`prune_audit_tables`) are the owner's to call and have a fixed search path.
If something still gives it more, the studio does not start and says what.

With one account in both addresses, as in a simple developer setup, everything works as before
and one warning is logged. The orchestrator process itself knows both addresses, so this protects
against a flawed query, not against someone who controls that process.

## Tables

| Table | Migration | Key columns |
|---|---|---|
| `productions` | V015 | `production_id`, `title`, `tier`, `status`, `target_runtime_s`, `brief_json`, `brief_locked_at`, `cost_estimate_usd`, `cost_cap_usd`, `cost_actual_usd`, `metadata_json` |
| `production_scenes` | V015 | `scene_id`, `production_id`, `ordinal`, `title`, `summary`, `metadata_json` (chapter, act) |
| `production_shots` | V015 | `shot_id`, `scene_id`, `ordinal`, `description`, `duration_s`, `style`, `location`, `camera`, `dialogue`, `characters_json`, `status`, `selected_take_id`, `metadata_json` (narration, references) |
| `production_takes` | V015 | `take_id`, `shot_id`, `take_number`, `asset_id`, `provider`, `model`, `prompt`, `status`, `score`, `review_notes`, `cost_usd` |
| `production_assets` | V015 | `asset_id`, `shot_id`, `kind` (image, video, voice, music, sfx, caption, master), `role`, `uri`, `content_digest`, `mime_type`, `duration_s`, `width`, `height`, `provider`, `model`, `cost_usd`, `metadata_json` |
| `studio_spend_reservations` | V016, V019, V020, V021, V022 | `reservation_id`, `production_id` (empty for work outside a production, and once the production is deleted), `production_ref` and `production_title` (who it was for, set by triggers), `purpose`, `amount_usd`, `actual_usd`, `status`, `period` (month), `settled_at`, `submitted_at` (sent to the provider; empty for text calls), `provider`, `provider_job_id`, `job_id` (the job that made it), `submission_tracked` (an empty `submitted_at` proves that nothing was sent) |
| `studio_jobs` | V022, V023, V029 | `job_id`, `production_id` (empty for a backup or restore), `kind`, `status` (`running`, `finished`, `failed`, `interrupted`, `stopped`), `owner`, `token`, `lease_until`, `stop_requested_at`, `stop_now`, `stop_requested_by`, `stop_open_orders` (what was out at a provider when it was stopped), `step`, `roles_json`, `request_json` (never keys), `request_id` (the reference number of the request that started it; empty for jobs from before V029), `result_json`, `error`, `started_at`, `finished_at`. Unique indexes allow one running job per production and one running backup or restore |
| `studio_audit` | V025 | `seq`, `at`, `actor` and `key_id` (which key, never a person), `action`, `production_id` (no foreign key: the log outlives the production), `detail`, `prev_hash`, `hash`. Triggers refuse `UPDATE`, `DELETE` and `TRUNCATE` |
| `studio_audit_head` | V025 | One row: `seq` and `hash` of the newest entry, `seal_id` and `seal`. It only moves forward |
| `studio_deleted_productions` | V026 | The tombstone of a production deleted for good: `production_id`, `deleted_at`, `files_done_at` (empty until its files are gone). No title, no content |
| `studio_upkeep` | V027 | One row per task of the upkeep: `task`, `enabled`, `options_json`, `last_started_at`, `last_ok_at`, `last_error`, `failed_at`, `failures`, `next_try_at`, `result_json`. A restore leaves it alone |
| `studio_idempotency` | V028 | One row per `Idempotency-Key`, operation and API key: a fingerprint of the request (never its content), a lease while it runs, whether money may have been spent, and the answer (at most 1 MiB). Rows go after 24 hours with the upkeep, and with their production when it is deleted for good. A restore leaves the table alone |
| `studio_benchmark_runs` | V017 | `run_id`, `label`, `average_score`, `results_json`, `models_json` |
| `knowledge_packs`, `knowledge_revisions`, `knowledge_documents` | V018 | The film playbooks: the active revision per pack, each published revision, and its documents with scopes (`roles`, `content_types`, `visual_styles`, `tiers`) and a full-text `search` column. Written by `storage_knowledge.py` |
| Agent heartbeats, action events, LLM usage and cost ledger, audit tables | V001–V014 | Carried over from theFactory and still used |
| Mission, pod, logic node, review approval and project tables | V001–V012 | theFactory's; empty, unused and left in place. Dropping them later needs one migration that also takes them out of `prune_audit_tables()` and drops the foreign keys of `agent_action_events` and `llm_usage_events`, and a restore that skips tables which are gone: every older backup names them (`tests/services/test_old_backup.py`) |

## `storage_productions.py`, `storage_shots.py`, `storage_takes.py`, `storage_assets.py`

- `create_production`, `get_production`, `list_productions`, `update_production`.
- `production_progress` reads the facts for the status sheet (shots, references, assets).
- Every change that depends on the current row takes `SELECT … FOR UPDATE` on the
  production first (`storage_rows.lock_production`), so status moves and charges are serialized.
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
  (`storage_rows.charge`, `charge_reserved`), and refuse a charge over the cap.
- `mark_asset_purged` swaps a deleted file's URI for `purged://…` and keeps the row.
- `list_reference_assets` serves reference search across productions and series.

- Lists are read by place, not by row number: `cursor` holds the time and id of the last row, so
  a production made meanwhile neither repeats nor hides one. `total` counts every match.
- `productions.deleted_at` (V026) puts a production in the trash. Every function here leaves
  such rows out (`storage_rows.not_in_trash`); a new query on productions must do the same.

## `studio_deletion.py`

- `move_to_trash` refuses while a job runs; `take_back` undoes it.
- `delete_for_good` and `purge_expired` (after `STUDIO_TRASH_DAYS`) remove the rows and leave a
  tombstone in one transaction. The files go afterwards, by the production's own prefix in the
  store, so a stop at any point leaves only work that the next call finishes.
- A file that another production uses stays until that one is gone too.
- `studio_spend_reservations` and `studio_audit` keep their rows, with the title.
- `purge_expired(settings)` does a limited step and says with `more` whether to call it again. It
  deletes no files while a backup or restore runs, so never call it from inside such a job.
- A restore calls `before_restore` and `after_restore`: productions with a tombstone here are
  removed again from what an older backup brought back.

## `storage_spend.py`

- `reserve(settings, production_id, amount_usd, purpose=...)` locks the production row, sums what is
  settled and reserved this month (`_month_committed`) and refuses with `SpendRefused`
  (`scope` = `production` or `monthly`) if the job would cross either cap.
- `mark_submitted` commits the time and provider just before a paid order goes out, and
  `save_provider_job` adds the provider's id for it.
- `settle_in_transaction` settles a reservation with the actual cost alongside the asset
  write; `settle_without_asset` charges a job that was sent and left no asset, `release` is
  for jobs that cost nothing. `close_reservations` closes what an ended job left open: released
  when `submission_tracked` is set and nothing was sent, otherwise settled at the reserved
  amount. `settle_interrupted` does the same for old reservations without a running job. Async callers go through `spend_settling.finish`, which
  completes the write even when the task is cancelled.
- `monthly_cap()` reads `STUDIO_MONTHLY_CAP_USD` (a value that is not an amount stops spending); `spend_summary` feeds `/v1/studio/spend`.

- `reserve` and `mark_submitted` refuse (`JobLost`) when the caller's job, taken from
  `job_fence.current_job`, is no longer held.

## `storage_upkeep.py`

- `take` marks a task as begun and says whether it is due, under a row lock in the transaction that
  claims its job, so that two processes never both run it. It writes down a failure first: a task
  that was cut short is tried again later, not at every start.
- `done` and `failed` note how it ended. The next try after a failure is 30 minutes later, then 1,
  2, 4 and at most 6 hours.
- `choose_cleanup` switches the clean-up of finished films, with an entry in the activity log.

## `storage_jobs.py`

- `claim` starts a job or raises `JobBusy`. A backup or restore excludes everything else. It
  closes jobs whose lease ran out first. `continue_as` changes the kind of a held job.
- `renew` extends the lease; `False` means the job was lost. `finish` ends it with a status and closes its reservations.
- `recover_expired` marks jobs without a valid lease `interrupted`, closes their reservations,
  fails their running takes and puts shots that were being filmed back to where carrying on
  films only what is missing.
- `request_stop` records a stop request. It takes the spend lock, so once it has answered, no
  reservation of that job can follow: `reserve` and `mark_submitted` raise
  `job_stop.StopRequested`. `stops_asked` finds the requests that another process recorded.
- `storage_job_views.needing_attention` finds what the Health page names: the newest job of each production that failed
  in the past week, has no sign of life, or has run for over a day.
- `keep_maintenance` and `after_restore` leave no running job after a restore.
- Locks are always taken in this order: jobs, spend, rows, activity log.

## `storage_audit.py`

- `append` adds an entry inside the caller's transaction, so a decision and its entry are saved
  together or not at all. An advisory lock puts entries in one line; call it last. `record` is
  the same in a transaction of its own, for work outside the database.
- Each `hash` covers the entry and `prev_hash`. The newest hash is sealed (HMAC) with a key
  derived from `APPROVAL_HMAC_SECRET`, or from `INTERNAL_SERVICE_API_KEY` when that is not set.
  The secret is never in the database. New entries continue from the sealed end, so entries cut
  off the end leave a gap for good.
- `verify` walks the whole log. `export` gives JSON lines with an Ed25519 signature
  (`shared_runtime/audit_chain.py`); `scripts/verify_audit_export.py` checks the file.
- A changed secret adds a `seal_renewed` entry and the log goes on.
- A restore leaves both tables alone and adds `restored`. Entries of a backup that this log does
  not know are added whole, as `carried_over`.
- What it cannot show: a change by someone who has the secret too, or the whole table put back
  together with its old seal. Every entry's number and hash is also written to the container
  log; compare those, or an export kept elsewhere.
- The app's database role needs `SELECT, INSERT` on `studio_audit` and `SELECT, INSERT, UPDATE`
  on `studio_audit_head`.

## `storage_agents.py`

`upsert_agent_heartbeat`, `get_agent_heartbeat`, `list_agent_heartbeats`,
`list_recent_agent_events` and `prune_audit_tables` (`AUDIT_RETENTION_DAYS`, `make prune-audit`).

## Rules

- Keep every spend change and every status move inside a row-locked transaction.
- Never store provider keys in any column, including `metadata_json`.
- New tables get a new migration file and tests in `tests/services/`. Storage tests run on
  a real PostgreSQL as the limited account (the fixture starts one with `initdb`, or set `STUDIO_PG_TEST_DSN`).

## Related

[SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md), [OBJECT_STORE_MIGRATION.md](OBJECT_STORE_MIGRATION.md),
[MODELS_AND_DOMAIN_SCHEMA.md](MODELS_AND_DOMAIN_SCHEMA.md).
