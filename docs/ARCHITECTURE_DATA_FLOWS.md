# Architecture Data Flows

Document number: TS-2.02
Document version: 2.7
Last updated: 2026-12-28
Status: Canonical
Audience: Developers, operators, and reviewers

The main flows through theStudio, with where data goes and which checks it passes. Service
roles are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Flow catalog

| Flow | Covers |
|---|---|
| [Brief intake and lock](#brief-intake-and-lock) | Producer chat, rights review, estimate, cap |
| [Production run and spend](#production-run-and-spend) | Shots, reservations, prompt screening, QC, sound |
| [Render, screening and delivery](#render-screening-and-delivery) | Render worker, masters, provenance, approval |
| [Provider keys](#provider-keys) | How keys get from the vault to a provider call |
| [Identity and access](#identity-and-access) | Console session, gateway auth, internal keys |
| [Observability](#observability) | Metrics, logs, traces, live events |

## Brief intake and lock

```mermaid
sequenceDiagram
    participant C as Console
    participant G as Gateway
    participant O as Orchestrator
    participant L as Text model
    participant DB as PostgreSQL
    C->>G: POST /v1/productions/{id}/producer (message, answers, vault)
    G->>O: /internal/productions/{id}/producer
    O->>L: Producer prompt (studio/producer.py)
    L-->>O: proposed brief fields + reply
    O->>DB: brief (editable fields only), conversation, status draft
    C->>G: POST /rights-review
    O->>L: Legal reviews the brief text
    O->>DB: verdict bound to a digest of the brief
    C->>G: POST /lock-brief (cost_cap_usd)
    O->>O: brief issues? rights verdict current and clear (or override note)?
    O->>DB: brief_locked, estimate_at_lock, cap
```

- Only the fields in `EDITABLE_BRIEF_FIELDS` can change through the Producer; the content
  rules cannot.
- Editing the brief after the rights review makes the verdict stale (the digest no longer
  matches), so the lock asks for a new review.
- The server's runtime estimate wins over a lower estimate from the client.

## Production run and spend

```mermaid
flowchart TB
    Start["POST /produce\n(one step per production at a time)"] --> Refs["References\ncharacters, locations"]
    Refs --> Waves["Shots in waves"]
    Waves --> Reserve{"Reserve job cost\nproduction cap and monthly cap"}
    Reserve -->|refused| Hold["Stop: cap reached"]
    Reserve -->|ok| Screen{"Legal's model read the prompt?"}
    Screen -->|no, and phrase-only not allowed| HoldP["Hold the shot for a person"]
    Screen -->|yes| Call["Provider call\nOmni, Grok Imagine, Seedance, Nano Banana"]
    Call -->|refused by provider| Rewrite["Rewrite once, retry"]
    Call -->|ok| Settle["Store take and asset\nsettle reservation"]
    Call -->|"never sent, or clearly turned down"| Release["Release reservation"]
    Call -->|"sent, then lost or cancelled"| Lost["Settle at the known price\nor the estimate"]
    Settle --> QC["Creative QC\nscore against the brief, redos within budget"]
    QC -->|unreviewed| HoldQ["Stop: needs a decision"]
    QC --> Sound["Narration, effects, score"]
    Sound --> Render["Render"]
```

- Reservations are rows in `studio_spend_reservations`, taken under a row lock on the
  production, so concurrent jobs cannot overspend. A job is marked as sent before
  its order goes out. Reservations left by a crash are closed when the run's lease
  ends: released if nothing was sent, otherwise settled at the reserved amount.
- Every take, asset and spend change is written in the same transaction as its charge.
- A person's own picture goes to Legal's model before it is stored, without the data hidden in the
  file. Without an answer it is refused. Changing a clip sends that clip to Google, also when the studio repairs a rejected one.
- Dry runs (`STUDIO_MEDIA_PROVIDER=dry-run`) make placeholders and skip the prompt and QC
  holds.

## Render, screening and delivery

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant S as Object store
    participant R as Render worker (render-net)
    participant C as Console
    O->>S: read selected takes, audio beds, captions
    O->>R: render job (inputs, cut, platform specs, provenance)
    R->>R: FFmpeg assemble, loudness, captions, chapters, ai_generated tag, C2PA
    R-->>O: master files
    O->>S: store masters, thumbnail
    O->>O: check_master per platform, provenance manifest
    C->>O: GET /masters, play in Screening
    C->>O: POST /review (approve or changes + notes)
    O->>O: approve needs a publishable master (and every act, for features)
    C->>O: POST /changes (Director turns the notes into priced changes)
    C->>O: POST /apply-changes (the changes the client agreed to, within the cap)
    O->>O: film, review and render only what changed
```

`POST /timeline` renders a person's own cut the same way, without a provider call. `POST /publishing`
asks the Audience Analyst (with web search) and Legal, and stores the suggestions on the production;
nothing is sent to a video platform.

The render worker has no route out of `render-net`: it can only answer the orchestrator.

## Provider keys

```mermaid
flowchart LR
    Vault["Console vault\nencrypted on disk"] -->|per request| Body["request body: vault {gemini_api_key, xai_api_key, ...}"]
    Body --> Gateway --> Orch["Orchestrator request scope"]
    Orch --> Calls["Provider calls for this request only"]
    Env["Service env\n(GEMINI_API_KEY, XAI_API_KEY, SEEDANCE_API_KEY, ELEVENLABS_API_KEY)"] -.->|fallback| Orch
```

Keys are never written to `metadata_json`, Redis streams or logs.

## Identity and access

```mermaid
flowchart TB
    User["Operator / API client"]
    IdP["OIDC provider (optional)"]
    Console["Console server routes"]
    Gateway["API gateway"]
    Orch["Orchestrator"]

    User --> Console
    User -->|x-api-key or Bearer token| Gateway
    Console -->|operator key or INTERNAL_SERVICE_API_KEY| Gateway
    Console -->|INTERNAL_SERVICE_API_KEY on /internal/*| Orch
    Gateway -.->|hybrid / oidc validation| IdP
    Gateway -->|INTERNAL_SERVICE_API_KEY| Orch
```

- The console's server routes require an operator session (signed cookie from
  `/api/session/unlock` with `MISSION_CONTROL_ADMIN_KEY`), the desktop app's
  `x-desktop-auth` token, or the local bypass. The base Compose file sets
  `OPERATOR_SESSION_BYPASS=true` for local use; the staging and production files set it to `false`.
- Public mutations go through the gateway under `AUTH_MODE`.
- Maintenance routes use `ORCHESTRATOR_ADMIN_API_KEY`.
- The gateway and orchestrator accept `x-request-id` or `x-correlation-id` and echo
  `X-Correlation-Id`.

## Observability

```mermaid
flowchart LR
    Services["Gateway, orchestrator, render worker, protocol bus, dashboard"]
    Prometheus --> Grafana
    Prometheus --> Alertmanager
    Services --> Prometheus
    Services --> Loki["Loki / Promtail"]
    Services --> Jaeger["Jaeger (OTLP)"]
    Heartbeats["Heartbeat loop\nstudio/workload.py"] --> Redis["Redis state stream"] --> SSE["Gateway /v1/stream/state"] --> Console
```

- `studio_production_transitions_total`, `studio_production_outcomes_total` and
  `studio_production_last_transition_timestamp` feed the `ProductionStalled` and
  `ProductionCancellationsHigh` alerts (`deploy/monitoring/prometheus/rules/`).
- One reference number (`x-request-id`) goes from the console through the gateway, orchestrator,
  jobs and render worker into every log line, and is shown with every error. AI providers get
  neither it nor a trace header.
