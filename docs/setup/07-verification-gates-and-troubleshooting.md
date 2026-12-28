# Step 07 — Checks and Troubleshooting

Document number: TS-1.08
Document version: 2.2
Last updated: 2026-12-26
Status: Canonical
Audience: Developers, reviewers, and operators

Run these before opening a pull request, and use the table in section 2 when something does
not start or a production stops.

---

## 1. Repository checks

From the repository root, with `.venv` active. Every command must exit `0`.

### Python: lint, types, docs, schemas, OpenAPI, audit

```powershell
ruff check services shared_runtime tests scripts
ruff format --check services shared_runtime tests scripts
mypy
python scripts/validate_documentation.py
python scripts/validate_schemas.py
python scripts/export_openapi.py --check
python scripts/production_review_audit.py
```

`make lint` runs the first three; `make validate` runs the whole set plus the tests and the
console checks.

### Python tests

When a studio stack is running on the same machine, point the live-stack tests at a dead
port so they skip instead of calling your local services:

```powershell
$env:LIVE_GATEWAY_URL = "http://127.0.0.1:1"
$env:LIVE_ORCHESTRATOR_URL = "http://127.0.0.1:1"
pytest -n 4 -q
```

`make test` adds the coverage gates (90% overall, 90% lines, 70% branches, and the
per-module floors in the `Makefile`, which `ci.yml` repeats). The render-worker tests need
`ffmpeg` on the host; the storage tests need PostgreSQL (the fixture starts one with
`initdb` when it can, or set `STUDIO_PG_TEST_DSN` in `key=value` form, for example
`host=127.0.0.1 port=5432 user=postgres dbname=postgres`). Live media tests only run with
`STUDIO_LIVE_MEDIA_TESTS=1` and a real key, and they cost money.

### Console

```powershell
npm --prefix apps/mission-control run lint
npm --prefix apps/mission-control run test
npm --prefix apps/mission-control run test:e2e
```

After any gateway route change, regenerate in this order:
`python scripts/export_openapi.py`, then `npm --prefix apps/mission-control run gen:api`.
CI fails when the generated API types are out of date.

More detail: [`../TESTING_QUALITY_GATES.md`](../TESTING_QUALITY_GATES.md).

## 2. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `check_env.py` fails on a `#` | An inline comment on a value line | Move the comment to its own line |
| PostgreSQL or Redis TLS errors | Certificates missing or stale | `make tls-certs` (or the script with `-Force`), then restart `postgres`, `pgbouncer`, `redis` |
| Vault keys gone after a restart | `MISSION_CONTROL_ADMIN_KEY` is not 64 hex characters | Set a 64-hex value; re-enter the keys |
| `HTTP 421` or `403` from the console | Host check in `apps/mission-control/proxy.ts` | Use `localhost:3200`, or add the hostname to `MISSION_CONTROL_ALLOWED_HOSTS` |
| Port already in use | Another stack, often theFactory on the old ports, or a second studio stack | theStudio uses ports +100 from theFactory; stop the other `thestudio` or `thestudio-app` stack, or change the `*_HOST_PORT` values |
| Key **Test** fails | The provider key has no API billing | Turn on billing for the API project; chat subscriptions do not cover API calls |
| Production stops at the cap | The production or monthly cap was reached | Raise it; see the [operator guide](../user/OPERATOR_GUIDE.md#money-and-holds) |
| Prompts held for Legal, or QC "not reviewed" | No working text model | Fix the text key, or set `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS=1` / `STUDIO_ALLOW_UNREVIEWED_QC=1` |
| No master after a run | Render failed | `docker compose -f deploy/docker-compose.yaml logs render-worker orchestrator` |
| Placeholder media in a real run | `STUDIO_MEDIA_PROVIDER=dry-run` | Set it to `gemini` and restart the orchestrator |
| Provider `429` or "spending cap" | The provider's own budget | Raise it in the provider console |
| Someone wants to help and needs facts | | **Settings → Support file**. It holds no private data and is only saved, not sent |

## 3. Everyday commands

| Command | What it does |
|---|---|
| `make up` / `make down` | Start or stop the stack (data kept) |
| `make down-wipe` | Stop and delete every volume, including the vault |
| `make topology` | Show the running topology and matching commands |
| `make validate` | Lint, types, docs, OpenAPI, schemas, tests and console checks |
| `make openapi` | Regenerate `docs/openapi/*.v1.json` |
| `make monitor-up` | Start Prometheus, Alertmanager, Grafana and Loki |
| `make backup` / `make dr` | PostgreSQL backup / DR drill (preview unless `EXECUTE=1`) |

---

**Back to:** [Setup overview](README.md) · [Documentation index](../DOCUMENTATION_INDEX.md)
