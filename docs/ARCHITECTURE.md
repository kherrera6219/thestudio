# Architecture — theStudio

Document number: TS-2.01
Document version: 2.21
Last updated: 2026-12-29
Status: Canonical
Audience: Developers, maintainers, operators, and AI coding agents

This document describes how theStudio is built: the services, the studio domain layer, a
production's path through the code, the data plane, security and observability. Product
decisions and what each build-out PR added are in
[STUDIO_FOUNDATION.md](STUDIO_FOUNDATION.md). Diagrams are in
[ARCHITECTURE_DIAGRAMS.md](ARCHITECTURE_DIAGRAMS.md).

## Table of contents

- [System overview](#system-overview)
- [Runtime topology](#runtime-topology)
- [Services](#services)
- [The studio domain layer](#the-studio-domain-layer)
- [A production, end to end](#a-production-end-to-end)
- [Model routing](#model-routing)
- [Data plane](#data-plane)
- [Events and the protocol bus](#events-and-the-protocol-bus)
- [Security](#security)
- [Observability](#observability)
- [Contract artifacts](#contract-artifacts)
- [What was removed from theFactory](#what-was-removed-from-thefactory)

---

## System overview

theStudio is a small set of Python services, a Next.js console and a data plane, run
together with Docker Compose. One service, the orchestrator, holds the studio: every studio
role is an in-process model call the orchestrator makes, not a separate container. Media
generation goes out to cloud provider APIs; rendering stays inside the machine in a render
worker with no network route out.

```
Console (Next.js, :3200)  ──►  API gateway (:8200)  ──►  Orchestrator (:8201)
                                                         │   ├─ studio domain layer (pure)
                                                         │   ├─ studio services (writing, shoot, QC, sound, render)
                                                         │   └─ provider adapters ──► Gemini, xAI, BytePlus, ElevenLabs, text LLMs
                                                         ├──► Render worker (FFmpeg, render-net only)
                                                         ├──► PostgreSQL (via PgBouncer), Redis, object store
                                                         └──► Object store (SeaweedFS, S3 API)
Protocol bus MCP (:8202) ◄─► Redis streams
```

## Runtime topology

`deploy/docker-compose.yaml` (Compose project `thestudio`) runs:

| Container | Port (host → container) | Networks |
|---|---|---|
| `mission-control` (console) | 3200 → 3000 | `hgr-network` |
| `api-gateway` | 8200 → 8000 | `hgr-network` |
| `orchestrator` | 8201 → 8001 | `hgr-network`, `render-net` |
| `render-worker` | none | `render-net` only (`internal: true`, no route out) |
| `protocol-bus-mcp` | 8202 → 8090 | `hgr-network` |
| `dashboard` (optional, profile `dashboard`) | 8280 → 8080 | `hgr-network` |
| `postgres`, `pgbouncer` | 5533 → 5432, 5534 → 5432 | `hgr-network` |
| `redis` | 6480 → 6380 (TLS) | `hgr-network` |
| `object-store` (SeaweedFS) | 9100 → 9000 | `hgr-network` |
| `jaeger` (optional, profile `tracing`) | 16786 → 16686, 4417/4418 → OTLP | `hgr-network` |

All host ports bind to `127.0.0.1` by default. Only the console and the gateway are open in
the base file, and so in the installed app and production; the other ports above come from
`docker-compose.ports.yaml`, which `make up` adds for development. `hgr-network` has no fixed Docker name, so
Compose names it per project (`thestudio_hgr-network`, `thestudio-app_hgr-network`) and a
studio stack never shares a network, or service names like `postgres`, with theFactory. Overlays: `docker-compose.ports.yaml`, `docker-compose.dev.yaml`,
`docker-compose.staging.yaml`, `docker-compose.prod.yaml`, `docker-compose.installer.yaml`
(the desktop app's published images, project `thestudio-app`) and
`docker-compose.monitoring.yaml` (Prometheus, Alertmanager, Grafana, Loki, Promtail). See
[COMPOSE_ENVIRONMENT_PROFILES.md](COMPOSE_ENVIRONMENT_PROFILES.md).

## Services

### API gateway (`services/api-gateway`)

The public front door. It authenticates (`AUTH_MODE` = `api_key`, `hybrid` or `oidc`; reads
need the `read` role and writes the `mutate` role), rate-limits, and forwards to the
orchestrator's `/internal/*` routes with `INTERNAL_SERVICE_API_KEY`. Routers: `productions.py`
(`/v1/productions*`, `/v1/studio/*`), `operations.py` (`/v1/operations/*`) and `system.py`
(health, metrics, maintenance). It also serves the server-sent event stream
`/v1/stream/state` from Redis. Model-backed studio steps (Producer, script, benchmark) wait
up to `GATEWAY_STUDIO_TIMEOUT_SECONDS`; with `Prefer: respond-async` they answer 202 at once and
run on as a job, which is how the console uses them. The gateway passes `Idempotency-Key` on, and
the orchestrator keeps the answers (`idempotency.py`).

### Orchestrator (`services/orchestrator`)

FastAPI app `theStudio Orchestrator` (`orchestrator/main.py`). At startup it opens the
PostgreSQL pool, applies migrations (`migrations/V001` to `V030`), publishes the film
playbooks, checks Redis
and the object store, runs a provider preflight and loads the prompt registry. Four
background tasks run for its life: the runtime self-heal loop, the job keeper
(`job_keeper.py`), the agent heartbeat loop (`heartbeat_service.py`) and the protocol bus consumer. Routes: `routes/productions/`
(the studio), `routes/operations.py` (agents, alerts, events, summary),
`routes/internal.py` (heartbeats, maintenance, prompt registry) and `routes/probes.py` (health). Details:
[ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md).

#### Layers

Each layer uses only itself and the ones below it. `tests/test_layers.py` fails otherwise.

| Layer | Modules |
|---|---|
| `main` | `main.py`: builds the app |
| `routes` | `routes/`: what a request may ask for, and who may ask |
| `studio` | `studio_*`, `job_keeper.py`, `readiness.py`, `heartbeat_service.py`, `database_setup.py`, `backup_*`: what the studio does |
| `storage` | `storage_*`, `database_access.py`, `migrations.py`, `object_store.py`, `idempotency.py`, `auth.py` |
| `base` | `studio/` (the rules), `llm_delegation/`, settings, metrics, the message bus; no database |

Below all of them is `shared_runtime`, which imports no service. Services never import each other;
they talk over HTTP.

### Render worker (`services/render-worker`)

A small FastAPI service that runs FFmpeg. It accepts render jobs from the orchestrator only
(`RENDER_WORKER_API_KEY`), on `render-net`, which has no route out. Long films are rendered
as staged jobs (`/jobs`) so inputs need not fit in one request. It writes masters with
captions, chapter markers, the embedded `ai_generated` tag and, when `deploy/c2pa` holds a
signer, C2PA Content Credentials (`render_worker/c2pa_sign.py`). It renders one film at a time;
deleting a job or closing the request ends its FFmpeg (`render_worker/work.py`). FFmpeg never runs in the
orchestrator.

### Protocol bus MCP (`services/protocol-bus-mcp`)

Routes typed protocol messages between agents over Redis streams, on six lanes (`alpha`,
`beta`, `delta`, `sigma`, `omega`, `rho`), with replay protection, deduplication and back
pressure. See [PROTOCOL_ENVELOPES.md](PROTOCOL_ENVELOPES.md).

### Dashboard (`services/dashboard`)

A small read-only status page on 8280 from before the console had its Health page. It runs only
with `COMPOSE_PROFILES=dashboard`.

### Console (`apps/mission-control`)

Next.js 16 app router. Screens: Home, Productions (and the production detail page),
Screening, Agents, Protocol Bus, Health, Alerts, Databases, Activity log and Settings. The console
proxies gateway calls through `app/api/gateway/[...path]`, keeps provider keys in an
encrypted local vault (`app/api/vault`, AES-256-GCM with `MISSION_CONTROL_ADMIN_KEY`) and
adds them to each studio request. `proxy.ts` checks the host header (DNS rebinding) and
same-origin writes. The same app is packaged as the Windows desktop app (`electron/`); see
[ELECTRON_INSTALLER.md](ELECTRON_INSTALLER.md).

## The studio domain layer

`services/orchestrator/orchestrator/studio/` holds the studio's rules as pure functions,
each with tests in `tests/services/test_studio_*.py`. Only `studio/providers/` touches the
network.

| Module | Holds |
|---|---|
| `roster.py` | The 38 roles, their departments, model tiers (`STUDIO_MODEL_TIER`) and the build PR each came online in |
| `personas.py` | Each role's own persona (scope, background, traits, methods, standards, mistakes to avoid, what it works from) and the standing rules |
| `project_guidance.py` | How each role changes its approach by content type and visual style |
| `playbooks.py` | The film playbooks: which role reads which section, and which guides fit in a prompt |
| `status_sheet.py` | The production status sheet: decided, done, open, next |
| `production_tiers.py` | Short, Episode and Feature, and how a runtime maps to a tier |
| `brief.py` | `ProductionBrief`, content types, styles, `DEFAULT_CONTENT_RULES`, normalization and lock checks |
| `producer.py` | The Producer's turn: editable brief fields, open questions, prompt and parser, no-model fallback |
| `rights.py` | Legal and Clearances: phrase screen, model review bound to a digest of the text, lock blockers |
| `cost.py` | Rates (`STUDIO_RATES_JSON`), runtime and shot-list estimates, the budget gate |
| `script.py` | Script drafting and review rules, runtime fitting, storyboard prompts, narration lines |
| `comic.py` | Each shot as comic panels with its notes: prompts, pages, and what the clip and Creative QC are told |
| `flow.py` | The Flow Master: how each shot opens and ends, the verdict on each cut, and its trims and fades |
| `watching.py` | How a reviewer gets the video: pictures a second, limits, what it costs in tokens |
| `shots.py` | Scenes and shots, and their length against the brief |
| `shoot.py` | Job planning for the shoot, references, redo budget |
| `routing.py` | Which video model gets which shot (`STUDIO_VIDEO_ROUTES`), alternate takes (`STUDIO_COMPARE_TAKES`) |
| `qc.py` | Creative QC scoring and redo decisions |
| `narration.py`, `sound.py`, `spotting.py` | Narration, the sound pass (effects and score), and which sounds a clip needs at which second |
| `edit.py` | The cut: shot order, timing, audio beds |
| `episode.py`, `feature.py` | Chapters, cutdowns, thumbnail rules; acts, act masters, trailer, act screening |
| `bible.py` | Story and style bible, reference search across a series |
| `platform_specs.py` | Delivery specs per platform and `check_master` |
| `provenance.py` | Provenance manifest, AI disclosure labels, the delivery gate |
| `production_records.py` | Production statuses and moves, shot, take and asset rules, the spend check |
| `storage_policy.py` | Size limits, retention and what a cleanup may delete |
| `benchmark.py` | Test briefs and script scoring |
| `direction.py` | The creative plan: Director, Production Designer, Audience Analyst and Researcher prompts and parsers, and `directed_brief` |
| `art.py`, `final_review.py` | Art Reviewer rules for reference images; Mix Reviewer and Director rules for the finished cut |
| `activity.py` | Which roles have a step running right now, for heartbeats and the Agents page |
| `workload.py` | Work per role, the operator's waiting list and activity events |
| `media_providers.py` | The `MediaProvider` interface, registry and the dry-run provider |
| `providers/` | Gemini (Omni, Nano Banana, TTS, Lyria), xAI (Grok Imagine), BytePlus (Seedance), ElevenLabs adapters |
| `timeline.py`, `editor_xml.py` | A person's own cut; the same cut as XML for Premiere and Resolve |
| `publishing.py` | What to publish a film with: each platform's limits, and the titles, descriptions and hashtags cut to them |
| `own_pictures.py`, `looks.py`, `translate.py` | Checks of uploaded references; ready-made looks; translation, subtitles and dubbing rules |

Around it, orchestrator modules do the I/O: `studio_context.py` (the status sheet and guides
put ahead of each model prompt), `studio_intake.py` (Producer chat, rights
review, brief lock), `studio_direction.py` (creative plan, fact check), `studio_art.py`
(reference review), `studio_final.py` (finished-cut review, with Legal's look at the film), `studio_writing.py` (script, review, rights), `studio_generation.py`
(one generation call, prompt screening, refusals), `studio_shoot.py` (the shoot, with
`studio_references.py`, `studio_takes.py` and `studio_jobs.py`),
`studio_comic.py` (the comic), `studio_flow.py` (the cuts between shots), `studio_dailies.py` (the draft, and notes compared on it), `studio_fix_plan.py` (the priced plan for rejected clips),
`studio_qc.py` (QC, redos and the whole production run, with `studio_shot_review.py`), `studio_narration.py`,
`studio_sound.py`, `studio_package.py` (thumbnail), `studio_render.py` (the masters, with
`render_client.py` and `studio_media.py`), `studio_screening.py` (review, act review), `studio_changes.py` (screening notes to priced changes), `studio_storage.py` (cleanup) and `studio_benchmark.py`. What a person changes by hand is in `studio_timeline.py`,
`studio_editor_export.py`, `studio_repair.py`, `studio_own_pictures.py` and `studio_translate.py`. `studio_publishing.py` suggests titles, descriptions and hashtags. `studio_viewing.py` lets any role ask to watch a shot, the draft or the film.

## A production, end to end

1. **Create.** `POST /v1/productions` makes a `draft` row in `productions`.
2. **Producer.** `POST /v1/productions/{id}/producer` runs one Producer turn: the model
   proposes brief changes to the editable fields, and the reply lists what is still open.
3. **Rights and lock.** `POST .../rights-review` stores Legal's verdict bound to a digest of
   the brief. `POST .../lock-brief` refuses while the brief has issues or the verdict is
   stale or flagged (unless an override note is given), prices the brief from its runtime,
   and moves the production to `brief_locked` with the cap.
4. **Script.** `POST .../script` writes the script and shot list (Head Writer), reviews it
   (Script Editor), checks it (Legal) and stores the shot plan in `production_scenes` and
   `production_shots`. The shot-list estimate is compared with the cap; over the cap, the
   production waits for `POST .../approve-estimate`. Storyboard frames are generated per
   shot.
5. **Run.** `POST .../produce` starts `studio_qc.run_production` in the background (one
   step per production at a time):
   - **Shoot:** references first, then shots in waves. Each job reserves its cost in
     `studio_spend_reservations` against the production cap and the monthly cap before it
     calls a provider, is marked as sent just before the order goes out, and settles
     afterwards; it is released only if nothing was sent or billed. Writing and review calls do
     the same with the tokens they used (`studio_text_spend.py`). A prompt reaches a paid
     provider only after Legal's model has read it; a refused prompt is rewritten once.
   - **QC:** Creative QC scores each take against the brief and decides redos within a
     budget; unreviewed shots stop the run for a person. The clips are then joined into a draft that
     the reviewers watch as a whole (`studio_dailies.py`). When a run stops on rejected clips,
     `POST .../fix-plan` prices what carrying on would film (`studio_fix_plan.py`), and the client
     can decide clip by clip (`studio_clip_choice.py`).
   - **Narration and sound:** voice lines, effects placed where the clip shows them, and a score.
   - **Thumbnail** (episodes) and **render:** the render worker makes the masters, which
     are stored in the object store and recorded in `production_assets`.
   The run report is at `GET .../produce`. `POST .../stop` ends the run: nothing new starts,
   and what was already sent is waited for and kept.
6. **Screening.** The production is `in_review`. `POST .../review` approves (needs the
   provenance gate; features need every act approved) or sends it back with notes.
7. **Delivery.** `delivered`. Masters and their provenance are at `GET .../masters` and
   `GET .../masters/{asset_id}/provenance`.

Provider keys travel with each request in a `vault` object from the console, are visible
only to that request's calls, and are never stored.

## Model routing

Text roles call `llm_delegation` (`services/orchestrator/orchestrator/llm_delegation/`),
which supports Gemini, OpenAI, Anthropic, Ollama and vLLM, with retries, a cost ledger and a
provider preflight. With `GEMINI_MODEL=gemini-4-tiered`, each role's tier picks the model:
flagship → `gemini-4-carbon`, advanced → `gemini-4-neon`, economy → `gemini-helium`
(`agent_integrations.py`). See [LLM_DELEGATION.md](LLM_DELEGATION.md).

Media calls go through the `MediaProvider` registry. `STUDIO_MEDIA_PROVIDER` picks `gemini`,
`dry-run` or `sample` (free test patterns and scripted text answers, `sample_mode.py`); xAI joins as a second video model and Seedance as a third when their key is present; ElevenLabs makes
effects when its key is present.

## Data plane

| Store | Holds |
|---|---|
| PostgreSQL 16 (`ulr`, through PgBouncer) | Productions, scenes, shots, takes, assets, spend reservations, the activity log (who approved what, chained and sealed), benchmark runs, film playbooks, agent heartbeats and action events, the LLM cost ledger, audit tables |
| Object store (SeaweedFS, S3 API) | Media: references, takes, voice, music, effects, captions, masters, thumbnails |
| Redis 8 (TLS) | The state stream for live updates, protocol bus streams, task locks |

The story bible and reference search (`studio/bible.py`) work on production assets in
PostgreSQL with token matching, not on vectors.

Schema migrations are plain SQL files applied in order at startup
(`orchestrator/migrations.py`). V015 adds the production tables, V016 spend reservations,
V017 benchmark runs, V018 the film playbooks, V019 text spending without a production,
V020 spend records that outlive their production, V021 when a paid job was sent, V022 the
running jobs, V023 the requests to stop them, V025 the activity log, V026 the trash and the list
of productions deleted for good, V027 the state of the upkeep, V028 the answers kept for
repeated requests, V029 the reference number of each job, and V030
the indexes that a large library needs.
Tables from theFactory's mission pipeline are still in V001 to V014 and
unused. Storage code: [STORAGE_LAYER.md](STORAGE_LAYER.md).

## Events and the protocol bus

- The heartbeat loop writes each role's state and current work (from
  `studio/workload.py`) to the Redis state stream; the gateway streams it to the console.
- Agent action events are recorded in PostgreSQL and listed at
  `/v1/operations/agent-events`.
- The protocol bus carries typed agent messages; the orchestrator's consumer tails the
  lanes it subscribes to.

## Security

- **Auth:** API keys with roles (`ORCHESTRATOR_API_KEYS`, `mutate` / `read`), an internal
  service key between services, optional per-role service keys
  (`STUDIO_NN_ROLE_SERVICE_API_KEY`), and OIDC at the gateway. See
  [ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md](ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md)
  and [AGENT_SERVICE_KEY_ISOLATION.md](AGENT_SERVICE_KEY_ISOLATION.md).
- **Keys:** provider keys live only in the console vault and in-flight requests.
- **Transport:** TLS to PostgreSQL (`verify-full`) and Redis.
- **Containers:** non-root, `no-new-privileges`, all capabilities dropped.
- **Rendering:** FFmpeg isolated on a network with no route out; argument lists are built,
  never shell strings.
- **Content:** rights screening of brief, script and what is new in each prompt, and of the finished picture; PII redaction and an
  outbound safety check on every text model call (`llm_delegation`, `llm_safety.py`).
- **Provenance:** manifest, embedded tag, optional C2PA signature, platform AI labels.

More: [SECURITY_COMPLIANCE_MODULE.md](SECURITY_COMPLIANCE_MODULE.md) and
[`../SECURITY.md`](../SECURITY.md).

## Observability

Prometheus metrics on every service (`/metrics`), including `studio_production_*`;
alert rules in `deploy/monitoring/prometheus/rules/`; OpenTelemetry traces to Jaeger;
structured JSON logs to Loki. See [OBSERVABILITY_STACK.md](OBSERVABILITY_STACK.md) and
[TRACING.md](TRACING.md).

## Contract artifacts

| Artifact | Where | Check |
|---|---|---|
| Gateway and orchestrator OpenAPI | `docs/openapi/*.v1.json` | `python scripts/export_openapi.py --check` |
| Console API types | `apps/mission-control/app/lib/types/api.gen.ts` | `npm run gen:api`, checked in CI |
| Event and protocol schemas | `schemas/`, `protocol/topics.yaml` | `python scripts/validate_schemas.py` |
| Prompt assets (none shipped) | `orchestrator/prompt_registry.py` | [PROMPT_REGISTRY_AND_ASSETS.md](PROMPT_REGISTRY_AND_ASSETS.md) |

## What was removed from theFactory

The mission pipeline (intake, Mission Flow v2, LangGraph), the sandbox runner and sandbox
images, the pod workers, audit worker and agent runtime, the 43 software agents, language
specialists, repo import and Milvus are gone (build-out PRs 10a to 10e). Some names remain
in code and configuration, because they hold a person's data or an installed app knows them
(`FACTORY_IMAGE_TAG`, `FactoryError`, `hgr-network`, the unused mission tables). The full list, with
reasons, is in `tests/test_old_names.py`; any other old name fails it. The factory-era
documents are in `docs/archive/factory-era/`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).
