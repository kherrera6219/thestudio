# Orchestrator Service — `main.py` Reference

Document number: TS-4.01
Document version: 2.14
Last updated: 2026-12-28
Status: Canonical
Audience: Developers and maintainers

**Code:** `services/orchestrator/orchestrator/main.py` (FastAPI app `theStudio Orchestrator`)

`main.py` builds the app, runs startup and shutdown, owns the metrics middleware and the error
handler, and mounts the route modules. Settings and logging come from `boot.py`, the health
endpoints from `routes/probes.py` and readiness from `readiness.py`; no other module imports `main.py`. Studio work lives in
the route modules and the `studio_*` services; see [ARCHITECTURE.md](ARCHITECTURE.md).

## Application state (`app.state`)

| Field | Set by | Meaning |
|---|---|---|
| `settings` | import | The frozen `Settings` from `load_settings()` |
| `redis`, `redis_ready` | `runtime.refresh_runtime` | Async Redis client and whether it answered the last `PING` (2 s limit) |
| `schema_ready` | `refresh_runtime` | Migrations applied; once per process |
| `db_ready` | `refresh_runtime` | Schema applied and PostgreSQL answered the last check |
| `db_probe` | `refresh_runtime` | `database_probe.DatabaseProbe`: the check's own connection and thread |
| `startup_lock` | `readiness.initialize_app_state` | Serializes readiness work |
| `protocol_ready`, `protocol_error`, `envelope_validator` | protocol setup | Event envelope schema and topics loaded |
| `provider_preflight` | lifespan | Result of the text model provider probe |
| `job_keeper` | first use | The `JobKeeper`: the jobs this process holds |
| `studio_tasks` | `_jobs.run_tasks` | The running background runs, so they are not garbage collected |
| `self_heal_task`, `agent_heartbeat_task`, `protocol_bus_consumer_task`, `protocol_bus_consumer` | lifespan | Background tasks |

## Lifespan

Startup, in order:

1. Default thread pool of 20 workers for storage calls (`work_pools.py`; media files and backups
   have their own pools).
2. `readiness.initialize_app_state(app)`.
3. `storage.init_connection_pool(settings)` (failure is logged; readiness stays false).
4. `ensure_runtime_ready(app)`: connect Redis, apply migrations `V001`…`V030`, publish the film playbooks
   and note changed spending settings in the activity log (a failure is logged and startup goes on).
5. `run_provider_preflight(settings)`.
6. `load_prompt_assets()` into the prompt registry (theStudio ships no asset files).
7. Start the self-heal loop, the job keeper, the upkeep (`studio_maintenance.loop`), the heartbeat loop and the protocol bus consumer.

Shutdown, on SIGTERM:

1. New work is refused with 503; pages and reads still answer.
2. Running jobs get `STUDIO_SHUTDOWN_GRACE_SECONDS` (45) to end, then they are cancelled, up to
   6 more seconds, and recorded as `interrupted` ("theStudio was shut down"). Money already
   sent out counts as for a crash.
3. uvicorn gets the signal and closes requests (3 seconds, `--timeout-graceful-shutdown`).
4. The background tasks end, then Redis, the shared connections and, last, the connection pool are closed.

All of it fits in the 60 seconds of `stop_grace_period`. A second SIGTERM ends the grace time;
Ctrl-C has none. A backup or restore test ends at its next file; what it had begun is cleared away
later.

Every startup
step fails open: a missing dependency leaves readiness false and the self-heal loop retries.

## Background tasks

| Task | Where | What it does |
|---|---|---|
| `runtime_self_heal_loop` | `runtime.py` | Every 2 s, asks Redis and the database whether they answer and sets `redis_ready` and `db_ready` to match; applies the schema when it has not been. After an outage it replaces the pooled connections before it reports ready |
| `agent_heartbeat_loop` | `heartbeat_service.py` | Every `AGENT_HEARTBEAT_INTERVAL_SECONDS`, asks which jobs run, works out each role's state and work from `studio/workload.py` and writes it to the Redis state stream; to PostgreSQL only when something changed, else every 15 s |
| `JobKeeper.run` | `job_keeper.py` | Every 10 s renews the leases (60 s) of the jobs held here; at startup and every 15 s closes jobs whose lease ran out; every 2 s looks whether another process was asked to stop a job held here |
| `protocol_bus_consumer_loop` | `main.py` | Tails the `rho` lane (traffic control: backs off text model concurrency on provider `429` bursts) and restarts on failure |

Requests read the two flags with `ensure_runtime_ready` and never wait for a check. A route
that needs the database answers **503** with `Retry-After: 5` while it is away
(`readiness.ensure_db_ready`), and so does a request that loses it half way (the handler for
`storage_core.DatabaseFailure`). Nothing is repeated on the server: a write that was cut off
says that it may not have been saved.

Studio runs (`/produce`, `/shoot`, `/render`, storyboard) are started per request as
background tasks inside the route module. Each one holds the production's job in
`studio_jobs`, so a second start answers 409, in another process as well. The slow steps (a
Producer turn, the rights review, the script, the storyboard, an edited shot, an own picture, a
draft, a changed clip, another language, titles and hashtags, a change plan, the benchmark) are such jobs too
(`_jobs.run_step`). The caller waits for the end, or gets 202 with `Prefer: respond-async`.

`IdempotencyMiddleware` (`idempotency.py`) stands before all routes. It answers a repeated
`Idempotency-Key` from `studio_idempotency` and runs a request only once.

`POST /internal/productions/{id}/stop` ends such a job in order (`job_stop.py`). Once it has
answered, no new spend is reserved. What was sent to a provider before is waited for and kept,
and the job ends as `stopped`. With `now: true` the waiting ends too: what was sent is lost and
counts at its estimate. A render is cancelled at once either way, because it can be made again
for free.

While the database is away, a running job goes on with what it has, but starts no paid work
once its lease has run out. When the database is back it takes the lease up again, unless
another process has closed the job; then the work here is cancelled.

## Health endpoints (`routes/probes.py`)

| Route | Purpose |
|---|---|
| `GET /livez` | Liveness: 200 once the process serves requests; no blocking probes. The containers' health checks use it, so an outage of a store never makes Docker replace or hold back a service |
| `GET /readyz` | Strict readiness: Redis, database and protocol, plus the object store when enabled, plus a text provider when `PROVIDER_PREFLIGHT_REQUIRED=true`. 503 with the failing parts otherwise |
| `GET /health` | Full report: each store, object-lock capability, Jaeger, heartbeat task, provider preflight, `agents_total` (38) and heartbeat coverage |
| `GET /metrics` | Prometheus metrics, including `studio_production_*` |

Routers: `routes/probes.py`, `routes/internal.py`, `routes/operations.py`, `routes/productions/`,
`routes/audit.py`. Shared auth
dependencies (`READ_AUTH_DEP`, `MUTATION_AUTH_DEP`, `INTERNAL_AUTH_DEP`) are in
`routes/_deps.py` on top of `auth.py`. Every route lists its auth in
[ROUTES_REFERENCE.md](ROUTES_REFERENCE.md).

## Middleware

The request metrics middleware records count and latency per route template and method,
and sets `X-Correlation-Id` (from `x-request-id` or `x-correlation-id`, or a new id) and
`X-Trace-Id` on every response.

`ReferenceMiddleware` (`shared_runtime/reference.py`, in every service) stands around all others. It
takes the id of the request, or makes one, so that every log line written meanwhile has it. A
job that the request starts keeps it.

`CutOffMiddleware` (`shared_runtime/cut_off.py`, also in the gateway) stands innermost and
outermost. When an answer breaks off in the middle, it closes the connection. Without it the
framework ends the answer in the normal way, and half an export looks like a finished download.

## Errors

`FactoryError` (from `shared_runtime/errors.py`; the name predates theStudio) is rendered as
the safe user payload, with the HTTP status taken from its severity (`INFO` 200, `WARNING`
and `RECOVERABLE` 400, `CRITICAL` and `FATAL` 500). The full object is logged. Studio domain
errors are mapped by the route module: `ProductionError` (a rule refused the step) → `409`,
`LookupError` (unknown production or asset) → `404`, a malformed id → `400`. See [ERROR_CODES.md](ERROR_CODES.md).

## Heartbeats and workload

`heartbeat_service.py` builds one heartbeat per role. Studio roles run in-process, so their
heartbeats are synthesized (`runtime_class="synthesized_heartbeat"`), not probed. State and
workload come from `studio/activity.py`: a role is busy while one of its steps is running,
idle otherwise, and listed as planned if its build-out PR has not landed
(`ONLINE_IN_BUILD_PR`). Settings: `AGENT_HEARTBEAT_INTERVAL_SECONDS`,
`AGENT_HEARTBEAT_STALE_SECONDS`, `AGENT_AUTOFILL_NON_POD_HEARTBEATS`. See
[AGENT_SCALING_AND_HEARTBEAT.md](AGENT_SCALING_AND_HEARTBEAT.md).
