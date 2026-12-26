# API Reference

Document number: TS-3.02
Document version: 2.1
Last updated: 2026-12-26
Status: Canonical
Audience: Integrators, developers, operators, and auditors

theStudio ships two primary HTTP APIs backed by FastAPI:

- API Gateway: `http://localhost:8200`
- Orchestrator internal API: `http://localhost:8201`

> The orchestrator's and the protocol bus's host ports are open after `make up`. In the installed
> app they are closed: add `-f deploy/docker-compose.ports.yaml` to the `up` command first.

## Interactive Docs

When the services are running, FastAPI serves interactive docs by default:

- Gateway Swagger UI: `http://localhost:8200/docs`
- Gateway OpenAPI JSON: `http://localhost:8200/openapi.json`
- Orchestrator Swagger UI: `http://localhost:8201/docs`
- Orchestrator OpenAPI JSON: `http://localhost:8201/openapi.json`

## Versioned Specs In Repo

Committed OpenAPI snapshots are stored here:

- [../openapi/api-gateway.v1.json](../openapi/api-gateway.v1.json)
- [../openapi/orchestrator.v1.json](../openapi/orchestrator.v1.json)

Regenerate snapshots after route/schema changes:

```powershell
python scripts/export_openapi.py
```

Check committed snapshots without rewriting them:

```powershell
python scripts/export_openapi.py --check
```

`make validate` runs the non-mutating check so route/spec drift fails before
merge.

## Main gateway surfaces

- Productions: `/v1/productions`, `/v1/productions/{id}` and its steps (`/producer`,
  `/rights-review`, `/lock-brief`, `/script`, `/approve-estimate`, `/produce`, `/review`,
  `/acts`, `/masters`, `/assets`, `/bible`, `/cleanup`)
- Studio: `/v1/studio/providers`, `/v1/studio/spend`, `/v1/studio/references`,
  `/v1/studio/benchmark`
- Operations: `/v1/operations/summary`, `/agents`, `/agent-integrations`, `/agent-events`,
  `/events`, `/alerts`
- Live: `/v1/stream/state`
- Maintenance: `/v1/maintenance/backup`, `/v1/maintenance/backups`, `/v1/maintenance/restore`, `/v1/maintenance/diagnostics`

The full list is in [../ROUTES_REFERENCE.md](../ROUTES_REFERENCE.md).

## Auth modes

The gateway supports `api_key`, `hybrid` and `oidc`. See
[../API_INTEGRATION_GUIDE.md](../API_INTEGRATION_GUIDE.md) and
[../ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md](../ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md).

## Notes

- Writes are rate-limited per key.
- Orchestrator `/internal/*` routes need service credentials.
- Gateway and orchestrator routes accept `x-request-id` or `x-correlation-id` and echo the
  value as `X-Correlation-Id`.
- After a gateway route change, run `python scripts/export_openapi.py` and then
  `npm --prefix apps/mission-control run gen:api` so the console's generated types match.
