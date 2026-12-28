# Settings Reference

Document number: TS-3.04
Document version: 2.12
Last updated: 2026-12-26
Status: Canonical
Audience: Operators and developers

Every setting theStudio reads, by service. Values come from `.env` (see
[`../.env.example`](../.env.example)) through Docker Compose. After changing one, restart the
service that reads it, for example
`docker compose --env-file .env -f deploy/docker-compose.yaml up -d orchestrator`.

The orchestrator's core settings live in the frozen `Settings` dataclass
(`services/orchestrator/orchestrator/settings.py`, built once by `load_settings()`). The
studio settings in the first section are read where they are used, at call time.

---

## Studio

| Env var | Default | What it does | Read by |
|---|---|---|---|
| `STUDIO_MEDIA_PROVIDER` | `gemini` | `gemini`, `dry-run` (placeholder media, no network, no cost) or `sample` (a finished film of test patterns marked SAMPLE, with scripted text roles; no key, no cost; needs `RENDER_SAMPLE_CLIPS=1`). See [Sample mode](#sample-mode) | `studio_generation.py`, `sample_mode.py` |
| `STUDIO_ALLOW_SAMPLE_APPROVAL` | off | `1` lets a sample film be approved and delivered. For tests only | `sample_mode.py` |
| `STUDIO_MONTHLY_CAP_USD` | unset (no cap) | Most the studio may spend in a calendar month, across productions, writing and review calls included. A value that is not an amount stops all spending | `storage_spend.py` |
| `STUDIO_RATES_JSON` | built-in rates | Planning rates for estimates. Keys: `video_per_second` (0.11, at 1080p), `xai_video_per_second` (0.25, at 1080p), `xai_video_720p_per_second` (0.14), `image_per_item` (0.04), `voice_per_second` (0.001), `music_per_item` (0.08), `music_per_second` (0), `sfx_per_item` (0.06), `sfx_per_second` (0.009), `qc_per_second` (0.01), `llm_flat` (1.0), `llm_per_shot` (0.15), `retake_factor` (1.5) | `studio_intake.py` |
| `STUDIO_VIDEO_ROUTES` | `dialogue`, `photoreal`, `stylized` → gemini; `long`, `vfx`, `animation` → xai | Shot type to video provider, as `type=provider,...`. xAI routes need an xAI key | `studio_shoot.py`, `studio/routing.py` |
| `STUDIO_COMPARE_TAKES` | `off` | `off`, `sample` (first shot of each scene) or `all`: alternate takes on the second video model for Creative QC to compare. A production's `metadata.compare_models` wins | `studio_shoot.py` |
| `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS` | `0` | `1` lets a prompt go to a paid provider on the phrase screen alone when no model can review it | `studio_generation.py` |
| `STUDIO_ALLOW_UNREVIEWED_QC` | `0` | `1` lets shots Creative QC could not review pass | `studio_qc.py` |
| `STUDIO_BACKUP_DIR` | `/app/output/backups` | Where backups are written inside the orchestrator container. It must be writable: an update of existing data does not start without its backup | `studio_backup.py` |
| `STUDIO_STORAGE_POLICY_JSON` | limits in MB: image 25, video 512, voice 100, music 200, sfx 50, caption 5, master 4096; `retention_days` 14 | Media size limits and how long unused media is kept before a cleanup may delete it. A value that cannot be used (bad JSON, unknown name or kind, a limit not above 0, days that are not a whole number from 0 to 36500) keeps its default, is shown in Settings, and stops every cleanup until it is fixed | `studio/storage_policy.py` |
| `STUDIO_TRASH_DAYS` | 30 | Days a deleted production stays in the trash before it and its files are removed for good (1 to 3650). A value that cannot be used removes nothing by itself; Delete for good still works | `studio_deletion.py` |
| `STUDIO_GEMINI_IMAGE_MODEL` | `gemini-nano-banana-2.1` | Image model | `studio/providers/gemini.py` |
| `STUDIO_GEMINI_VIDEO_MODEL` | `gemini-omni-1.2-flash` | Video model | same |
| `STUDIO_GEMINI_VOICE_MODEL` | `gemini-3.8-flash-tts` | Voice model | same |
| `STUDIO_GEMINI_MUSIC_MODEL` | `lyria-3.5` | Music model | same |
| `XAI_API_KEY` | empty | xAI key when no vault key is sent | `studio/providers/xai.py` |
| `STUDIO_XAI_VIDEO_MODEL` | `grok-imagine-video-1.5` | xAI video model | same |
| `STUDIO_XAI_BASE_URL` | xAI API | Override the xAI endpoint | same |
| `ELEVENLABS_API_KEY` | empty | ElevenLabs key when no vault key is sent | `studio/providers/elevenlabs.py` |
| `STUDIO_ELEVENLABS_SFX_MODEL` | `eleven_text_to_sound_v3` | Sound-effects model | same |
| `STUDIO_ELEVENLABS_SFX_FORMAT`, `STUDIO_ELEVENLABS_BASE_URL` | provider defaults | Output format and endpoint | same |
| `STUDIO_SHUTDOWN_GRACE_SECONDS` | 45 | How long running work may go on after the orchestrator is told to stop. Keep it 15 s under Compose's `stop_grace_period` (60 s) | `job_keeper.py` |
| `STUDIO_JOB_LEASE_SECONDS` | 60 | How long a job counts as running without a sign of life from its process | `job_fence.py` |
| `STUDIO_JOB_HEARTBEAT_SECONDS` | 10 | How often a process renews its jobs. Keep it well under the lease | `job_keeper.py` |
| `STUDIO_JOB_SWEEP_SECONDS` | 15 | How often jobs of a process that is gone are closed | `job_keeper.py` |
| `STUDIO_UPKEEP` | `on` | `off` stops the scheduled upkeep: the daily backup, the weekly restore test, the pruning of old records, the emptying of the trash and the clean-up of finished films. All of it can still be started by hand | `studio_maintenance.py` |
| `STUDIO_UPKEEP_DELAY_SECONDS` | 180 | How long after a start the upkeep begins, so that a missed day is made up without slowing the start down | `studio_maintenance.py` |
| `STUDIO_RENDER_URL` | set by Compose to `http://render-worker:8090` | Render worker address | `studio_render.py` |
| `RENDER_WORKER_API_KEY` | placeholder in `.env.example` | Shared key between the orchestrator and the render worker | both |
| `STUDIO_LIVE_MEDIA_TESTS` | unset | `1` runs the live provider tests (costs money) | tests |

Gemini media uses the Gemini key from the request vault, then `GEMINI_API_KEY`.

### Sample mode

`STUDIO_MEDIA_PROVIDER=sample` with `RENDER_SAMPLE_CLIPS=1` on the render worker takes an idea
all the way to a finished file with picture, sound and captions, without a key and for $0. Every
text role gives a scripted answer (`studio/sample_script.py`), clips are moving test patterns
from the render worker, and stills and sounds are made in the orchestrator. The film does not
show the idea; it proves that the studio works.

- Every clip and still has SAMPLE across the middle, and the production carries
  `metadata.sample: true`, which only the studio can set.
- A sample film and a real one never mix: work on a production that was started in the other mode
  answers 409. Start a new production after switching.
- A sample film cannot be approved or delivered unless `STUDIO_ALLOW_SAMPLE_APPROVAL=1`, which is
  for tests.
- A text role without a scripted answer stops the run with an error.

## Render worker

| Env var | Default | What it does |
|---|---|---|
| `RENDER_TIMEOUT_SECONDS` | 1800 | Longest render, all its FFmpeg runs together. The orchestrator waits as long as the worker says |
| `RENDER_QUEUE` | 4 | How many renders may wait while one is running. Further ones are told to ask again, and the orchestrator does so for up to 4 hours |
| `RENDER_THREADS` | 2 | FFmpeg threads |
| `RENDER_SAMPLE_CLIPS` | off | `1` turns on `POST /sample-clip`, the test-pattern clips of sample mode. Off, the route answers 404 |
| `RENDER_MAX_INPUT_BYTES` | 1.5 GB | Largest single input file |
| `RENDER_MAX_OUTPUT_BYTES` | 2 GB | Largest master from a single-request render |
| `RENDER_MAX_JOB_BYTES` | 40 GB | Largest total input of a staged job |
| `RENDER_MAX_JOB_OUTPUT_BYTES` | 20 GB | Largest master from a staged job |
| `RENDER_JOB_TTL_SECONDS` | 21600 | How long staged job files are kept |
| `RENDER_JOBS_DIR` | the `render-jobs` volume | Where staged jobs live |
| `RENDER_C2PA_CERT_PATH`, `RENDER_C2PA_KEY_PATH` | files in `/run/c2pa` | C2PA signer; signing is on when both exist |
| `RENDER_C2PA_ALG` | `es256` | C2PA signing algorithm |
| `STUDIO_C2PA_DIR` (Compose) | `./c2pa` under `deploy/` | Host folder mounted at `/run/c2pa` |

## Text models

| Env var | Default | What it does |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini`, `openai`, `anthropic`, `ollama` or `vllm` |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | empty, `gemini-4-tiered` | Tiered routing by role: flagship → `gemini-4-carbon`, advanced → `gemini-4-neon`, economy → `gemini-helium` |
| `GEMINI_THINKING_LEVEL`, `GEMINI_TIMEOUT_SECONDS`, `GEMINI_BASE_URL` | `high`, 180, Google API | Gemini call options |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_TIMEOUT_SECONDS` | empty, `gpt-6.1-terrea`, 180 | OpenAI |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | empty, `claude-opus-5-5` | Anthropic |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama |
| `LLM_MAX_RETRIES`, `LLM_RETRY_BASE_SECONDS` | see `.env.example` | Retries with random, growing pauses |
| `LLM_RETRY_BUDGET_SECONDS` | 120 | No retry starts later than this after the first try |

Details: [LLM_DELEGATION.md](LLM_DELEGATION.md).

## API gateway

| Env var | Default | What it does |
|---|---|---|
| `AUTH_MODE` | `api_key` | `api_key`, `hybrid` or `oidc` |
| `OIDC_ISSUER_URL`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`, `OIDC_REQUIRED_ROLE`, `OIDC_OPERATOR_ROLE`, `OIDC_ENFORCE_OPERATOR_ROUTES` | empty | OIDC validation and roles |
| `API_RATE_LIMIT_PER_MINUTE`, `API_READ_RATE_LIMIT_PER_MINUTE`, `RATE_LIMIT_WINDOW_SECONDS` | 120, 600, 60 | Rate limits |
| `STUDIO_MAX_REQUEST_BYTES` | 2097152 | The largest request, in bytes. Used by the gateway, the orchestrator, the render worker and the console's proxy; more gets a 413 |
| `STUDIO_MAX_SHOT_PLAN_BYTES` | 8388608 | The same for `PUT /internal/productions/{id}/shot-plan` in the orchestrator: a 10-hour film's shot plan is about 3.4 MB |
| `RATE_LIMIT_HMAC_KEY` | required | Key for hashing rate-limit identities and the client address in the request log |
| `CORS_ALLOW_ORIGINS` | console origin | Allowed browser origins |
| `GATEWAY_STUDIO_TIMEOUT_SECONDS` | 600 | Wait for model-backed studio steps |
| `GATEWAY_MEDIA_TIMEOUT_SECONDS` | 120 | Wait for asset content |
| `GATEWAY_INTERNAL_TIMEOUT_SECONDS` | 10 | Wait for other internal calls |
| `GATEWAY_TRUST_PROXY_HEADERS` | off | Trust `X-Forwarded-*` from a reverse proxy |
| `GATEWAY_ADMIN_BYPASS` | off | Development only: skips operator auth. Never set in production |

## Console

| Env var | What it does |
|---|---|
| `MISSION_CONTROL_ADMIN_KEY` | 64 hex characters; unlock key and the vault's AES-256-GCM key |
| `MISSION_CONTROL_SESSION_SECRET`, `MISSION_CONTROL_SESSION_TTL_SECONDS`, `MISSION_CONTROL_SESSION_SECURE` | Operator session cookie |
| `OPERATOR_SESSION_BYPASS` | `true` in the base Compose file for local use, `false` in `docker-compose.prod.yaml` |
| `MISSION_CONTROL_ALLOWED_HOSTS` | Host names the console answers to (DNS-rebinding guard) |
| `MISSION_API_BASE_URL` | Gateway address for the console server (Compose: `http://api-gateway:8000`) |
| `VAULT_ADMIN_KEY` | Key for scripted vault access (`x-vault-admin-key`) |
| `VAULT_SLOT_TTL_DAYS`, `VAULT_SLOT_ROTATION_WARNING_DAYS`, `VAULT_ENFORCE_SLOT_TTL` | When a key is marked as due for a change (90 days by default). Old keys keep working unless `VAULT_ENFORCE_SLOT_TTL` is `true` |

## Orchestrator core (`Settings`)

### Infrastructure

| Field | Env var | Default | Description |
|---|---|---|---|
| `redis_url` | `REDIS_URL` | `redis://redis:6379/0` | Redis (TLS URL in `.env.example`) |
| `postgres_url` | `POSTGRES_URL` | `postgresql://postgres:postgres@postgres:5432/ulr` | PostgreSQL, usually through PgBouncer. The studio's limited account; compose makes it from `POSTGRES_APP_USER` (`studio_app`) and `POSTGRES_APP_PASSWORD` |
| `migration_postgres_url_override` | `MIGRATION_POSTGRES_URL` | empty | Direct PostgreSQL URL of the database's owner, for migrations (they need a session advisory lock, which PgBouncer transaction pooling drops), backups, restores, audit retention and the limited account's rights. Empty: one account does everything, with a warning |
| `db_pool_min_size`, `db_pool_max_size` | `DB_POOL_MIN_SIZE`, `DB_POOL_MAX_SIZE` | 2, 10 | Connection pool |
| `environment` | `ENVIRONMENT` | `development` | `production` turns on the startup guardrails below |

### Streams and protocol

| Field | Env var | Default | Description |
|---|---|---|---|
| `state_stream` | `STATE_STREAM` | `missions.state` | Redis stream for heartbeats and studio events (the name is a theFactory leftover) |
| `max_stream_len` | `MAX_STREAM_LEN` | 20000 | Stream length cap |
| `consumer_group`, `consumer_name` | `MISSION_CONSUMER_GROUP`, `MISSION_CONSUMER_NAME` | `orchestrator`, `orchestrator-{hostname}` | Protocol bus consumer identity |
| `protocol_bus_url` | `PROTOCOL_BUS_URL` | `http://protocol-bus-mcp:8090` | Protocol bus |
| `protocol_bus_api_key` | `PROTOCOL_BUS_API_KEY` (falls back to `MCP_API_KEY`) | empty | Protocol bus key |
| `protocol_bus_consumer_enabled` | `PROTOCOL_BUS_CONSUMER_ENABLED` | `true` | Start the consumer |
| `event_schema_path`, `topics_path` | `EVENT_SCHEMA_PATH`, `TOPICS_PATH` | `schemas/event.envelope.schema.json`, `protocol/topics.yaml` | Envelope schema and topic list |
| `default_priority`, `producer_name`, `intake_topic` | `DEFAULT_EVENT_PRIORITY`, `ORCHESTRATOR_PRODUCER`, `INTAKE_TOPIC` | `NORMAL`, `orchestrator`, `intake.feature_contract.created` | Envelope defaults |

### Object storage

| Field | Env var | Default | Description |
|---|---|---|---|
| `object_storage_enabled` | `OBJECT_STORAGE_ENABLED` | `true` | Media goes to the object store |
| `object_storage_endpoint` | `OBJECT_STORAGE_ENDPOINT` | `http://object-store:9000` | S3 endpoint (SeaweedFS in Compose) |
| `object_storage_access_key`, `object_storage_secret_key` | `OBJECT_STORAGE_ACCESS_KEY`, `OBJECT_STORAGE_SECRET_KEY` | empty | Credentials |
| `object_storage_bucket`, `object_storage_prefix` | `OBJECT_STORAGE_BUCKET`, `OBJECT_STORAGE_PREFIX` | `mission-audit-artifacts`, `missions` | Bucket and key prefix (names kept from theFactory so existing data stays readable) |
| `object_storage_region`, `object_storage_timeout_seconds` | `OBJECT_STORAGE_REGION`, `OBJECT_STORAGE_TIMEOUT_SECONDS` | `us-east-1`, 5.0 | |
| `object_storage_retention_days`, `object_storage_legal_hold_on_fail` | `OBJECT_STORAGE_RETENTION_DAYS`, `OBJECT_STORAGE_LEGAL_HOLD_ON_FAIL` | 90, `true` | Object Lock retention and legal hold for evidence objects |
| `object_storage_force_path_style` | `OBJECT_STORAGE_FORCE_PATH_STYLE` | `true` | Path-style URLs |
| `object_storage_require_tls` | `OBJECT_STORAGE_REQUIRE_TLS` | `false` | Refuse non-TLS endpoints (prod Compose sets `true`) |

### Auth

| Field | Env var | Default | Description |
|---|---|---|---|
| `admin_api_key` | `ORCHESTRATOR_ADMIN_API_KEY` | empty | Roles `admin`, `mutate`, `internal`, `read` |
| `internal_service_api_key` | `INTERNAL_SERVICE_API_KEY` | empty | Roles `worker`, `mutate`, `internal`, `read` |
| `readonly_api_key` | `ORCHESTRATOR_READONLY_API_KEY` | empty | Role `read` |
| `extra_api_keys` | `ORCHESTRATOR_API_KEYS` | empty | `key=role1,role2` entries separated by `;` |
| `agent_service_key_mode` | `AGENT_SERVICE_KEY_MODE` | `shared` | `strict` requires a key per role; see [AGENT_SERVICE_KEY_ISOLATION.md](AGENT_SERVICE_KEY_ISOLATION.md) |
| `provider_preflight_required` | `PROVIDER_PREFLIGHT_REQUIRED` | `false` | `/readyz` also requires a working text model provider |

### Other

| Field | Env var | Default | Description |
|---|---|---|---|
| (read by `storage_audit.py`) | `APPROVAL_HMAC_SECRET` | made by the installer | Seals and signs the activity log. Keep it: after a change, older entries can no longer be proven complete. Not set: `INTERNAL_SERVICE_API_KEY` is used |
| `audit_retention_days` | `AUDIT_RETENTION_DAYS` | 90 | Retention for audit tables (`make prune-audit`) |

`AUTO_TRANSITION_ENABLED`, `TRANSITION_STEP_SECONDS`, `INTAKE_STREAM` and
`EVENT_DRIVEN_CONTROL_PLANE_ENABLED` are still parsed but nothing uses them since the mission
pipeline was removed.

### Startup guardrails

| Condition | Result |
|---|---|
| `ENVIRONMENT=production` and no API key configured | `load_settings()` raises; the orchestrator does not start |
| `ENVIRONMENT=production` and `AGENT_SERVICE_KEY_MODE=shared` | A warning is logged |
| `ENVIRONMENT=production` with the default object-store access key | `load_settings()` raises |
| Any `ENVIRONMENT` but `development`, `dev`, `local` or `test`, with a default or well-known password or key | The orchestrator, gateway and protocol bus do not start and name the settings (`shared_runtime/known_secrets.py`) |

## Observability

| Env var | What it does |
|---|---|
| `OTEL_TRACING_ENABLED`, `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`, `OTEL_SAMPLING_RATIO` | Tracing to Jaeger; see [TRACING.md](TRACING.md) |
| `LOG_LEVEL`, `LOG_FORMAT` | Logging. The request log and the activity log's own lines are written at every level |
| `PAGER_WEBHOOK_URL`, `GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD` | Monitoring stack |

## Less common settings

These have working defaults. Most are not in `.env.example`; to change one in Docker, add it to
the service's `environment` in Compose as well.

| Env var | Default | What it does | Service |
|---|---|---|---|
| `ORCHESTRATOR_URL`, `API_GATEWAY_URL` | `http://orchestrator:8001`, `http://api-gateway:8000` | Where the gateway finds the orchestrator, and the dashboard finds the gateway | gateway, dashboard |
| `OIDC_ALLOWED_ALGORITHMS`, `OIDC_LEEWAY_SECONDS` | `RS256`, 60 | Accepted token algorithms and clock tolerance | gateway |
| `OIDC_ROLE_CLAIMS`, `OIDC_SCOPE_CLAIMS` | `roles,role,permissions`, `scope,scp` | Token claims that carry roles and scopes | gateway |
| `OIDC_STRICT_CLAIMS`, `OIDC_REQUIRED_TENANT`, `OIDC_SHARED_SECRET` | `false`, empty, empty | Stricter claim checks, one allowed tenant, secret for shared-key tokens | gateway |
| `INTERNAL_MTLS_ENABLED`, `INTERNAL_MTLS_CA_CERT`, `INTERNAL_MTLS_CLIENT_CERT`, `INTERNAL_MTLS_CLIENT_KEY` | `false`, empty | Client certificates on internal calls | gateway |
| `LIVE_STREAM_BLOCK_MS`, `LIVE_STREAM_COUNT`, `LIVE_STREAM_KEEPALIVE_SECONDS` | 5000, 50, 15 | Live update stream: wait, batch size and keepalive | gateway |
| `PROMPT_GUARD_BLOCK_LEVEL` | `high` | Risk level at which the prompt-injection guard refuses a text | orchestrator |
| `PROMPT_GUARD_BLOCK_ENABLED`, `LLM_SAFETY_BLOCK_ENABLED` | `true`, `false` | Whether the model layer blocks flagged prompts and unsafe output | orchestrator |
| `PROMPT_INTEGRITY_ENFORCED` | `false` | Refuse prompt asset files that have no integrity record (theStudio ships no prompt files) | orchestrator |
| `OPENAI_BASE_URL`, `ANTHROPIC_BASE_URL`, `ANTHROPIC_VERSION` | provider defaults | Provider endpoints and API version | orchestrator |
| `ANTHROPIC_TIMEOUT_SECONDS`, `OLLAMA_TIMEOUT_SECONDS` | 180, 60 | Call timeouts | orchestrator |
| `GEMINI_GROUNDING_ENABLED` | `true` | Google Search grounding for Gemini calls that ask for it | orchestrator |
| `AGENT_HEARTBEAT_INTERVAL_SECONDS`, `AGENT_HEARTBEAT_STALE_SECONDS` | 5, 45 | Heartbeat rate, and when a role counts as stale | orchestrator |
| `ALERT_ACK_TTL_SECONDS` | 86400 | How long an acknowledged alert stays quiet | orchestrator |
| `AGENT_SERVICE_API_KEYS` | empty | Per-role service keys in one value | orchestrator |
| `MCP_PORT`, `MAX_MESSAGE_BYTES`, `MAX_RECIPIENTS`, `MCP_BACKPRESSURE_LIMIT` | 8090, 1048576, 32, 10000 | Port and message limits | protocol bus |
| `MCP_DEDUP_TTL_SECONDS`, `MCP_REPLAY_TTL_SECONDS`, `MCP_MESSAGE_TTL_SECONDS` | 300, 300, 3600 | Duplicate and replay windows, message lifetime | protocol bus |
| `AGENT_HMAC_SIGNING_ENABLED`, `AGENT_HMAC_MAX_AGE_SECONDS` | `false`, 60 | Signed agent messages and their maximum age | protocol bus |

## Production checklist

- [ ] `ENVIRONMENT=production`
- [ ] Every `CHANGE_ME_*` replaced, and `OPERATOR_SESSION_BYPASS=false`
- [ ] `AGENT_SERVICE_KEY_MODE=strict` with per-role keys (`make agent-keys`)
- [ ] `MIGRATION_POSTGRES_URL` points straight at PostgreSQL
- [ ] `OBJECT_STORAGE_REQUIRE_TLS=true` with an `https://` endpoint
- [ ] `STUDIO_MONTHLY_CAP_USD` set
- [ ] `GATEWAY_ADMIN_BYPASS` unset

## Related

- [ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md), [STORAGE_LAYER.md](STORAGE_LAYER.md),
  [LLM_DELEGATION.md](LLM_DELEGATION.md), [OBSERVABILITY_STACK.md](OBSERVABILITY_STACK.md)
