# Settings Reference

Document number: TS-3.04
Document version: 3.1
Last updated: 2026-12-26
Status: Canonical
Audience: Operators and developers

Every setting theStudio reads. Values come from `.env` (see [`../.env.example`](../.env.example))
through Docker Compose; the installed app keeps them in `backend.env`. After changing one, start
the services again, for example
`docker compose --env-file .env -f deploy/docker-compose.yaml up -d`.

The tables are made from `shared_runtime/settings_catalog.py`, where each setting is defined
once, by `python scripts/generate_settings_docs.py`. Do not edit them here. Every service reads
its settings through `shared_runtime/config.py`; `os.getenv` anywhere else fails the tests.

"From `.env`: no" means that no Compose file passes the setting on. It counts when the service
runs outside Docker; in Docker, add it to the service's `environment` first.

## A value that can't be used

Every service checks its settings when it starts. For each one it can't use, it writes a warning
that names the setting, its value (never a secret's) and what is used instead, for example:

> setting STUDIO_COMPARE_TAKES is "sometimes": it must be one of off, sample, all. The default
> is used (off).

- **Settings, Settings check** in the console shows the ones of the orchestrator, the gateway and
  the console itself.
  The diagnostic bundle has them too.
- `python scripts/check_env.py` (part of `make up`) and the desktop app's log also name a
  `STUDIO_...` setting that nobody reads, with the one that was probably meant. Compose does not
  pass such a name on, so the services never see it.
- **In staging and production the service does not start** with a value it can't use.
- `STUDIO_STRICT_SETTINGS=on` does the same in development. CI has it on. The next release turns
  it on by default: the one place to change is its default in `settings_catalog.py`. `off` is
  then the way back, for one more release.
- **The desktop app always starts**, whatever that switch says: a bad value must never lock a
  person out of their films. It uses the default and says so in the console.

An empty value counts as not set. A number outside its range becomes the nearest allowed one,
unless the table says otherwise. On and off can be written `1`, `true`, `yes`, `on` and `0`,
`false`, `no`, `off`.

## Environments

<!-- settings: Environment -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `ENVIRONMENT` | `development`, `desktop`, `staging`, `production` | `development` | Where this runs: `development`, `desktop` (the installed app), `staging` or `production`. See [Environments](#environments). A bad value: counted as production, the strictest | orchestrator, api-gateway, protocol-bus-mcp, render-worker, dashboard, console | yes | 2.3.0 |
| `STUDIO_STRICT_SETTINGS` | on or off | `off` | `on` makes a service stop at the start when a setting has a value it can't use, instead of warning and using the default. Staging and production always do, the desktop app never does. The release after this one turns it on | orchestrator, api-gateway, protocol-bus-mcp, render-worker, dashboard, console | yes | 2.5.0 |
| `APP_COMMIT` | text | `unknown` (Docker: `unknown`) | The git commit an image was built from. Written into the image; not set by hand | orchestrator, api-gateway, protocol-bus-mcp, render-worker, dashboard, compose | yes | 2.4.0 |
<!-- /settings -->

| | `development` | `desktop` | `staging`, `production` |
|---|---|---|---|
| Who sets it | `.env.example`, CI | the installed app, also in an older `backend.env` that says `development` or nothing | the overlay in `deploy/` |
| A default or well-known password | allowed | a warning; the app makes a new one by itself at its start | the service does not start |
| `RATE_LIMIT_HMAC_KEY`, `MCP_API_KEY`, `RENDER_WORKER_API_KEY`, `APPROVAL_HMAC_SECRET`, `INTERNAL_SERVICE_API_KEY` or the object store's password is missing | allowed | the app fills them in | the service does not start |
| Sample mode, `dry-run`, `STUDIO_ALLOW_SAMPLE_APPROVAL`, `RENDER_SAMPLE_CLIPS` | allowed | allowed | refused |
| `GATEWAY_ADMIN_BYPASS`, `*` in `CORS_ALLOW_ORIGINS`, `OIDC_ENFORCE_OPERATOR_ROUTES=off` or no `OIDC_AUDIENCE` with tokens | allowed | allowed | refused |
| `OPERATOR_SESSION_BYPASS` in the console | allowed | allowed | the console does not start |
| A value that can't be used | a warning | a warning | the service does not start |

`dev`, `local`, `test` and an empty value mean `development`, `prod` means `production` and
`stage` means `staging`. Any other name counts as production, so that a typing mistake never
opens a server up. `ARTIFACT_SIGNING_KEY_SOURCE=mounted` is asked for in production only.

## Temporary switches

A switch in `shared_runtime/flags.py` turns something new or under trial on or off for a while.
It has an owner and an end date, and the tests fail after that date, so it can't stay by
accident. The console lists them under Settings, Settings check. Now there are three:
`STUDIO_STRICT_SETTINGS`, `STUDIO_COLOR_MATCH` and `LLM_SAFETY_BLOCK_ENABLED`, until 2027-06-30.

## Studio

<!-- settings: Studio -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `STUDIO_MEDIA_PROVIDER` | `gemini`, `dry-run`, `sample` | `gemini` | `gemini`, `dry-run` (placeholder media, no network, no cost) or `sample` (a finished film of test patterns marked SAMPLE; no key, no cost; needs `RENDER_SAMPLE_CLIPS=1`). See [Sample mode](#sample-mode). Staging and production take `gemini` only | orchestrator | yes | 2.3.0 |
| `STUDIO_ALLOW_SAMPLE_APPROVAL` | on or off | `off` | `1` lets a sample film be approved and delivered. For tests only | orchestrator | yes | 2.5.0 |
| `STUDIO_MONTHLY_CAP_USD` | an amount in USD, like 200 | no cap | Most the studio may spend in a calendar month, across productions, writing and review calls included. A bad value: nothing is generated until it is fixed | orchestrator | yes | 2.3.0 |
| `STUDIO_RATES_JSON` | JSON object | built-in rates | Planning rates for estimates. Keys: `video_per_second` (0.11, at 1080p), `xai_video_per_second` (0.25, at 1080p), `xai_video_720p_per_second` (0.14), `image_per_item` (0.04), `voice_per_second` (0.001), `music_per_item` (0.08), `music_per_second` (0), `sfx_per_item` (0.06), `sfx_per_second` (0.009), `qc_per_second` (0.01), `llm_flat` (1.0), `llm_per_shot` (0.15), `retake_factor` (1.5) | orchestrator | yes | 2.3.0 |
| `STUDIO_VIDEO_ROUTES` | pairs like photoreal=gemini,animation=xai with the shot types dialogue, long, vfx, photoreal, stylized and animation | `dialogue`, `photoreal`, `stylized` → gemini; `long`, `vfx`, `animation` → xai | Shot type to video provider, as `type=provider,...`. xAI routes need an xAI key. A bad value: the pairs that can't be read are left out | orchestrator | yes | 2.3.0 |
| `STUDIO_COMPARE_TAKES` | `off`, `sample`, `all` | `off` | `off`, `sample` (first shot of each scene) or `all`: alternate takes on the second video model for Creative QC to compare. A production's `metadata.compare_models` wins | orchestrator | yes | 2.3.0 |
| `STUDIO_COLOR_MATCH` | on or off | `on` | Evens out small color differences between shots of one place in the render | orchestrator | yes | 2.3.0 |
| `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS` | on or off | `off` | `1` lets a prompt go to a paid provider on the phrase screen alone when no model can review it | orchestrator | yes | 2.3.0 |
| `STUDIO_ALLOW_UNREVIEWED_QC` | on or off | `off` | `1` lets shots Creative QC could not review pass | orchestrator | yes | 2.3.0 |
| `STUDIO_BACKUP_DIR` | text | `/app/output/backups` | Where backups are written inside the orchestrator container. It must be writable: an update of existing data does not start without its backup | orchestrator | no | 2.3.0 |
| `STUDIO_OUTPUT_HOST_ROOT` | text | empty | Where `/app/output` is on the PC, for the console to show. Compose sets it | orchestrator | no | 2.4.0 |
| `STUDIO_STORAGE_POLICY_JSON` | JSON object | image 25, video 512, voice 100, music 200, sfx 50, caption 5, master 4096; 14 days | Media size limits in MB per kind (`limits_mb`) and the days unused media is kept before a cleanup may delete it (`retention_days`). A bad value: the parts that can't be used keep their default, and no cleanup runs until it is fixed | orchestrator | yes | 2.3.0 |
| `STUDIO_TRASH_DAYS` | whole number, 1 to 3650 | `30` | Days a deleted production stays in the trash before it and its files are removed for good. A bad value: nothing in the trash is removed by itself until it is fixed | orchestrator | yes | 2.5.0 |
| `STUDIO_GEMINI_IMAGE_MODEL` | text | `gemini-nano-banana-2.1` | Image model | orchestrator | yes | 2.3.0 |
| `STUDIO_GEMINI_VIDEO_MODEL` | text | `gemini-omni-1.2-flash` | Video model | orchestrator | yes | 2.3.0 |
| `STUDIO_GEMINI_VOICE_MODEL` | text | `gemini-3.8-flash-tts` | Voice model | orchestrator | yes | 2.3.0 |
| `STUDIO_GEMINI_MUSIC_MODEL` | text | `lyria-3.5` | Music model | orchestrator | yes | 2.3.0 |
| `XAI_API_KEY` | secret | empty | xAI key when no vault key is sent | orchestrator | yes | 2.3.0 |
| `STUDIO_XAI_VIDEO_MODEL` | text | `grok-imagine-video-1.5` | xAI video model | orchestrator | yes | 2.3.0 |
| `STUDIO_XAI_BASE_URL` | text | `https://api.grok.com/v1` | Override the xAI endpoint | orchestrator | no | 2.3.0 |
| `ELEVENLABS_API_KEY` | secret | empty | ElevenLabs key when no vault key is sent | orchestrator | yes | 2.3.0 |
| `STUDIO_ELEVENLABS_SFX_MODEL` | text | `eleven_text_to_sound_v3` | Sound-effects model | orchestrator | no | 2.3.0 |
| `STUDIO_ELEVENLABS_SFX_FORMAT` | text | `mp3_44100_128` | Sound-effects output format | orchestrator | no | 2.3.0 |
| `STUDIO_ELEVENLABS_BASE_URL` | text | `https://api.elevenlabs.io/v1` | Override the ElevenLabs endpoint | orchestrator | no | 2.3.0 |
| `STUDIO_SHUTDOWN_GRACE_SECONDS` | number, 0 or more | `45` | How long running work may go on after the orchestrator is told to stop. Keep it 15 s under Compose's `stop_grace_period` (60 s) | orchestrator | yes | 2.5.0 |
| `STUDIO_JOB_LEASE_SECONDS` | number, 1 or more | `60` | How long a job counts as running without a sign of life from its process | orchestrator | yes | 2.5.0 |
| `STUDIO_JOB_HEARTBEAT_SECONDS` | number, 0.1 or more | `10` | How often a process renews its jobs. Keep it well under the lease | orchestrator | yes | 2.5.0 |
| `STUDIO_JOB_SWEEP_SECONDS` | number, 0.1 or more | `15` | How often jobs of a process that is gone are closed | orchestrator | yes | 2.5.0 |
| `STUDIO_UPKEEP` | on or off | `on` | `off` stops the scheduled upkeep: the daily backup, the weekly restore test, the pruning of old records, the emptying of the trash and the clean-up of finished films. All of it can still be started by hand | orchestrator | yes | 2.5.0 |
| `STUDIO_UPKEEP_DELAY_SECONDS` | number, 0 or more | `180` | How long after a start the upkeep begins, so that a missed day is made up without slowing the start down | orchestrator | yes | 2.5.0 |
| `STUDIO_RENDER_URL` | an address that starts with http:// or https:// | empty (Docker: `http://render-worker:8090`) | Render worker address. Compose sets it to `http://render-worker:8090`. A bad value: it is used as it is, and rendering fails | orchestrator | yes | 2.3.0 |
| `RENDER_WORKER_API_KEY` | secret | empty | Shared key between the orchestrator and the render worker | orchestrator, render-worker | yes | 2.3.0 |
<!-- /settings -->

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
- Staging and production refuse sample mode and `dry-run`: the services do not start.
- A text role without a scripted answer stops the run with an error.

## Render worker

<!-- settings: Render worker -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `RENDER_TIMEOUT_SECONDS` | whole number, 1 or more | `1800` | Longest render, all its FFmpeg runs together. The orchestrator waits as long as the worker says | render-worker | yes | 2.3.0 |
| `RENDER_QUEUE` | whole number, 1 or more | `4` | How many renders may wait while one is running. Further ones are told to ask again, and the orchestrator does so for up to 4 hours | render-worker | yes | 2.5.0 |
| `RENDER_THREADS` | whole number, 1 or more | `2` | FFmpeg threads | render-worker | yes | 2.3.0 |
| `RENDER_SAMPLE_CLIPS` | on or off | `off` | `1` turns on `POST /sample-clip`, the test-pattern clips of sample mode. Off, the route answers 404. Staging and production refuse it | render-worker | yes | 2.5.0 |
| `RENDER_MAX_INPUT_BYTES` | whole number, 1 or more | `1500000000` | Largest single input file | render-worker | yes | 2.3.0 |
| `RENDER_MAX_OUTPUT_BYTES` | whole number, 1 or more | `2000000000` | Largest master from a single-request render | render-worker | yes | 2.3.0 |
| `RENDER_MAX_JOB_BYTES` | whole number, 1 or more | `40000000000` | Largest total input of a staged job | render-worker | yes | 2.3.0 |
| `RENDER_MAX_JOB_OUTPUT_BYTES` | whole number, 1 or more | `20000000000` | Largest master from a staged job | render-worker | yes | 2.3.0 |
| `RENDER_JOB_TTL_SECONDS` | whole number, 1 or more | `21600` | How long staged job files are kept | render-worker | no | 2.3.0 |
| `RENDER_JOBS_DIR` | text | a temporary folder | Where staged jobs live. Compose sets the `render-jobs` volume | render-worker | no | 2.3.0 |
| `RENDER_C2PA_CERT_PATH` | text | `/run/c2pa/chain.pem` | C2PA certificate chain; signing is on when it and the key exist | render-worker | no | 2.3.0 |
| `RENDER_C2PA_KEY_PATH` | text | `/run/c2pa/key.pem` | C2PA signing key file | render-worker | no | 2.3.0 |
| `RENDER_C2PA_ALG` | `es256`, `es384`, `ps256`, `ed25519` | `es256` | C2PA signing algorithm. A bad value: masters are not signed | render-worker | yes | 2.3.0 |
| `STUDIO_C2PA_DIR` | text | `./c2pa` | Host folder mounted at `/run/c2pa`, under `deploy/` by default | compose, desktop | yes | 2.3.0 |
| `RENDER_TMP_SIZE` | text | `6g` | Memory for the worker's `/tmp` | compose | yes | 2.3.0 |
| `RENDER_MEM_LIMIT` | text | `3g` | Memory limit of the container | compose | yes | 2.3.0 |
| `RENDER_CPUS` | text | `2.0` | CPU limit of the container | compose | yes | 2.3.0 |
<!-- /settings -->

## Text models

<!-- settings: Text models -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `LLM_PROVIDER` | `auto`, `gemini`, `openai`, `anthropic`, `ollama`, `vllm` | empty (Docker: `gemini`) | The provider of the text models. Empty or `auto`: OpenAI when it is the only one with a key, else Gemini | orchestrator | yes | 2.3.0 |
| `GEMINI_API_KEY` | secret | empty | Gemini key when no vault key is sent | orchestrator | yes | 2.3.0 |
| `GOOGLE_API_KEY` | secret | empty | Other name for the Gemini key, for the provider check only | orchestrator | no | 2.3.0 |
| `GEMINI_MODEL` | text | empty (Docker: `gemini-4-tiered`) | `gemini-4-tiered` or empty: by role, flagship → `gemini-4-carbon`, advanced → `gemini-4-neon`, economy → `gemini-helium`. A model id: that model for all | orchestrator | yes | 2.3.0 |
| `GEMINI_THINKING_LEVEL` | `minimal`, `low`, `medium`, `high` | `high` | Gemini thinking level | orchestrator | yes | 2.3.0 |
| `GEMINI_TIMEOUT_SECONDS` | number, 1 or more | `180` | Gemini call timeout | orchestrator | yes | 2.3.0 |
| `GEMINI_BASE_URL` | text | `https://generativelanguage.googleapis.com/v1beta` | Gemini endpoint, also for the console's key test | orchestrator, console | yes | 2.3.0 |
| `GEMINI_API_BASE` | text | `https://generativelanguage.googleapis.com/v1beta` | Gemini endpoint for the provider check | orchestrator | no | 2.3.0 |
| `GEMINI_GROUNDING_ENABLED` | on or off | `on` | Google Search grounding for Gemini calls that ask for it | orchestrator | yes | 2.3.0 |
| `OPENAI_API_KEY` | secret | empty | OpenAI key when no vault key is sent | orchestrator | yes | 2.3.0 |
| `OPENAI_MODEL` | text | by the role's tier (Docker: `gpt-6.1-terrea`) | OpenAI model | orchestrator | yes | 2.3.0 |
| `OPENAI_TIMEOUT_SECONDS` | number, 1 or more | `180` | OpenAI call timeout | orchestrator | yes | 2.3.0 |
| `OPENAI_BASE_URL` | text | `https://api.openai.com/v1` | OpenAI endpoint, also for the console's key test | orchestrator, console | yes | 2.3.0 |
| `ANTHROPIC_API_KEY` | secret | empty | Anthropic key when no vault key is sent | orchestrator | yes | 2.3.0 |
| `ANTHROPIC_MODEL` | text | empty (Docker: `claude-opus-5-5`) | Anthropic model | orchestrator | yes | 2.3.0 |
| `ANTHROPIC_TIMEOUT_SECONDS` | number, 1 or more | `180` | Anthropic call timeout | orchestrator | yes | 2.3.0 |
| `ANTHROPIC_BASE_URL` | text | `https://api.anthropic.com/v1` | Anthropic endpoint, also for the console's key test | orchestrator, console | yes | 2.3.0 |
| `ANTHROPIC_VERSION` | text | `2023-06-01` | Anthropic API version | orchestrator, console | yes | 2.3.0 |
| `OLLAMA_BASE_URL` | text | `http://localhost:11434` | Local Ollama | orchestrator | no | 2.3.0 |
| `OLLAMA_TIMEOUT_SECONDS` | number, 1 or more | `60` | Ollama call timeout | orchestrator | no | 2.3.0 |
| `LLM_MAX_RETRIES` | whole number | `3` | Tries again after a passing error | orchestrator | no | 2.3.0 |
| `LLM_RETRY_BASE_SECONDS` | number, 0 or more | `1.0` | First pause before trying again; later ones grow | orchestrator | yes | 2.3.0 |
| `LLM_RETRY_BUDGET_SECONDS` | number, 0 or more | `120` | No retry starts later than this after the first try | orchestrator | yes | 2.5.0 |
| `PROMPT_GUARD_BLOCK_ENABLED` | on or off | `on` | Whether prompts flagged as injection are blocked before they reach a model | orchestrator | yes | 2.3.0 |
| `PROMPT_GUARD_BLOCK_LEVEL` | `low`, `medium`, `high`, `critical` | `high` | Risk level at which the prompt-injection guard refuses a text | orchestrator | yes | 2.3.0 |
| `LLM_SAFETY_BLOCK_ENABLED` | on or off | `off` | Whether model answers flagged as unsafe are blocked instead of only noted | orchestrator | yes | 2.3.0 |
| `PROMPT_INTEGRITY_ENFORCED` | on or off | `off` | Refuse prompt asset files that have no integrity record (theStudio ships no prompt files) | orchestrator | no | 2.3.0 |
| `PROVIDER_PREFLIGHT_REQUIRED` | on or off | `off` | `/readyz` also requires a working text model provider | orchestrator | yes | 2.3.0 |
<!-- /settings -->

Details: [LLM_DELEGATION.md](LLM_DELEGATION.md).

## API gateway

<!-- settings: API gateway -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `AUTH_MODE` | `api_key`, `hybrid`, `oidc` | `api_key` | How callers prove who they are. A bad value: the gateway does not start | api-gateway | yes | 2.3.0 |
| `OIDC_ISSUER_URL` | text | empty | OIDC issuer; `AUTH_MODE=oidc` needs it | api-gateway | yes | 2.3.0 |
| `OIDC_AUDIENCE` | text | empty | Audience a token must have. Staging and production need it with `hybrid` or `oidc` | api-gateway | yes | 2.3.0 |
| `OIDC_JWKS_URL` | text | empty | Where the issuer's public keys are | api-gateway | yes | 2.3.0 |
| `OIDC_SHARED_SECRET` | secret | empty | Secret for shared-key tokens | api-gateway | yes | 2.3.0 |
| `OIDC_REQUIRED_ROLE` | text | `mutate` | Role that may change things | api-gateway | yes | 2.3.0 |
| `OIDC_OPERATOR_ROLE` | text | `observe` | Role that may look | api-gateway | yes | 2.3.0 |
| `OIDC_ENFORCE_OPERATOR_ROUTES` | on or off | `on` | Ask for a token on operator routes too. Can't be off in staging and production with `hybrid` or `oidc` | api-gateway | yes | 2.3.0 |
| `OIDC_ROLE_CLAIMS` | text | `roles,role,permissions` | Token claims that carry roles | api-gateway | yes | 2.3.0 |
| `OIDC_SCOPE_CLAIMS` | text | `scope,scp` | Token claims that carry scopes | api-gateway | yes | 2.3.0 |
| `OIDC_ALLOWED_ALGORITHMS` | text | `RS256` (Docker: `RS256,HS256`) | Accepted token algorithms. Never `HS256` together with a JWKS | api-gateway | yes | 2.3.0 |
| `OIDC_LEEWAY_SECONDS` | number, 0 or more | `60` | Clock tolerance | api-gateway | yes | 2.3.0 |
| `OIDC_STRICT_CLAIMS` | on or off | `off` | Stricter claim checks | api-gateway | no | 2.3.0 |
| `OIDC_REQUIRED_TENANT` | text | empty | The one allowed tenant | api-gateway | no | 2.3.0 |
| `API_RATE_LIMIT_PER_MINUTE` | whole number | `120` | Requests that change something, per caller and window | api-gateway | yes | 2.3.0 |
| `API_READ_RATE_LIMIT_PER_MINUTE` | whole number | 600, or five times the other limit when that is more | Requests that only read, counted apart | api-gateway | yes | 2.3.0 |
| `RATE_LIMIT_WINDOW_SECONDS` | whole number, 1 or more | `60` | Length of the rate-limit window | api-gateway | no | 2.3.0 |
| `RATE_LIMIT_HMAC_KEY` | secret | empty | Key for hashing rate-limit identities and the client address in the request log. Staging and production need it | api-gateway | yes | 2.3.0 |
| `STUDIO_MAX_REQUEST_BYTES` | whole number, 1 or more | `2097152` | The largest request, in bytes. Used by the gateway, the orchestrator, the render worker and the console's proxy; more gets a 413 | api-gateway, orchestrator, render-worker, protocol-bus-mcp, console | yes | 2.5.0 |
| `STUDIO_MAX_SHOT_PLAN_BYTES` | whole number, 1 or more | `8388608` | The same for `PUT /internal/productions/{id}/shot-plan` in the orchestrator: a 10-hour film's shot plan is about 3.4 MB | orchestrator | yes | 2.5.0 |
| `CORS_ALLOW_ORIGINS` | text | `http://localhost:3200` | Allowed browser origins, with commas between them. No `*` in staging and production | api-gateway | yes | 2.3.0 |
| `GATEWAY_STUDIO_TIMEOUT_SECONDS` | number, 1 or more | `600` | Wait for model-backed studio steps | api-gateway | yes | 2.3.0 |
| `GATEWAY_MEDIA_TIMEOUT_SECONDS` | number, 5 or more | `120` | Wait for asset content | api-gateway | yes | 2.3.0 |
| `GATEWAY_INTERNAL_TIMEOUT_SECONDS` | number, 1 or more | `10` | Wait for other internal calls | api-gateway | no | 2.3.0 |
| `GATEWAY_TRUST_PROXY_HEADERS` | on or off | `off` | Trust `X-Forwarded-*` from a reverse proxy | api-gateway | no | 2.3.0 |
| `GATEWAY_ADMIN_BYPASS` | on or off | `off` | Development only: skips operator auth. Staging and production refuse it | api-gateway | no | 2.3.0 |
| `ORCHESTRATOR_URL` | an address that starts with http:// or https:// | `http://orchestrator:8001` | Where the gateway finds the orchestrator | api-gateway, tools | no | 2.3.0 |
| `API_GATEWAY_URL` | an address that starts with http:// or https:// | `http://api-gateway:8000` | Where the dashboard finds the gateway | dashboard | no | 2.3.0 |
| `INTERNAL_MTLS_ENABLED` | on or off | `off` | Client certificates on internal calls | api-gateway | no | 2.3.0 |
| `INTERNAL_MTLS_CA_CERT` | text | empty | File of the certificate authority | api-gateway | no | 2.3.0 |
| `INTERNAL_MTLS_CLIENT_CERT` | text | empty | File of the client certificate | api-gateway | no | 2.3.0 |
| `INTERNAL_MTLS_CLIENT_KEY` | text | empty | File of the client key | api-gateway | no | 2.3.0 |
| `LIVE_STREAM_BLOCK_MS` | whole number, 1 or more | `5000` | Live update stream: longest wait for news | api-gateway | no | 2.3.0 |
| `LIVE_STREAM_COUNT` | whole number, 1 or more | `50` | Live update stream: batch size | api-gateway | no | 2.3.0 |
| `LIVE_STREAM_KEEPALIVE_SECONDS` | number, 1 or more | `15` | Live update stream: keepalive | api-gateway | no | 2.3.0 |
<!-- /settings -->

## Console

<!-- settings: Console -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `MISSION_CONTROL_ADMIN_KEY` | secret | empty | 64 hex characters; unlock key and the vault's AES-256-GCM key | console | yes | 2.3.0 |
| `MISSION_CONTROL_SESSION_SECRET` | secret | empty | Signs the operator's session cookie | console | yes | 2.3.0 |
| `MISSION_CONTROL_SESSION_TTL_SECONDS` | whole number, 1 to 604800 | `28800` | How long a session lasts | console | yes | 2.3.0 |
| `MISSION_CONTROL_SESSION_SECURE` | on or off | on in a production build | Send the session cookie over HTTPS only | console | yes | 2.3.0 |
| `OPERATOR_SESSION_BYPASS` | on or off | `off` (Docker: `true`) | Start unlocked. `true` in the base Compose file for local use. Staging and production refuse it | console | yes | 2.3.0 |
| `MISSION_CONTROL_BYPASS_AUTH` | on or off | `off` | Older name of `OPERATOR_SESSION_BYPASS` | console | no | 2.3.0 |
| `MISSION_CONTROL_ALLOWED_HOSTS` | text | empty | Host names the console answers to (DNS-rebinding guard) | console | yes | 2.3.0 |
| `MISSION_CONTROL_DESKTOP_TOKEN` | secret | empty | Proves that a request comes from the desktop app's window. Made at every start | console | no | 2.3.0 |
| `MISSION_API_BASE_URL` | text | `http://127.0.0.1:8200` | Gateway address for the console server (Compose: `http://api-gateway:8000`) | console | no | 2.3.0 |
| `NEXT_PUBLIC_API_BASE_URL` | text | `http://localhost:8200` | Gateway address for the browser | console | no | 2.3.0 |
| `NEXT_PUBLIC_API_PROXY_BASE_URL` | text | empty | Address the browser's calls go to instead of the console's own proxy | console | no | 2.3.0 |
| `NEXT_PUBLIC_APP_VERSION` | text | empty | Version shown in the console; the build writes it | console | no | 2.3.0 |
| `VAULT_ADMIN_KEY` | secret | empty | Key for scripted vault access (`x-vault-admin-key`) | console | yes | 2.3.0 |
| `VAULT_DATA_PATH` | text | `~/.thestudio/vault.json` | File with the saved keys | console | no | 2.3.0 |
| `VAULT_SLOT_TTL_DAYS` | number, 1 or more | `90` | After how many days a key is marked as due for a change. Old keys keep working unless `VAULT_ENFORCE_SLOT_TTL` is `true` | console | no | 2.3.0 |
| `VAULT_SLOT_TTL_SECONDS` | number, 0 or more | `0` | The same in seconds; above 0 it wins | console | no | 2.3.0 |
| `VAULT_SLOT_ROTATION_WARNING_DAYS` | number, 1 or more | `14` | How many days before that the console starts to say so | console | no | 2.3.0 |
| `VAULT_SLOT_ROTATION_WARNING_SECONDS` | number, 0 or more | `0` | The same in seconds; above 0 it wins | console | no | 2.3.0 |
| `VAULT_ENFORCE_SLOT_TTL` | on or off | `off` | Stop using keys that are too old | console | no | 2.3.0 |
| `VAULT_ADDR` | text | empty | HashiCorp Vault address, to keep the keys there | console | no | 2.3.0 |
| `VAULT_TOKEN` | secret | empty | HashiCorp Vault token | console | no | 2.3.0 |
| `VAULT_ROLE_ID` | secret | empty | HashiCorp Vault AppRole id | console | no | 2.3.0 |
| `VAULT_SECRET_ID` | secret | empty | HashiCorp Vault AppRole secret | console | no | 2.3.0 |
| `VAULT_NAMESPACE` | text | empty | HashiCorp Vault namespace | console | no | 2.3.0 |
| `VAULT_KV_MOUNT` | text | `secret` | HashiCorp Vault KV mount | console | no | 2.3.0 |
| `VAULT_KV_PREFIX` | text | `thefactory/mission-control` | HashiCorp Vault path of the keys | console | no | 2.3.0 |
<!-- /settings -->

## Desktop app

<!-- settings: Desktop app -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `STUDIO_USE_LOCAL_IMAGES` | on or off | `off` | `1` uses the images built on this PC, whatever build they are of | desktop | no | 2.4.0 |
| `MISSION_CONTROL_GATEWAY_READYZ_URL` | text | `http://localhost:8200/readyz` | Address the app asks whether the services are ready | desktop | no | 2.3.0 |
| `MISSION_OUTPUT_ROOT` | text | empty | Folder with delivered films; the app sets it | desktop | no | 2.3.0 |
| `ELECTRON_DEV` | on or off | `off` | Run the app against `npm run dev` | desktop | no | 2.3.0 |
| `ELECTRON_E2E` | on or off | `off` | The app runs under Playwright | desktop | no | 2.3.0 |
| `MISSION_OUTPUT_HOST_ROOT` | text | `../output` | Host folder mounted at `/app/output`; the app sets it | compose, desktop | yes | 2.3.0 |
| `COMPOSE_PROJECT_DIR` | text | empty | The app's `deploy` folder; it sets it | desktop | no | 2.3.0 |
| `FACTORY_IMAGE_TAG` | text | `latest` | Release of the images; the app sets its own version at every start | compose, desktop | yes | 2.3.0 |
| `FACTORY_IMAGE_REGISTRY` | text | `ghcr.io/kherrera6219` | Registry of the images | compose, desktop | yes | 2.3.0 |
<!-- /settings -->

### After an update

`backend.env` and `backend.secrets` in the app's data folder belong to the person. At its first
start a new version changes them only like this (`electron/settings-upgrade.ts`):

- settings that are new get their default; a new password gets a random value;
- settings nothing reads any more are taken out;
- `ENVIRONMENT` becomes `desktop` when it said `development` or nothing;
- everything else, passwords and own changes above all, stays as it was.

The files as they were are kept beside them as `backend.env.before-<version>` and
`backend.secrets.before-<version>`. When the update of the file fails, nothing is changed, the
app says so and starts with the old file.

## Orchestrator: database and messages

<!-- settings: Orchestrator: database and messages -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `REDIS_URL` | secret | `redis://redis:6379/0` | Redis. Compose makes it, with TLS, from `REDIS_PASSWORD` | orchestrator, api-gateway, protocol-bus-mcp | no | 2.3.0 |
| `POSTGRES_URL` | secret | `postgresql://postgres:postgres@postgres:5432/ulr` | PostgreSQL, usually through PgBouncer. The studio's limited account; Compose makes it from `POSTGRES_APP_USER` (`studio_app`) and `POSTGRES_APP_PASSWORD` | orchestrator | no | 2.3.0 |
| `MIGRATION_POSTGRES_URL` | secret | empty | Direct PostgreSQL URL of the database's owner, for migrations (they need a session advisory lock, which PgBouncer transaction pooling drops), backups, restores, audit retention and the limited account's rights. Empty: one account does everything, with a warning | orchestrator | no | 2.3.0 |
| `DB_POOL_MIN_SIZE` | whole number, 0 or more | `2` | Fewest open database connections | orchestrator | no | 2.3.0 |
| `DB_POOL_MAX_SIZE` | whole number, 1 or more | `10` | Most open database connections | orchestrator | no | 2.3.0 |
| `INTAKE_STREAM` | text | `missions.intake` | Redis stream of new work, shown by the health check (a theFactory leftover) | orchestrator, api-gateway | no | 2.3.0 |
| `STATE_STREAM` | text | `missions.state` | Redis stream for heartbeats and studio events (the name is a theFactory leftover) | orchestrator, api-gateway | no | 2.3.0 |
| `MAX_STREAM_LEN` | whole number | `20000` | Stream length cap | orchestrator, protocol-bus-mcp | no | 2.3.0 |
| `MISSION_CONSUMER_GROUP` | text | `orchestrator` | Consumer group | orchestrator | no | 2.3.0 |
| `MISSION_CONSUMER_NAME` | text | `orchestrator-<host name>` | Consumer name | orchestrator | no | 2.3.0 |
| `INTAKE_TOPIC` | text | `intake.feature_contract.created` | Topic of new work | orchestrator, api-gateway | no | 2.3.0 |
| `DEFAULT_EVENT_PRIORITY` | text | `NORMAL` | Priority of an event without one | orchestrator | no | 2.3.0 |
| `ORCHESTRATOR_PRODUCER` | text | `orchestrator` | Sender name in events | orchestrator | no | 2.3.0 |
| `STATE_TOPIC_QUEUED` | text | as `INTAKE_TOPIC` | Topic of queued work | orchestrator | no | 2.3.0 |
| `STATE_TOPIC_RUNNING` | text | `fusion.requested` | Topic of running work | orchestrator | no | 2.3.0 |
| `STATE_TOPIC_VERIFIED` | text | `artifact.rir.verified` | Topic of checked work | orchestrator | no | 2.3.0 |
| `STATE_TOPIC_COMPLETE` | text | `mission.state.complete` | Topic of finished work | orchestrator | no | 2.3.0 |
| `STATE_TOPIC_FAILED` | text | `incident.runtime.errorlog` | Topic of failed work | orchestrator | no | 2.3.0 |
| `EVENT_SCHEMA_PATH` | text | `schemas/event.envelope.schema.json` | Envelope schema | orchestrator | no | 2.3.0 |
| `TOPICS_PATH` | text | `protocol/topics.yaml` | Topic list | orchestrator | no | 2.3.0 |
| `PROTOCOL_BUS_URL` | an address that starts with http:// or https:// | `http://protocol-bus-mcp:8090` | Protocol bus | orchestrator | yes | 2.3.0 |
| `PROTOCOL_BUS_API_KEY` | secret | as `MCP_API_KEY` | Protocol bus key | orchestrator | yes | 2.3.0 |
| `PROTOCOL_BUS_CONSUMER_ENABLED` | on or off | `on` | Start the consumer | orchestrator | yes | 2.3.0 |
| `AGENT_AUTOFILL_NON_POD_HEARTBEATS` | on or off | `on` | Write heartbeats for the roles that have no process of their own | orchestrator | no | 2.3.0 |
| `AGENT_HEARTBEAT_INTERVAL_SECONDS` | number, 2 or more | `5` | Heartbeat rate | orchestrator | no | 2.3.0 |
| `AGENT_HEARTBEAT_STALE_SECONDS` | whole number, 10 or more | `45` | When a role counts as stale | orchestrator | no | 2.3.0 |
| `ALERT_ACK_TTL_SECONDS` | whole number, 1 or more | `86400` | How long an acknowledged alert stays quiet | orchestrator | no | 2.3.0 |
| `AUDIT_RETENTION_DAYS` | whole number, 1 or more | `90` | Retention for audit tables (`make prune-audit`) | orchestrator, tools | yes | 2.3.0 |
<!-- /settings -->

## Object storage

<!-- settings: Object storage -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `OBJECT_STORAGE_ENABLED` | on or off | `on` | Media goes to the object store | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_ENDPOINT` | text | `http://object-store:9000` | S3 endpoint (SeaweedFS in Compose). Set but empty: no object store | orchestrator, api-gateway | yes | 2.3.0 |
| `OBJECT_STORAGE_ACCESS_KEY` | text | empty (Docker: `factory-object-store`) | Name the studio uses at the object store. Staging and production refuse the default of the Compose file | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_SECRET_KEY` | secret | empty | Its password | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_BUCKET` | text | `mission-audit-artifacts` | Bucket (named by theFactory; kept so existing data stays readable) | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_PREFIX` | text | `missions` | Key prefix (named by theFactory; kept so existing data stays readable) | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_REGION` | text | `us-east-1` | Region | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_TIMEOUT_SECONDS` | number, 1 or more | `5.0` | Wait for the object store | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_RETENTION_DAYS` | whole number, 1 or more | `90` | Object Lock retention for evidence objects | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_LEGAL_HOLD_ON_FAIL` | on or off | `on` | Legal hold for evidence of a failure | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_FORCE_PATH_STYLE` | on or off | `on` | Path-style URLs | orchestrator | yes | 2.3.0 |
| `OBJECT_STORAGE_REQUIRE_TLS` | on or off | `off` | Refuse non-TLS endpoints (the production overlay sets it) | orchestrator | yes | 2.3.0 |
<!-- /settings -->

## Keys between the services

<!-- settings: Keys between the services -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `ORCHESTRATOR_ADMIN_API_KEY` | secret | empty | Roles `admin`, `mutate`, `internal`, `read` | orchestrator, api-gateway, console, tools | yes | 2.3.0 |
| `INTERNAL_SERVICE_API_KEY` | secret | empty | The gateway's own key: roles `worker`, `mutate`, `internal`, `read`, `maintenance` | orchestrator, api-gateway, console, tools | yes | 2.3.0 |
| `ORCHESTRATOR_READONLY_API_KEY` | secret | empty | Role `read` | orchestrator, api-gateway | yes | 2.3.0 |
| `ORCHESTRATOR_API_KEYS` | secret | empty | More keys: `key=role1,role2` entries separated by `;` | orchestrator, api-gateway | yes | 2.3.0 |
| `AGENT_SERVICE_KEY_MODE` | `shared`, `strict` | `shared` | `strict` requires a key per role; see [AGENT_SERVICE_KEY_ISOLATION.md](AGENT_SERVICE_KEY_ISOLATION.md) | orchestrator | yes | 2.3.0 |
| `AGENT_SERVICE_API_KEYS` | secret | empty | Per-role service keys in one value | orchestrator | no | 2.3.0 |
| `AGENT_SERVICE_KEY_FILE` | text | empty | JSON file of role id to key, read again at every use | orchestrator | no | 2.3.0 |
| `APPROVAL_HMAC_SECRET` | secret | made by the installer | Seals and signs the activity log. Keep it: after a change, older entries can no longer be proven complete. Not set: `INTERNAL_SERVICE_API_KEY` is used. Staging and production need it | orchestrator | yes | 2.3.0 |
| `ARTIFACT_SIGNING_KEY_SOURCE` | `auto`, `protected`, `mounted` | `auto` | Where the signing key is: `auto`, `protected` or `mounted`. Production needs `mounted`. A bad value: nothing is signed | orchestrator | no | 2.3.0 |
| `ARTIFACT_SIGNING_KEY_PATH` | text | empty | File of the signing key | orchestrator | no | 2.3.0 |
| `ARTIFACT_SIGNING_KEY_FILE` | text | `./.local/secrets/artifact-signing-key.pem` | Host file the production overlay mounts as the signing key | compose | yes | 2.3.0 |
<!-- /settings -->

A key per studio role is `STUDIO_NN_ROLE_SERVICE_API_KEY` (`make agent-keys`).

## Protocol bus

<!-- settings: Protocol bus -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `MCP_API_KEY` | secret | empty | Key of the protocol bus. Not set: a new one at every start, which staging and production refuse | protocol-bus-mcp, orchestrator | yes | 2.3.0 |
| `MCP_PORT` | whole number, 1 to 65535 | `8090` | Port | protocol-bus-mcp | no | 2.3.0 |
| `MAX_MESSAGE_BYTES` | whole number | `1048576` | Largest message | protocol-bus-mcp | no | 2.3.0 |
| `MAX_RECIPIENTS` | whole number | `32` | Most recipients of one message | protocol-bus-mcp | no | 2.3.0 |
| `MCP_BACKPRESSURE_LIMIT` | whole number | `10000` | Longest queue before a 503 | protocol-bus-mcp | no | 2.3.0 |
| `MCP_DEDUP_TTL_SECONDS` | whole number | `300` | How long a message is recognized as a copy | protocol-bus-mcp | no | 2.3.0 |
| `MESSAGE_DEDUP_TTL_SECONDS` | whole number | `300` | Older name of `MCP_DEDUP_TTL_SECONDS` | protocol-bus-mcp | no | 2.3.0 |
| `MCP_REPLAY_TTL_SECONDS` | whole number, 1 or more | `300` | Replay window | protocol-bus-mcp | no | 2.3.0 |
| `MCP_MESSAGE_TTL_SECONDS` | whole number | `3600` | Message lifetime | protocol-bus-mcp | no | 2.3.0 |
| `AGENT_HMAC_SIGNING_ENABLED` | on or off | `off` | Signed agent messages | protocol-bus-mcp | no | 2.3.0 |
| `AGENT_HMAC_MAX_AGE_SECONDS` | whole number | `60` | Oldest accepted signature | protocol-bus-mcp | no | 2.3.0 |
<!-- /settings -->

A signing secret per agent is `AGENT_HMAC_SECRET_<CODE>`.

## Observability

<!-- settings: Observability -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` | `INFO` | The request log and the activity log's own lines are written at every level | orchestrator, api-gateway, protocol-bus-mcp, render-worker, dashboard | yes | 2.3.0 |
| `LOG_FORMAT` | `plain`, `json` | `plain` | Log lines | orchestrator, api-gateway, protocol-bus-mcp, render-worker, dashboard | yes | 2.3.0 |
| `OTEL_TRACING_ENABLED` | on or off | `on` | Tracing to Jaeger; see [TRACING.md](TRACING.md) | orchestrator, api-gateway, protocol-bus-mcp, dashboard | yes | 2.3.0 |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | text | `http://jaeger:4318/v1/traces` | Where traces go | orchestrator, api-gateway, protocol-bus-mcp, dashboard | yes | 2.3.0 |
| `OTEL_SAMPLING_RATIO` | number, 0 to 1 | `0.1` | Share of requests that are traced | orchestrator, api-gateway | yes | 2.3.0 |
| `PAGER_WEBHOOK_URL` | text | empty | Where Alertmanager sends alerts; it does not start without a real address | compose | yes | 2.3.0 |
| `GRAFANA_ADMIN_USER` | text | empty | Grafana user | compose | yes | 2.3.0 |
| `GRAFANA_ADMIN_PASSWORD` | secret | empty | Grafana password | compose | yes | 2.3.0 |
<!-- /settings -->

## Docker Compose

<!-- settings: Docker Compose -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `REDIS_PASSWORD` | secret | empty | Redis password | compose | yes | 2.3.0 |
| `POSTGRES_USER` | text | `postgres` | The database's owner | compose | yes | 2.3.0 |
| `POSTGRES_PASSWORD` | secret | empty | The owner's password | compose | yes | 2.3.0 |
| `POSTGRES_APP_USER` | text | `studio_app` | The running studio's limited account | compose | yes | 2.5.0 |
| `POSTGRES_APP_PASSWORD` | secret | empty | Its password | compose | yes | 2.5.0 |
| `POSTGRES_DB` | text | `ulr` | Database name | compose | yes | 2.3.0 |
| `PGBOUNCER_PORT` | whole number | `5432` | PgBouncer's port in the network | compose | yes | 2.3.0 |
| `API_GATEWAY_HOST_BIND` | text | `127.0.0.1` | Address the gateway opens on | compose | yes | 2.3.0 |
| `API_GATEWAY_HOST_PORT` | whole number | `8200` | The gateway's port on this PC | compose, desktop | yes | 2.3.0 |
| `MISSION_CONTROL_HOST_BIND` | text | `127.0.0.1` | Address the console opens on | compose | yes | 2.3.0 |
| `MISSION_CONTROL_HOST_PORT` | whole number | `3200` | The console's port on this PC | compose | yes | 2.3.0 |
| `REDIS_HOST_BIND` | text | `127.0.0.1` | Redis: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `REDIS_HOST_PORT` | whole number | `6480` | Redis: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `POSTGRES_HOST_BIND` | text | `127.0.0.1` | PostgreSQL: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `POSTGRES_HOST_PORT` | whole number | `5533` | PostgreSQL: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `ORCHESTRATOR_HOST_BIND` | text | `127.0.0.1` | Orchestrator: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `ORCHESTRATOR_HOST_PORT` | whole number | `8201` | Orchestrator: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `DASHBOARD_HOST_BIND` | text | `127.0.0.1` | Dashboard: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `DASHBOARD_HOST_PORT` | whole number | `8280` | Dashboard: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `MCP_HOST_BIND` | text | `127.0.0.1` | Protocol bus: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `MCP_HOST_PORT` | whole number | `8202` | Protocol bus: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `OBJECT_STORE_HOST_BIND` | text | `127.0.0.1` | Object store: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `OBJECT_STORE_HOST_PORT` | whole number | `9100` | Object store: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `JAEGER_UI_HOST_BIND` | text | `127.0.0.1` | Jaeger: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `JAEGER_UI_HOST_PORT` | whole number | `16786` | Jaeger: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `OTLP_GRPC_HOST_BIND` | text | `127.0.0.1` | OTLP over gRPC: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `OTLP_GRPC_HOST_PORT` | whole number | `4417` | OTLP over gRPC: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `OTLP_HTTP_HOST_BIND` | text | `127.0.0.1` | OTLP over HTTP: address it opens on, with the ports overlay | compose | yes | 2.3.0 |
| `OTLP_HTTP_HOST_PORT` | whole number | `4418` | OTLP over HTTP: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `PGBOUNCER_HOST_PORT` | whole number | `5534` | PgBouncer: port on this PC, with the ports overlay | compose | yes | 2.3.0 |
| `APP_OOM_SCORE_ADJ` | whole number | `-500` | Out-of-memory score of the services | compose | yes | 2.3.0 |
| `DATA_SERVICE_OOM_SCORE_ADJ` | whole number | `-850` | Out-of-memory score of the databases | compose | yes | 2.3.0 |
| `FACTORY_REDIS_CERTS` | text | `./.local/redis-certs` | Folder with Redis' certificates | compose, desktop | yes | 2.3.0 |
| `FACTORY_POSTGRES_CERTS` | text | `./.local/postgres-certs` | Folder with PostgreSQL's certificates | compose, desktop | yes | 2.3.0 |
<!-- /settings -->

## Scripts and tests

<!-- settings: Scripts and tests -->
| Setting | Value | Default | What it does | Read by | From `.env` | Since |
|---|---|---|---|---|---|---|
| `STUDIO_LIVE_MEDIA_TESTS` | on or off | `off` | `1` runs the live provider tests (costs money) | tools | - | 2.3.0 |
| `STUDIO_LOAD_API_KEY` | secret | empty | Key for the load test | tools | - | 2.3.0 |
| `STUDIO_PG_TEST_DSN` | secret | empty | PostgreSQL for the tests that need a real one | tools | - | 2.3.0 |
| `STUDIO_SPEND_RACE_ROUNDS` | whole number | empty | Rounds of the spending race test | tools | - | 2.4.0 |
| `LIVE_STACK_ENABLED` | on or off | `off` | Run the tests against a running stack | tools | - | 2.3.0 |
| `LIVE_COMPOSE_FILE` | text | `deploy/docker-compose.yaml` | The Compose file of that stack | tools | - | 2.3.0 |
| `LIVE_GATEWAY_URL` | text | `http://127.0.0.1:8200` | Its gateway | tools | - | 2.3.0 |
| `LIVE_ORCHESTRATOR_URL` | text | `http://127.0.0.1:8201` | Its orchestrator | tools | - | 2.3.0 |
| `LIVE_INTERNAL_SERVICE_API_KEY` | secret | empty | Its internal key | tools | - | 2.3.0 |
| `LIVE_HTTP_TIMEOUT_SECONDS` | number | `30` | Wait for an answer | tools | - | 2.3.0 |
| `LIVE_ENABLE_DISRUPTION_TESTS` | on or off | `off` | Also run the tests that stop its services | tools | - | 2.3.0 |
<!-- /settings -->

## Production checklist

- [ ] `ENVIRONMENT=production` (the production overlay sets it for every service)
- [ ] Every `CHANGE_ME_*` replaced, and `OPERATOR_SESSION_BYPASS=false`
- [ ] `AGENT_SERVICE_KEY_MODE=strict` with per-role keys (`make agent-keys`)
- [ ] `MIGRATION_POSTGRES_URL` points straight at PostgreSQL
- [ ] `OBJECT_STORAGE_REQUIRE_TLS=true` with an `https://` endpoint
- [ ] `STUDIO_MONTHLY_CAP_USD` set
- [ ] `GATEWAY_ADMIN_BYPASS` unset

## Related

- [ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md), [STORAGE_LAYER.md](STORAGE_LAYER.md),
  [LLM_DELEGATION.md](LLM_DELEGATION.md), [OBSERVABILITY_STACK.md](OBSERVABILITY_STACK.md)
