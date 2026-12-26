# API Reference

Document number: TS-3.02
Document version: 2.3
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

## Changing the API without breaking programs

The console and the scripts of other people use `/v1`. What it promises:

- **A version is for the whole path.** `/v1` stays as it is while anything uses it. A change that
  cannot be made in an additive way gets a new operation, or, for a new design of the whole
  API, `/v2` next to `/v1`.
- **Additions can come at any time:** new operations, optional parameters and fields, new
  fields in answers, new values in an answer's `enum`, new error codes. A program has to ignore
  what it does not know.
- **These are breaks:** an operation, parameter or field is gone; something must be sent that
  was optional; a value that was taken is refused; an answer's field has another type, can be
  null or can be missing where it could not before; an answer has another status or media type;
  an open operation needs a key. The words in `message` and `next_step` are not a promise, the
  `code` is.

CI compares `docs/openapi/api-gateway.v1.json` with the one of the base branch and stops a
break. The same check, before you push:

```powershell
python scripts/check_api_breaks.py --base origin/main
```

It compares descriptions, so it does not see a field that keeps its type and gets another
meaning: do not do that, add a field. The orchestrator's `/internal` API is not public and not
checked; the gateway and the orchestrator are always updated together.

**Retiring something old:**

1. Add the new way. The old one keeps working and has `deprecated=True` in its route, so that
   it shows in the description; its text says what to use instead.
2. Say so in the CHANGELOG under *Deprecated*, with the first version and date it can go.
3. Keep it for at least two minor versions and 90 days, whichever is longer.
4. Remove it with an accepted break, and list it in the CHANGELOG under *Removed*.

**A break on purpose** (step 4, a security fix, or a description that was wrong): add each
line that the check prints to
[../openapi/accepted-breaks.json](../openapi/accepted-breaks.json), in the same pull request:

```json
{ "break": "GET /v1/old: the operation is gone", "reason": "Deprecated since 1.4, see CHANGELOG.", "date": "2027-04-01" }
```

The entries stay as a record. Each counts only in the change that adds it.

## Main gateway surfaces

- Productions: `/v1/productions`, `/v1/productions/{id}` and its steps (`/producer`,
  `/rights-review`, `/lock-brief`, `/script`, `/approve-estimate`, `/produce`, `/review`,
  `/acts`, `/masters`, `/assets`, `/bible`, `/cleanup`)
- Studio: `/v1/studio/providers`, `/v1/studio/spend`, `/v1/studio/references`,
  `/v1/studio/benchmark`
- Operations: `/v1/operations/summary`, `/agents`, `/agent-integrations`, `/agent-events`,
  `/events`, `/alerts`, `/health`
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
- Every answer is described in `shared_runtime/api_models/` and every error has one format
  ([../ERROR_CODES.md](../ERROR_CODES.md)). An answer that does not fit its description fails in
  the tests; in a running studio it is served as it is and noted in the log.
- After a gateway route change, run `python scripts/export_openapi.py` and then
  `npm --prefix apps/mission-control run gen:api` so the console's generated types match.
