# Compose Environment Profiles

Document number: TS-5.04
Document version: 2.6
Last updated: 2026-12-27
Status: Canonical
Audience: Operators, maintainers, and release engineers

## Purpose

How theStudio's Compose files fit together and what changes between dev, staging and
production.

## Files

| File | Role |
|---|---|
| `deploy/docker-compose.yaml` | The whole stack and its hardening defaults. Compose project `thestudio`. Services: `api-gateway`, `orchestrator`, `render-worker`, `protocol-bus-mcp`, `dashboard`, `mission-control` (the console), `postgres`, `pgbouncer`, `redis`, `object-store` (SeaweedFS), `jaeger` |
| `deploy/docker-compose.ports.yaml` | Opens the ports of the internal services on `127.0.0.1`, for development, scripts and CI. The base file opens the console (3200) and the gateway (8200) only |
| `deploy/docker-compose.dev.yaml` | Dev overlay |
| `deploy/docker-compose.staging.yaml` | Staging overlay |
| `deploy/docker-compose.prod.yaml` | Production overlay. **Not supported for several people yet** ([why](OUTSIDE_PROOF.md#6-before-other-people-use-one-studio)) |
| `deploy/docker-compose.installer.yaml` | Used by the Windows desktop app: pulls prebuilt `thestudio-*` images instead of building; run as project `thestudio-app` |
| `deploy/docker-compose.monitoring.yaml` | Prometheus, Grafana, Loki, Alertmanager; joins the app network |

## Optional services

| Profile | Service | What for |
|---|---|---|
| `tracing` | `jaeger` | How long each step of a request took ([TRACING.md](TRACING.md)) |
| `dashboard` | `dashboard` | The plain status page from before the console's Health page |

They run only when `COMPOSE_PROFILES` in `.env` names them, such as
`COMPOSE_PROFILES=tracing,dashboard`. That is the same for every overlay, so a server that uses
Jaeger needs the line. Without it the studio is complete, and the services drop their traces. Compose
does not remove a container whose profile was switched off:
`docker compose ... --profile tracing --profile dashboard rm --stop --force jaeger dashboard`.
The desktop app does that by itself.

## Commands

```bash
make up                                                     # base stack and ports overlay, builds images
make up-closed                                              # base stack only: what the installed app opens
docker compose --env-file .env -f deploy/docker-compose.yaml -f deploy/docker-compose.dev.yaml up -d --build
docker compose --env-file .env -f deploy/docker-compose.yaml -f deploy/docker-compose.staging.yaml up -d --build
docker compose --env-file .env -f deploy/docker-compose.yaml -f deploy/docker-compose.prod.yaml up -d --build
make compose-validate                                       # renders each combination with `config`
```

Use the same `-f` list for every command against a running stack, including restarts.
Running the base file alone recreates services without the overlay's settings.

## Networks

| Network | Who joins | Notes |
|---|---|---|
| `hgr-network` | Every service | No fixed name, so Compose calls it `thestudio_hgr-network` (or `thestudio-app_hgr-network` for the desktop stack). This keeps it apart from theFactory's `hgr-network`, where the same service names would collide |
| `internal-net` | Nobody | Declared but unused |
| `render-net` | `orchestrator`, `render-worker` | `internal: true`, no route out. The render worker has no other network |

## Security baseline

- Runtime services run with `cap_drop: [ALL]` and `no-new-privileges:true`.
- OOM policy: `APP_OOM_SCORE_ADJ=-500` for app services, `DATA_SERVICE_OOM_SCORE_ADJ=-850`
  for data services.
- Seccomp stays at Docker's default. `unconfined` is not allowed in any environment.
- Redis uses TLS with `ssl_cert_reqs=required`; PgBouncer connects to Postgres with
  `verify-full`.
- Each service gets only the secrets it reads: the AI provider keys go to the orchestrator and
  nowhere else. `tests/services/test_compose_network_security.py` holds the reviewed lists of
  secrets and open ports.
- Third-party images are pinned to a version and digest (`scripts/check_image_pins.py`).
  PostgreSQL stays on 16.x, because another major version can't open existing data.
- Compose files carry no live secrets. Keys come from `.env`, the shell, or a secret
  manager. In staging and production the services refuse to start with a default or well-known
  password, and the production overlay has no defaults for the passwords.
- The studio works in the database as a limited account; PgBouncer does not know the owner's.
- Local TLS material comes from `scripts/generate_dev_tls_certs.sh` (or `.ps1`) and
  `scripts/generate_postgres_tls_certs.py`; no private keys are tracked.

## Environment deltas

| Setting | Dev | Staging | Prod |
|---|---|---|---|
| `ENVIRONMENT` (every service) | `development` | `staging` | `production` |
| `AUTH_MODE` (gateway) | `api_key` | `hybrid` | `oidc` (RS256 only) |
| Gateway rate limit per minute | 240 | 120 | 60 |
| OTel sampling | 1.0 | base default | 0.1 |
| `AGENT_SERVICE_KEY_MODE` | base default | base default | `strict` |
| Object store TLS and explicit credentials | no | no | required |
| `OPERATOR_SESSION_BYPASS` (console) | `true` (base) | `false`, secure cookies | `false`, secure cookies |
| Logs | text | text | JSON, `WARNING` |
| Artifact signing key | none | none | mounted from `ARTIFACT_SIGNING_KEY_FILE` |

Every service gets `ENVIRONMENT`; the installed app sends `desktop`. Staging and production refuse the
same weak settings; the table is in [SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md#environments).

Studio settings (`STUDIO_MEDIA_PROVIDER`, `STUDIO_MONTHLY_CAP_USD`, `STUDIO_VIDEO_ROUTES`
and the rest) are the same in every overlay and come from `.env`; see
[SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md). Text sent to a model is redacted and
screened in `llm_delegation` on every environment.

## Repository administration

- Protect `main` with required checks for CI, security and release-trust workflows.
- Turn on secret scanning and push protection.
