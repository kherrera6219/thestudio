# Compose Environment Profiles

Document number: TS-5.04
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Operators, maintainers, and release engineers

## Purpose

How theStudio's Compose files fit together and what changes between dev, staging and
production.

## Files

| File | Role |
|---|---|
| `deploy/docker-compose.yaml` | The whole stack and its hardening defaults. Compose project `thestudio`. Services: `api-gateway`, `orchestrator`, `render-worker`, `protocol-bus-mcp`, `dashboard`, `mission-control` (the console), `postgres`, `pgbouncer`, `redis`, `qdrant`, `neo4j`, `object-store` (SeaweedFS), `jaeger` |
| `deploy/docker-compose.dev.yaml` | Dev overlay |
| `deploy/docker-compose.staging.yaml` | Staging overlay |
| `deploy/docker-compose.prod.yaml` | Production overlay |
| `deploy/docker-compose.installer.yaml` | Used by the Windows desktop app: pulls prebuilt `thestudio-*` images instead of building; run as project `thestudio-app` |
| `deploy/docker-compose.monitoring.yaml` | Prometheus, Grafana, Loki, Alertmanager; joins the app network |

## Commands

```bash
make up                                                     # base stack, builds images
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
- Compose files carry no live secrets. Keys come from `.env`, the shell, or a secret
  manager. With `ENVIRONMENT=production` the orchestrator refuses to start with the
  default object-store credentials.
- Local TLS material comes from `scripts/generate_dev_tls_certs.sh` (or `.ps1`) and
  `scripts/generate_postgres_tls_certs.py`; no private keys are tracked.

## Environment deltas

| Setting | Dev | Staging | Prod |
|---|---|---|---|
| `AUTH_MODE` (gateway) | `api_key` | `hybrid` | `oidc` (RS256 only) |
| Gateway rate limit per minute | 240 | 120 | 60 |
| OTel sampling | 1.0 | base default | 0.1 |
| `AGENT_SERVICE_KEY_MODE` | base default | base default | `strict` |
| Object store TLS and explicit credentials | no | no | required |
| `OPERATOR_SESSION_BYPASS` (console) | `true` (base) | `true` (base) | `false`, secure cookies |
| Logs | text | text | JSON, `WARNING` |
| Artifact signing key | none | none | mounted from `ARTIFACT_SIGNING_KEY_FILE` |

Studio settings (`STUDIO_MEDIA_PROVIDER`, `STUDIO_MONTHLY_CAP_USD`, `STUDIO_VIDEO_ROUTES`
and the rest) are the same in every overlay and come from `.env`; see
[SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md). The prod overlay also sets
`PROMPT_GUARD_MODE=block` and `PII_GUARD_MODE=redact`; the current production routes don't
read them, because text calls are redacted and screened in `llm_delegation` on every
environment.

## Repository administration

- Protect `main` with required checks for CI, security and release-trust workflows.
- Turn on secret scanning and push protection.
