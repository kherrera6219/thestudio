# AGENTS.md — theStudio

Document number: TS-6.02
Document version: 2.20
Last updated: 2027-01-01
Status: Canonical

> Last validated: 2026-12-28 (documentation refresh). theStudio is an AI movie studio: a user
> brings an idea to the Producer, locks a brief with a cost estimate and a spend cap, and the
> studio writes, generates, edits, checks and delivers a finished video. Start with
> `docs/STUDIO_FOUNDATION.md` (decisions, roster, conversion history), then
> `docs/DOCUMENTATION_INDEX.md` for everything else.

---

## 1. Ground rules

- **Separate project.** theStudio began as a copy of theFactory v2.3.0. Never push to,
  branch from, or pull changes from `kherrera6219/theFactory`.
- **Isolation names.** Compose project `thestudio`, desktop compose project `thestudio-app`,
  app id `com.thestudio.console`, images `ghcr.io/<owner>/thestudio-*`, host ports
  theFactory's + 100 (console 3200, gateway 8200, orchestrator 8201, MCP 8202). Do not
  revert these. The `hgr-network` network has no fixed `name:`, so Compose scopes it to the
  project; never give it one, or a theStudio stack joins theFactory's network.
- **Content rules.** Everything is generated (no real footage), no identifiable real people,
  no copyrighted material. `studio/brief.py` `DEFAULT_CONTENT_RULES` carries them; the rights
  check (`studio/rights.py`) screens the brief, the script and every prompt.
- **Approval model.** Nothing is generated before the brief is locked together with its
  estimate and cap. Spend is reserved per job, text calls included, against the production cap and the monthly cap
  (`STUDIO_MONTHLY_CAP_USD`); a shot-list estimate over the cap holds the production until
  the user approves it. A media job is marked as sent just before its order goes out
  (`studio/providers/ordering.py`; every adapter must use it) and from then on counts at its
  estimate unless the provider certainly billed nothing. Close reservations through
  `spend_settling.finish`, so a cancelled task still settles.
  Only the step that makes a decision may store it: list any new
  production metadata key in `RESERVED_METADATA_KEYS` (`studio/production_records.py`).
- **Keys.** Provider keys arrive per request in `vault`, are visible only to that request's
  model calls, and are never stored (not in `metadata_json`, not in Redis streams).
- **Rendering.** `services/render-worker` runs FFmpeg on `render-net` (no route out). Media
  rendering goes through it and nowhere else; never run FFmpeg in the orchestrator. In the
  worker, start tools through `render_worker/work.py`, so that a cancelled render ends them.
- **Provenance.** Every master carries the provenance manifest and the embedded
  `ai_generated` tag (`studio/provenance.py`); delivery needs the approval gate. The render
  worker signs masters with C2PA Content Credentials when `deploy/c2pa` holds a signer
  (`render_worker/c2pa_sign.py`); never commit `*.pem` files.

## 2. What runs

| Service | Role |
|---|---|
| `services/api-gateway` | Public API (`/v1/productions*`, `/v1/operations/*`), auth, rate limits |
| `services/orchestrator` | Productions, Producer intake, writing, shoot, QC, spend, operations |
| `services/render-worker` | FFmpeg masters on the internal-only `render-net` |
| `services/protocol-bus-mcp` | Typed protocol-lane router for agent events |
| `services/dashboard` | Small status dashboard (optional: profile `dashboard`) |
| `apps/mission-control` | The console (Next.js, also packaged as the Electron desktop app) |

Data plane: PostgreSQL (through PgBouncer), Redis and S3-compatible object storage
(SeaweedFS). The knowledge lake's film playbooks are in
PostgreSQL. Qdrant and Neo4j were removed on 2026-12-25 and Milvus in
PR 10e.

## 3. The studio code

- **Domain layer:** `services/orchestrator/orchestrator/studio/`. Pure functions: roster,
  personas, project guidance, production tiers, brief, rights, cost, script, shots, shoot, QC,
  edit, provenance, benchmark, workload, platform specs. Only `studio/providers/` (media
  adapters) calls provider APIs. Keep the rest side-effect free.
- **Services around it:** `studio_intake.py` (Producer chat and brief lock),
  `studio_direction.py` (creative plan, research, fact check), `studio_art.py` (reference
  review), `studio_final.py` (finished-cut review), `studio_changes.py` (screening notes to priced changes), `studio_writing.py`, `studio_shoot.py` (with `studio_references.py`, `studio_takes.py`, `studio_jobs.py`), `studio_generation.py`, `studio_qc.py` (with `studio_shot_review.py` and `studio_flow.py`, the cuts),
  `studio_narration.py`, `studio_sound.py`, `studio_render.py` (with `render_client.py`, `studio_media.py`), `studio_screening.py` (reviews), `studio_package.py`,
  `studio_storage.py`, `studio_benchmark.py`; routes in `routes/productions/`.
- **Layers:** `shared_runtime` imports no service, and no service imports another. In the
  orchestrator: rules and tools (`studio/`, `llm_delegation/`, settings) below storage, below the
  `studio_*` services, below `routes/`, below `main.py`. Import downwards only, also inside a
  function. A new module needs its place in `tests/test_layers.py`.
- **Size:** a function takes at most 15 decisions (ruff C901) and a source file 600 lines. Split
  along a real part, not for the number. A table or generated file goes in
  `file-size-exceptions.toml` with its reason. Every function has types (mypy).
- **Storage:** `storage_productions.py`, `storage_shots.py`, `storage_takes.py`, `storage_assets.py` (shared rows: `storage_rows.py`), `storage_jobs.py`, `storage_job_views.py`, `storage_spend.py`, `storage_changes.py`, `storage_benchmark.py`, `storage_knowledge.py`,
  `storage_agents.py` (heartbeats), on `storage_core.py`. `storage.py` re-exports core and
  agent heartbeats only. Production status moves follow `PRODUCTION_TRANSITIONS`.
- **Two database accounts:** the pool (`POSTGRES_URL`) works as `studio_app`, which reads and
  writes rows and nothing else. The owner (`MIGRATION_POSTGRES_URL`, `storage_core.db_connect`
  or `owner_transaction`) is only for migrations, backup, restore and audit retention.
  `database_access.py` makes the account and sets its rights at every start: new tables are
  covered by themselves, but add an audit table's name to `APPEND_ONLY` there.
- **Outages:** `runtime.py` and `database_probe.py` keep `app.state.db_ready` and `redis_ready`
  true to what answers now. Let `storage_core.DatabaseFailure` leave a route: `main.py` turns it
  into a 503. Never repeat a write. Container health checks use liveness, never `/readyz`.
- **Answers and errors:** a new gateway route needs its answer in `shared_runtime/api_models/`
  (`ANSWERS`; `FILES` for streams and files) and `route_class=CheckedRoute`. The answer is
  compared, logged when it does not fit, and never changed; tests fail on a misfit. A field that
  is always written is required, and one that old productions lack is `NotRequired`. An error
  gets its code from `shared_runtime/api_errors.py`: `ApiProblem(status, detail, code=...)`, or
  `api_code` on the exception behind it. In the console show errors with `errorWords`, and take
  types from `ApiSchemas`, never by hand.
- **Jobs:** all work on a production runs as a row in `studio_jobs` (V022), held by a lease
  (`storage_jobs.py`, `job_keeper.py`). A route that changes a production or spends goes
  through `claim`, `holding` or `start_run` in `routes/productions/_jobs.py`; never keep "is it
  running" in memory. `storage_spend.reserve` refuses when the job was lost (`job_fence.py`).
  A person's stop (V023, `job_stop.py`) reaches every phase: call `job_stop.check()` before new
  work, wait with `job_stop.pause`, use `job_stop.all_done` instead of `asyncio.gather`, and
  never catch `BaseException` without raising it again. A stop never cancels a sent order.
  Never put keys in `request_json`. Lock order: jobs, spend, rows, and the activity log last.
- **Slow steps** (a call to a writing model or longer) go through `_jobs.run_step`: the caller
  waits, or gets 202 with `Prefer: respond-async` and the work goes on without the page. Keep the
  result on the production, name the step with `activity.saying`, and add its kind to
  `storage_jobs.STEP_KINDS` and `_jobs._STEP_OF`. The console uses the 202 and `useWatch`.
- **Repeats:** `idempotency.py` (V028) answers a known `Idempotency-Key` for every POST, PATCH and
  DELETE. A route that creates a paid-for or permanent thing stores its answer in the same
  transaction with `idempotency.keep_answer`. A reservation marks the key as spent, so a request
  that broke off after one is never run again. In the console every change goes through `fetchJson`,
  which sends the key.
- **Activity log:** every decision about money, films, keys or backups adds one entry with
  `storage_audit.append` in the decision's own transaction, as its last statement (V025). A
  status move by a person passes a `Decision` to `update_production`. Work outside the
  database writes an entry before it and one after. Take who acted from
  `storage_audit.acting_as()`, never from the request body, and never put keys in an entry. A
  new action needs its words in `apps/mission-control/app/lib/decisions.ts`.
- **Reference number:** `shared_runtime/reference.py` holds the number of the request or job, and
  every log line gets it by itself. A job keeps it (V029); work outside a request runs in
  `reference.using(job.request_id)`. A call to one of our own services goes through
  `own_calls.calling` (orchestrator) or `reference.headers()`. Never send it, or a trace header, to a
  provider, and never instrument httpx in the orchestrator: `tests/security/test_outgoing_headers.py`.
- **HTTP calls** go through `shared_runtime/http_pool.py` (`transport=http_pool.shared("name")`), never
  through a client without it. Never repeat a request that can cost money because a connection closed.
- **Work in the background** must stay cheap: what runs every few seconds asks the database once and lets
  it count. `tests/services/test_idle_database_work.py` counts the statements of an idle studio, and
  `scripts/speed_test.py` those of each page. A new query on a table that grows needs an index.
- **Health page:** `studio_health.py` (orchestrator), `api_gateway/studio_health.py` and
  `electron/service-health.ts` (Docker, for when the backend is down). Something new that can
  break gets an item there, in plain words with a fix. Never a title, prompt or error text.
- **For support:** the support file (`electron/support-file.ts`) and `POST /v1/maintenance/diagnostics`
  leave the PC with a person's help. Add to them only what is known to be harmless: numbers, states and
  names that the studio defines, never free text. Plant private data in every new source in
  `support-file.test.ts`. The app logs through `logLine`, which masks and rotates.
- **Trash (V026, `studio_deletion.py`):** a query on productions leaves out `deleted_at IS NOT
  NULL`. Store a production's files only under `studio_files.ROOT` and its id: deleting for good
  removes that prefix. Lock before you use another production's file (`studio_files.py`).
- **Lists** page with `storage_paging` cursors and give a `total`; never show the first page as all.
- **A new provider, or something new sent to one,** goes in
  `apps/mission-control/app/lib/data-care.json` and `docs/PRIVACY_POLICY.md`.
- **Upkeep:** scheduled work is a task in `studio_maintenance.py` with a row in `studio_upkeep`
  (V027, `storage_upkeep.py`), never a timer of its own. It runs under a job of kind `upkeep`,
  one task at a time and only when nothing else runs. Never delete media in it that a person has
  not chosen to have deleted.
- **Backups:** a backup's media is in the shared `media-pool`; only `studio_backup.prune` deletes from
  it. A change to the format must keep older backups restorable. A new table that must survive a
  restore goes in `backup_database.KEPT_TABLES`. `load_database` also runs in the restore test's scratch
  database, so it may touch the database only.
- **Threads:** `asyncio.to_thread` is for database calls; use `work_pools.media` for media
  files and `work_pools.maintenance` for work of minutes.
- **Roster:** the 38 studio roles in `studio/roster.py` are the only roster
  (`agent_registry.active_roster()`, `find_agent()`). Each has a model tier
  (`STUDIO_MODEL_TIER`) and the build PR it comes online in (`ONLINE_IN_BUILD_PR`,
  `BUILD_PROGRESS`). Per-role service keys are `STUDIO_NN_ROLE_SERVICE_API_KEY`; per-role
  vault slots are `STUDIO-NN-ROLE-API-KEY`. `runs_as()` says how each role's job gets done:
  its own model calls, another role's, or a fixed step. Keep it true when a role changes.
- **Personas:** `studio/personas.py` (same on every call, sent whole as the system prompt) and
  `studio/project_guidance.py` (per content type and visual style, added to the task prompt).
  A new content type, style or role needs its entries there. Reviewers' scoring words must
  match the pass marks in `studio/art.py` and `studio/qc.py`.
- **Playbooks:** `knowledge/film/` holds the core playbook per content type and the how-to
  guides; edit the files and `manifest.json` together and raise the version (its README has
  the rules). `studio/playbooks.py` says which role reads which section. Startup publishes the
  pack (`storage_knowledge.py`, V018).
- **Status sheet:** `studio/status_sheet.py` builds it, `studio_context.py` puts it and the
  matching guides ahead of every model prompt made for a production. Run new model calls
  through `studio_intake._call_json` inside `activity.for_production`, or the role works blind.
  Legal gets neither, on purpose. New stored results that others need belong on the sheet.
- **Operations:** heartbeats and the Agents page show the steps really running
  (`studio/activity.py`): wrap new production steps in `activity.step(...)` or
  `activity.working(...)`. Alerts and `/v1/operations/events` use `studio/workload.py`. Prometheus exports `studio_production_*` metrics; the
  alert rules are in `deploy/monitoring/prometheus/rules/`.
- **Media providers:** `STUDIO_MEDIA_PROVIDER=dry-run` produces placeholders. `sample` makes a
  finished film of test patterns for free (`sample_mode.py`): a new model call needs an answer
  in `studio/sample_script.py`, a new route that asks a model needs `ONE_MODE_DEP`, and
  `tests/services/test_idea_to_master.py` runs the whole path. The Gemini
  adapters (Omni, Nano Banana, Gemini TTS, Lyria) need a key. xAI Grok Imagine is a second video
  model when an xAI key is present (vault `xai_api_key` or `XAI_API_KEY`), Seedance a third with
  a BytePlus key (`seedance_api_key` or `SEEDANCE_API_KEY`).
  `studio/routing.py` routes shots by type (`STUDIO_VIDEO_ROUTES`), and
  `STUDIO_COMPARE_TAKES` adds alternate takes that Creative QC compares. ElevenLabs makes
  sound effects when a key is present (vault `elevenlabs_api_key` or `ELEVENLABS_API_KEY`);
  `studio_sound.py` has the Sound Effects role watch each clip (`studio/spotting.py`, kept in the
  shot's `sound_spotting`) and adds effects and a score after QC. `sound_notes` and `music_notes` on a
  shot come from the storyboard, planned or typed: the sound pass reads them and never writes them. Live media tests
  need `STUDIO_LIVE_MEDIA_TESTS=1`.
- **Comic:** `studio/comic.py` owns `panels`, `voice_notes`, `sound_notes`, `music_notes`,
  `setting_notes`, `setting_matters` and `clip_notes` in a shot's metadata; others only read them.
- **By hand:** `studio/timeline.py` (a person's cut), `studio_repair.py` (one thing changed in a
  clip), `studio_own_pictures.py` (own references, cast of earlier films, looks),
  `studio_publishing.py` (titles, descriptions, hashtags; limits in `studio/publishing.py`),
  `studio_translate.py` (subtitles, dubbed narrator), `studio_editor_export.py` (Premiere,
  Resolve). Assets and masters in another language carry `metadata.language`; leave them out
  wherever the film itself is meant.
- **Episodes:** `studio/episode.py` (outline, chapters, cutdowns, thumbnail rules);
  `studio_package.py` makes the thumbnail. Scene chapters live in scene `metadata_json`.
- **Screening notes:** notes change shots only through `studio/changes.py`: a priced plan, then
  the client's yes (`/apply-changes`), checked against both caps. Never film from notes directly.
- **Features:** `studio/feature.py` (act outline, act masters, trailer, per-act screening
  rules); `studio_screening.record_act_review` gates the film's approval on every act.
- **Storage and series:** `studio/storage_policy.py` (size limits, retention, what a cleanup
  may delete) and `studio_storage.py` (checks and the cleanup, preview by default;
  scheduled only for finished films, when a person has switched that on). `studio/bible.py` builds the story bible and searches references; episodes of
  one `series` reuse references in `studio_shoot.py`.
- **Gone:** the software pipeline (mission intake, Mission Flow v2, LangGraph, sandbox,
  pod-worker, audit-worker, agent-runtime), the 43 factory agents and `STUDIO_MODE`, the
  mission models, senders and storage modules, and Milvus. The old mission tables stay in the
  database, unused. Old names that hold a person's data stay; `tests/test_old_names.py` lists them
  and fails on any other. Do not reintroduce any of the rest.

## 4. Definition of done

- [ ] `make lint`, `make test` (coverage gates), `make test-ui` pass; e2e runs in CI.
- [ ] Gateway route changes: `python scripts/export_openapi.py`, then
      `cd apps/mission-control && npm run gen:api`, in that order.
- [ ] No breaking change of `/v1`: `python scripts/check_api_breaks.py`. On purpose only as
      `docs/api/README.md` says. New error codes: `python scripts/generate_error_codes.py`.
- [ ] Version changes: `python scripts/sync_version.py --set X.Y.Z` (source: `pyproject.toml`),
      then the two commands above. Never type the version anywhere else; services read
      `shared_runtime/version.py`.
- [ ] Docs updated with the code (`CHANGELOG.md`, `docs/STUDIO_FOUNDATION.md`, this file).
- [ ] Content rules, spend gates, key handling and the render-worker boundary not weakened.

## 5. File sensitivity

| Path | Sensitivity | Notes |
|---|---|---|
| `services/orchestrator/orchestrator/storage_*.py` | **Critical** | Spend reservations and status moves are row-locked; keep them that way. |
| `services/orchestrator/orchestrator/studio/` | **High** | Pure domain rules; every rule has tests in `tests/services/test_studio_*.py`. |
| `services/render-worker/` | **High** | Network isolation and FFmpeg argument building. |
| `services/orchestrator/orchestrator/main.py` | **High** | Lifespan, middleware and error answers. Health and readiness: `routes/probes.py`, `readiness.py`. Heartbeats: `heartbeat_service.py`. |
| `schemas/` and `shared_runtime/` | **High** | Schema changes break all services. |
| `services/api-gateway/` | **Medium** | Auth modes, key isolation, rate limiting. |
| `services/protocol-bus-mcp/` | **Medium** | Do not rename streams without updating all consumers. |
| `apps/mission-control/` | **Medium** | The console must match backend behaviour. |

## 6. Repository layout

- `apps/mission-control`: the console (routes under `app/`, Vitest unit tests, Playwright e2e).
- `services/`: backend services listed above.
- `scripts/`: operational tooling (audit, OpenAPI export, key generation, backup/DR, sweeps).
- `tests/`: Python tests (`tests/services`, `tests/scripts`).
- `deploy/`: Docker Compose stacks and monitoring config.
- `docs/`: references, runbooks and setup guides, rewritten for theStudio on 2026-12-21.
  theFactory's documents and evidence are only in git history; `docs/DOCUMENTATION_INDEX.md` says
  at which commit. There is no archive folder: delete what is superseded.

## 7. Commands

- `make up` / `make down`: start or stop the local stack (`make tls-certs` first).
- `make lint`: Ruff on `services`, `tests` and `scripts`.
- `make test`: pytest with coverage gates (line ≥ 90%, branch ≥ 70%, mixed ≥ 90%, module
  floors in the Makefile and `ci.yml`, kept in step).
- `UPDATE_API_CONTRACT=1 python -m pytest tests/services/test_api_contract.py`: rewrite the
  stored API answers in `tests/contracts/` after adding or changing a gateway route.
- `make test-ui`: console TypeScript checks and Vitest.
- `make desktop-images`: build this checkout's images for the installed desktop app.
- `make audit`: production checklist audit.
- `make agent-keys`: write per-role service keys to an ignored env file.
- Console dev: `cd apps/mission-control && npm run dev`.

## 8. Style

- Python 3.15: 4-space indentation, `snake_case`, `PascalCase` classes; Ruff (rule families
  in `pyproject.toml`), `ruff format`, line length 100; `mypy` must stay clean.
- TypeScript/React on Node 26 (24 also works for development): 2-space style, `PascalCase` components, `camelCase` helpers;
  `npm run lint` (tsc, then ESLint) with zero warnings and no function over complexity 15.
  Codes reach the screen as names (`app/lib/names.ts`, `<TechnicalName>`).
- Commits: imperative, focused, with matching doc updates.

## 9. Security and configuration

- A new gateway or orchestrator route needs a line in `tests/security/test_route_access.py`; a new
  open port or a secret for a container needs one in `tests/services/test_compose_network_security.py`.
  Give a service only the secrets it reads; provider keys go to the orchestrator only.
- Pin images to an exact version and digest; PostgreSQL stays on 16.x (`make image-pins`).
- Request bodies are limited to 2 MB (`shared_runtime/body_limit.py`); a route that needs more
  names its own limit.
- Start from `.env.example`; never commit secrets or real API keys.
- Every setting is defined once, in `shared_runtime/settings_catalog.py`, and read with
  `shared_runtime/config.py` (the console: `app/lib/server/config.ts`); `os.getenv` or `process.env`
  elsewhere fails the tests. After a change run `python scripts/generate_settings_docs.py`, and pass
  the setting on in `deploy/docker-compose.yaml` when it should count in Docker. A setting that goes
  moves to `RETIRED` there; the desktop app then takes it out of installed files.
- A temporary on/off switch goes into `shared_runtime/flags.py` with an owner and an end date.
- Ask `shared_runtime/environments.py` where the code runs; never compare `ENVIRONMENT` yourself.
- In staging and production the services refuse default passwords (`shared_runtime/known_secrets.py`);
  in the desktop app, which must never lock the person out, they warn.
  Add a new password setting there, to `.env.example` as `CHANGE_ME_…`, and to `SECRET_FAMILY_BY_VAR`
  (`electron/env-generator.ts`) when it is in more than one setting. The database follows its
  settings at each start (`deploy/postgres/owner-password.sh`).
- PostgreSQL and Redis TLS keys come from `make tls-certs` and are never committed.
- Local key handling goes through the console vault (`/api/vault`, `/api/vault/test`).
- Do not commit generated artifacts (`coverage.xml`, `tsconfig.tsbuildinfo`).
