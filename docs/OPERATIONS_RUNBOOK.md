# Operations Runbook

Document number: TS-5.01
Document version: 2.8
Last updated: 2026-12-26
Status: Canonical
Audience: Operators, maintainers, and on-call responders

Day-to-day checks and recovery for a running theStudio stack. Commands assume the repo
root, a filled-in `.env`, and the default Compose project. The desktop installer runs the
same stack as project `thestudio-app`; add `-p thestudio-app` to `docker compose` commands
for it. Host ports are theStudio's own (theFactory's plus 100), so both stacks can run on
one machine.

## Core health checks

```bash
docker compose --env-file .env -f deploy/docker-compose.yaml ps
curl http://localhost:8200/health     # api-gateway
curl http://localhost:8201/health     # orchestrator (data plane, render worker, roster)
curl http://localhost:8202/health     # protocol-bus-mcp
curl http://localhost:8280/health     # dashboard, only with COMPOSE_PROFILES=dashboard
curl http://localhost:8200/readyz
curl http://localhost:8201/readyz
```

Only 8200 and 3200 are open in the installed app and after `make up-closed`. `make up` also
opens the others (`-f deploy/docker-compose.ports.yaml`), which the commands in this runbook
need; without it, run them inside a container with `docker compose exec`.

Host ports bind to `127.0.0.1` over plain HTTP; TLS is used between the services and the
data stores. Open the console at `http://localhost:3200`. The orchestrator's `/health`
reports Postgres, Redis, object store, Jaeger and protocol bus readiness,
provider preflight, and how many of the 38 roles have a heartbeat.

**Health** in the console shows the same in plain words, each problem with what to do. In the
desktop app it also asks Docker (`electron/service-health.ts`), so it works with every service
down. The same list as JSON: `GET /v1/operations/health`.

### From a reference number to the cause

Every error in the console ends with a reference, such as `k7f3-92qd-4m8x`. All log lines of that
action, its job and its renders carry it, in every service:

```bash
docker compose --env-file .env -f deploy/docker-compose.yaml logs | grep k7f3-92qd-4m8x
```

It is also in the activity log (`detail.request_id`) and in `studio_jobs.request_id`.

## Production smoke test (no spend)

With `STUDIO_MEDIA_PROVIDER=dry-run` nothing is billed and the shots are placeholders.
To prove the whole path up to a finished file, set `STUDIO_MEDIA_PROVIDER=sample` and
`RENDER_SAMPLE_CLIPS=1` instead: see [Sample mode](SETTINGS_REFERENCE.md#sample-mode).

```bash
KEY="x-api-key: $ORCHESTRATOR_ADMIN_API_KEY"
curl -X POST http://localhost:8200/v1/productions -H "$KEY" -H "Content-Type: application/json" \
  -d '{"title":"runbook smoke","tier":"short","target_runtime_s":60}'
curl http://localhost:8200/v1/productions/<production_id> -H "$KEY"
curl http://localhost:8200/v1/productions/<production_id>/events -H "$KEY"
```

The full walk-through (brief, lock, script, produce, screening) is in
[API_INTEGRATION_GUIDE.md](API_INTEGRATION_GUIDE.md) and, through the console, in
[setup/05-first-production.md](setup/05-first-production.md).

Recent productions straight from the database:

```bash
docker compose --env-file .env -f deploy/docker-compose.yaml exec postgres \
  psql -U postgres -d ulr -c "select production_id, status, updated_at from productions order by updated_at desc limit 5;"
```

## A production is stuck

1. Check its events: `GET /v1/productions/<id>/events`. The last event names the pass that
   was running (shoot, QC, narration, sound, thumbnail, render).
2. Check the orchestrator log for that production id:
   `docker compose ... logs orchestrator --tail 300 | grep <production_id>`.
3. Spend holds: a refused reservation stops the run with `SpendRefused` (scope `production`
   or `monthly`). Raise the production's cap or `STUDIO_MONTHLY_CAP_USD`, then run again.
4. Render: `docker compose ... logs render-worker --tail 200`. Long films render in staged
   jobs; a failed job leaves its inputs in the `render-jobs` volume.
5. The `ProductionStalled` alert fires when a production hasn't changed status for a long
   time. See [OBSERVABILITY_STACK.md](OBSERVABILITY_STACK.md).

Re-running `/produce` is safe: finished shots and passes are skipped.

## Protocol bus

- Health: `curl http://localhost:8202/health`
- Logs: `docker compose ... logs protocol-bus-mcp --tail 100`
- Restart: `docker compose ... restart protocol-bus-mcp`
- `POST /send` returns **409** on a repeated correlation id (replay detection, expected)
  and **503** when Redis is unreachable. Treat a 503 as a Redis incident.

More in [runbooks/protocol_bus_incident_runbook.md](runbooks/protocol_bus_incident_runbook.md).

## Monitoring stack

```bash
make monitor-up      # Prometheus 9090, Grafana 3001, Loki 3101, Alertmanager 9093, Jaeger 16786
make monitor-down
```

Alertmanager exits with the reason in its log until `PAGER_WEBHOOK_URL` in `.env` is a real address
that takes a webhook. `docker compose -f deploy/docker-compose.monitoring.yaml ps -a` shows it. The rest
of the monitoring and the studio itself run without it.

The monitoring stack joins the app's network `thestudio_hgr-network`. If the app runs
from the desktop installer (project `thestudio-app`), change the external network name in
`deploy/docker-compose.monitoring.yaml` to `thestudio-app_hgr-network`.

## Auth checks

Every gateway `GET` needs a key with the `read` role and every `POST` a key with `mutate`.

```bash
curl -o /dev/null -w "%{http_code}\n" http://localhost:8200/v1/productions                       # 401
curl -o /dev/null -w "%{http_code}\n" -H "x-api-key: $ORCHESTRATOR_READONLY_API_KEY" \
  -X POST http://localhost:8200/v1/productions -d '{}'                                               # 403
```

Per-role service keys (`STUDIO_NN_ROLE`) are checked as described in
[AGENT_SERVICE_KEY_ISOLATION.md](AGENT_SERVICE_KEY_ISOLATION.md). The production overlay sets
`AGENT_SERVICE_KEY_MODE=strict`.

## Redis TLS checks

```bash
docker compose -f deploy/docker-compose.yaml config | grep -E "ssl_cert_reqs=required|ssl_ca_certs"
docker compose -f deploy/docker-compose.yaml config | grep "redis-cli --tls --cacert"
```

## Postgres TLS and PgBouncer

The orchestrator talks to PostgreSQL through the `pgbouncer` sidecar in transaction
pooling mode. PgBouncer holds the `verify-full` TLS connection to Postgres; the
orchestrator to PgBouncer hop stays on the internal network. PgBouncer only lets the studio's
limited account (`POSTGRES_APP_USER`) through. The owner (`POSTGRES_USER`) connects to Postgres
directly (`MIGRATION_POSTGRES_URL`), for migrations, backups, restores and audit retention.

```bash
docker compose -f deploy/docker-compose.yaml config | grep "@pgbouncer:"
docker compose -f deploy/docker-compose.yaml config | grep -E "PGBOUNCER_SERVER_TLS_SSLMODE|PGBOUNCER_SERVER_TLS_CA_FILE"
docker compose --env-file .env -f deploy/docker-compose.yaml exec pgbouncer pg_isready -h localhost
python scripts/generate_postgres_tls_certs.py --force   # regenerate local certs
```

Transaction pooling rules: no session `SET`, no `LISTEN`/`NOTIFY`, no server-side prepared
statements. Every psycopg connection sets `prepare_threshold=None`; keep it that way.

## Changing the passwords of the services

Change them in `.env` (or `bash scripts/rotate_secrets.sh`), then make the containers again with
`make up`. `docker compose restart` keeps the old values.

- **Database owner** (`POSTGRES_PASSWORD`): each start of the `postgres` container first puts the
  password from the settings into the existing database (`deploy/postgres/owner-password.sh`,
  a server without network for about a second). The old password is not needed, and a stop at any
  moment is harmless, because the next start does it again.
- **Studio account** (`POSTGRES_APP_PASSWORD`): the orchestrator sets it at startup.
- **Redis, object store and service keys**: read from the settings at each start.

If the log of `postgres` says that the password was not matched, look at the lines above it: the
data folder could not be opened. The studio shows the database as away until that is fixed.

## The database or Redis is away

`/readyz` of the gateway and of the orchestrator turns to **503** within about 5 seconds and
back to **200** within a few seconds of the return; nothing needs a restart. `redis_ready`
and `db_ready` (orchestrator) or `redis_healthy` and `database_healthy` (gateway) say which one
it is. `/livez` and `/health` stay at 200, and the containers' health checks use those, so
Docker leaves the services alone. The tray shows *Studio reconnecting…*.

Requests that need the database answer 503 with `Retry-After: 5`. A change that was cut off
half way may or may not be saved: look before you send it again. PgBouncer tries PostgreSQL
again every 2 seconds (`SERVER_LOGIN_RETRY`) and refuses a query that waited 10 seconds for it.

If it lasts, look at `docker compose ... ps` and the logs of `postgres`, `pgbouncer` and `redis`.

## Activity log

`studio_audit` holds who approved what. It is never pruned. **Activity log → Who approved what**
checks it on every visit. If it says **Not verified**:

1. Export the log and keep the file, also when it does not verify.
2. Find out who can reach PostgreSQL with the owner's password. The studio itself has no way to
   change an entry, but a database command, `scripts/restore_postgres.ps1` or a restored volume can.
3. Compare with the container log. Every entry's number and hash is there:
   `docker compose -f deploy/docker-compose.yaml logs orchestrator | grep "activity log"`.
   The first number whose hash differs is where the change starts.

The log goes on after that, and keeps saying what was wrong. "The seal was made with another
secret" means that `APPROVAL_HMAC_SECRET` changed: the next entry seals the log again.

Check an export with `python scripts/verify_audit_export.py <file> --seal <seal on the page>`.

Not listed one by one: single model calls under a cap that was approved, such as the Producer
chat. The spend record has those. The log proves which key was used, not which person; on one PC
everyone at the console uses the same key.

## Audit tables and retention

`llm_usage_events`, `agent_action_events` and the other audit tables are append-only.
The studio's own account can add rows to them and nothing more
([STORAGE_LAYER.md](STORAGE_LAYER.md#database_accesspy)). Retention runs as the database's owner
through `prune_audit_tables(retention_days)` (default `AUDIT_RETENTION_DAYS`, 90):

```bash
make prune-audit                 # RETENTION_DAYS=30 make prune-audit to override
```

**Databases → Delete old event records** in the console does the same with the set number of days.
Neither touches the activity log or the spend record. The studio's own upkeep does the same once a day.

## Trash and deleting for good

A deleted production waits in **Productions → Trash** for `STUDIO_TRASH_DAYS`. Then
`studio_deletion.purge_expired` removes it. To see what still waits for its files to go:

```sql
SELECT * FROM studio_deleted_productions WHERE files_done_at IS NULL;
```

Such a row is normal for a short time, and while a backup runs. If it stays, the object store is
away or refuses; the orchestrator's log says "could not delete files of". Nothing has to be
repaired: the next run goes on. Do not delete rows of this table: they keep a restored older
backup from bringing the production back.

Media retention is separate: see **Housekeeping** in
[user/OPERATOR_GUIDE.md](user/OPERATOR_GUIDE.md). Cleanup previews by default. Only
finished films can be cleaned up on a timer, and only after a person has switched that on.

## Restart and recovery

`make down` stops the stack and **keeps** every named volume (`postgres-data`,
`redis-data`, `object-store-data`, `render-jobs`,
`mission-control-vault`). `make down-wipe` deletes them, including every production, all
media and the stored provider keys. Only use it on purpose.

1. Restart: `make down && make up`.
2. After changing TLS material: `make tls-certs && make down && make up`. The desktop app renews
   its own certificates.
3. Migration or database errors: `docker compose ... logs orchestrator --tail 200` and
   `docker compose ... logs postgres --tail 200`. A changed checksum on an applied migration
   stops startup; restore the original file. So does data made by a newer version (install
   that version) and a backup folder that can't be written; the log and the API say which.
4. Hard stop when Compose hangs: `python scripts/force_stop.py` (add `--wipe-volumes` only
   to delete data).

## Backups and disaster recovery

```bash
make backup                                  # scripts/backup_postgres.ps1: SQL dump, .sha256 and .json manifest
make backup-verify BACKUP_FILE=backups/<file>.sql
powershell -ExecutionPolicy Bypass -File scripts/restore_postgres.ps1 -BackupFile backups/<file>.sql
make dr                                      # automated DR drill, dry run; EXECUTE=1 to run it
```

The database holds briefs, scripts, shot plans, takes, reviews and spend. Media lives in
the object store (`object-store-data`); back that volume up too, or a restored database
will point at missing files. Keep daily backups for 14 days and weekly for 8 weeks. Full
procedure: [DEPLOYMENT_DR_PLAYBOOK.md](DEPLOYMENT_DR_PLAYBOOK.md) and
[runbooks/dr_validation_runbook.md](runbooks/dr_validation_runbook.md).

The studio itself backs up its database and all media to `output/backups` every day, keeps 7 daily
and 4 weekly backups, and tests a restore every week. **Settings → Backups** shows how that went
and brings a backup back; the desktop app also keeps a second copy on another drive. What it did
and when it tries again is in the table `studio_upkeep` and in the orchestrator's log. An update that changes the database first saves it
there as `studio-before-update-…`; the update waits when that folder can't be written.
Restoring never lowers the spend counted this month. **Settings → Support file** makes a
file for someone who helps, without private data ([ELECTRON_INSTALLER.md](ELECTRON_INSTALLER.md)).

## Optional data plane

Alerts such as `ObjectStorageAdapterNotReady` follow
[runbooks/optional_data_plane_incident_runbook.md](runbooks/optional_data_plane_incident_runbook.md).

```bash
curl http://localhost:8201/health | jq ".object_storage_ready"
curl http://localhost:8201/metrics | grep orchestrator_optional_adapter_
```

## Automation scripts

| Task | Command |
|---|---|
| Pre-deploy checks | `make predeploy` (`scripts/pre_deploy_check.ps1`) |
| Perf smoke (creates draft productions) | `make perf` (`scripts/perf_smoke.ps1`) |
| Long-duration reliability | `powershell -ExecutionPolicy Bypass -File scripts/reliability_qualification.ps1 -InjectOrchestratorRestart` |
| Verify reliability evidence | `python scripts/verify_reliability_evidence.py --evidence-file docs/evidence/reliability_qualification_baseline_YYYY-MM-DD.json` |
| Operator auth matrix (`api_key`, `hybrid`, `oidc`) | `make oidc-matrix` |
| Live production flow test | `make test-live-extended` |
| Console end-to-end tests | `cd apps/mission-control && npm run test:e2e` |
| Code sweep | `make sweep` |
| DORA summary | `make dora-metrics` |

The reliability script sends `POST /v1/productions` (draft productions, no spend) while
probing readiness. Its JSON still uses `mission_*` field names from theFactory.

## Release environments and approvals

The `Build & Release` workflow (`.github/workflows/release.yml`) runs on `v*` tags and is
gated by two GitHub Environments, configured once under **Settings → Environments**:

| Environment | Job | Purpose | Configuration |
|---|---|---|---|
| `staging` | `staging-validation` | Checks the tag and signing before anything is published | Optional reviewers or wait timer |
| `production` | `installer` | Builds the Windows installer; nothing is published yet | At least one required reviewer; code-signing secrets `CSC_LINK`, `CSC_KEY_PASSWORD` |
| `production` | `publish` | Names the images and publishes the release, after the installer was tested on Windows | The same reviewers; `UPDATE_SIGNING_KEY` ([how to make it](ELECTRON_INSTALLER.md#the-update-key)) |

Until reviewers are added the environments exist but don't gate anything.
