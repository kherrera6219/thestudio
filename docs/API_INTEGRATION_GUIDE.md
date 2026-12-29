# API Integration Guide

Document number: TS-3.01
Document version: 2.6
Last updated: 2026-12-29
Status: Canonical
Audience: Developers and integrators

How to drive theStudio from scripts and tools through the API gateway
(`http://localhost:8200`). Every route is listed in
[ROUTES_REFERENCE.md](ROUTES_REFERENCE.md); request and response schemas are in
[`openapi/api-gateway.v1.json`](openapi/api-gateway.v1.json).

## Authentication

### Auth modes

`AUTH_MODE` on the gateway:

| Mode | Send | Notes |
|---|---|---|
| `api_key` (default) | `x-api-key: <key>` | The key's roles decide what it may call |
| `hybrid` | `x-api-key` or `Authorization: Bearer <jwt>` | API key or an OIDC token |
| `oidc` | `Authorization: Bearer <jwt>` | OIDC token required (`OIDC_ISSUER_URL`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`) |

### Keys and roles

| Key | Roles |
|---|---|
| `ORCHESTRATOR_ADMIN_API_KEY` | `admin`, `mutate`, `read` (maintenance routes need `admin`) |
| `ORCHESTRATOR_READONLY_API_KEY` | `read` |
| Each `key=roles` entry in `ORCHESTRATOR_API_KEYS` (separate entries with `;`) | The listed roles, for example `mutate,read` |
| `INTERNAL_SERVICE_API_KEY` | Service-to-service; do not hand it to tools |

`GET` routes need `read`; `POST` routes need `mutate`.

### Reference numbers

Send `x-request-id` or `x-correlation-id`; the gateway and orchestrator echo it as
`X-Correlation-Id`, and make one when you send none. It is in every log line of the request, of the
job it starts and of the renders, in all services, and as `request_id` in every error. Letters,
digits and `. _ : -`, at most 128; anything else is replaced.

### Errors

Every error has the same form: `detail`, and `error` with a stable `code`, a `message`, a
`next_step` and the `request_id`. Branch on `code`, or on the HTTP status for a code you do not
know. The list is in [ERROR_CODES.md](ERROR_CODES.md).

### What can change

Fields and values are added at any time, so ignore what you do not know. What counts as a
break, and how an old way is retired, is in
[api/README.md](api/README.md#changing-the-api-without-breaking-programs).

## Rate limits

| Setting | Default | Applies to |
|---|---|---|
| `API_RATE_LIMIT_PER_MINUTE` | 120 | Writes, per key |
| `API_READ_RATE_LIMIT_PER_MINUTE` | 600 | Reads, per key |
| `RATE_LIMIT_WINDOW_SECONDS` | 60 | Window |

A limited request gets `429` with `Retry-After` and `X-RateLimit-*` headers.

## Provider keys in requests

Steps that call models (such as `/producer`, `/rights-review`, `/script`, `/edit-shot`, `/produce`,
`/repair-shot`, `/language`, `/publishing` and `/v1/studio/benchmark`) take a `vault` object with provider keys for that request only:

```json
{ "vault": { "gemini_api_key": "...", "xai_api_key": "...", "seedance_api_key": "...", "elevenlabs_api_key": "..." } }
```

Keys are never stored. Without `vault`, the orchestrator falls back to `GEMINI_API_KEY`,
`XAI_API_KEY`, `SEEDANCE_API_KEY` and `ELEVENLABS_API_KEY` in its environment.

## Repeating a request safely

Send an `Idempotency-Key` header (up to 200 characters, a new one for each action) with a
`POST`, `PATCH` or `DELETE`. For 24 hours the same key from the same API key gets the first
answer again, and nothing is made or paid twice.

| What comes back | Meaning |
|---|---|
| The first answer, with `Idempotency-Replayed: true` | It was done before |
| 422 | The key was used for another request. Take a new key |
| 409 with `Retry-After` | The first request still runs. Ask again with the same key |
| 409 without it | The first one broke off after money may have been spent, or its answer was too long to keep. Look at the production, then use a new key |

A refusal, or a failure that spent nothing, is not remembered: the same key tries again. Provider
keys in `vault` don't count as content.

## Slow steps without waiting

`/producer`, `/rights-review`, `/script`, `/storyboard/generate`, `/edit-shot`, `/own-picture`,
`/changes`, `/draft`, `/repair-shot`, `/language`, `/publishing` and `/v1/studio/benchmark` answer when
the work is done, which can take minutes. With the header `Prefer: respond-async` they answer
**202** at once and go on by themselves, also when the connection closes. Then ask
`GET /v1/productions/{id}` until `running_job` is empty: the result is on the production, or
`step_problem` says how it ended (`failed`, `interrupted` or `stopped`) and what was asked. For
the benchmark, `GET /v1/studio/benchmark` has `last_started`.

## A production from a script

```bash
GW=http://localhost:8200
KEY=<a key with mutate,read>
H=(-H "x-api-key: $KEY" -H "content-type: application/json")
V='"vault": {"gemini_api_key": "'"$GEMINI_KEY"'"}'

# 1. Create (series is optional; it makes episodes share a bible)
PID=$(curl -fsS "${H[@]}" -X POST $GW/v1/productions \
  -d '{"title": "Lighthouse keeper", "tier": "short", "brief": {"series": "Night Shift"}}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['production_id'])")

# 2. Talk to the Producer until nothing is open
curl -fsS "${H[@]}" -X POST $GW/v1/productions/$PID/producer \
  -d '{"message": "A 90 second stylized short for YouTube Shorts about a lighthouse keeper who befriends a storm.", '"$V"'}'

# 3. Rights review, then lock with a cap
curl -fsS "${H[@]}" -X POST $GW/v1/productions/$PID/rights-review -d "{$V}"
curl -fsS "${H[@]}" -X POST $GW/v1/productions/$PID/lock-brief -d '{"cost_cap_usd": 20}'

# 4. Script and storyboard
curl -fsS "${H[@]}" -X POST $GW/v1/productions/$PID/script -d "{$V}"

# Optional: draw it as a comic (paid pictures), then change panels and notes with /edit-shot
curl -fsS "${H[@]}" -X POST $GW/v1/productions/$PID/storyboard/generate -d '{"comic": true, '"$V"'}'

# 5. Run (background), then poll
curl -fsS "${H[@]}" -X POST $GW/v1/productions/$PID/produce -d "{$V}"
curl -fsS "${H[@]}" $GW/v1/productions/$PID/produce

# 6. Screen and decide
curl -fsS "${H[@]}" $GW/v1/productions/$PID/masters
curl -fsS "${H[@]}" -X POST $GW/v1/productions/$PID/review -d '{"decision": "approve"}'
```

Notes:

- `lock-brief` answers `409` with `brief_issues` and `rights_issues` while the brief is not
  ready.
- If the shot-list estimate is over the cap after step 4, call
  `POST /v1/productions/{id}/approve-estimate` with a new `cost_cap_usd`. Call it the same
  way when a shoot stops at the cap, then `/produce` again.
- `assets/{asset_id}/content` answers `Range` requests with `206`, so players can seek.
- `review` with `"decision": "changes"` needs `notes`.
- Before step 5, `edit-shot`, `own-picture`, `cast` and `look` change what is filmed; `series` works
  only while the production is a draft. After a cut, `timeline`, `repair-shot`, `language` and
  `export/editors` work on it, and `publishing` suggests titles and hashtags.
- When a run stops on rejected clips, `fix-plan` says what the next `/produce` films and costs,
  `shots/{shot_id}/choice` and `film-note` take your word on it, and
  `draft` joins the clips there are into one video.
- Features: approve each act with `POST /v1/productions/{id}/acts/{act}/review` first.

## Live events (SSE)

```http
GET /v1/stream/state
x-api-key: <read key>
Accept: text/event-stream
```

The stream carries role heartbeats and studio events from the Redis state stream. It
supports `Last-Event-ID` for resuming, sends keepalive comments, and
`include_agent_events=false` drops heartbeat events. Browsers cannot set headers on
`EventSource`, so the console reads the stream through its own server proxy.

## Protocol bus

The protocol bus (`http://localhost:8202` when `docker-compose.ports.yaml` opens it, `x-api-key: $MCP_API_KEY`) takes typed messages on
six lanes (`alpha`, `beta`, `delta`, `sigma`, `omega`, `rho`) with an `x-agent-id` header
naming the sending role (for example `STUDIO-02-DIRECTOR`). Envelopes and payloads:
[PROTOCOL_ENVELOPES.md](PROTOCOL_ENVELOPES.md). Integrations normally do not need it.

## Errors

| Status | Meaning |
|---|---|
| `401` / `403` | Missing or wrong key, or the key lacks the role |
| `413` | The request is larger than 2 MB (`STUDIO_MAX_REQUEST_BYTES`) |
| `404` | Unknown production or asset |
| `409` | The production's state refuses the step (not lockable, cap reached, a step already running, estimate not approved) |
| `422` | Invalid body |
| `429` | Rate limited |
| `502` / `503` / `504` | The orchestrator or a provider is unavailable or slow |

More: [ERROR_CODES.md](ERROR_CODES.md).
