# Disaster Recovery Validation Runbook

Document number: TS-5.06
Document version: 2.4
Last updated: 2026-12-26
Status: Canonical
Audience: Platform Engineering, maintainers, and on-call responders

**Owner:** Platform Engineering
**Review cycle:** Quarterly

> The orchestrator's and the protocol bus's host ports are open after `make up`. In the installed
> app they are closed: add `-f deploy/docker-compose.ports.yaml` to the `up` command first.

## Overview

Drills that prove theStudio can be restored. Targets come from
[../DEPLOYMENT_DR_PLAYBOOK.md](../DEPLOYMENT_DR_PLAYBOOK.md): cold start in 30 minutes
or less, and no loss of productions or media beyond the last backup. The automated drill
(`make dr`, `scripts/run_automated_dr_drill.py`) covers Drill 1 in dry-run form; the others
are run by hand. Commands use the default Compose project; add `-p thestudio-app` for the
desktop stack. All drills use `STUDIO_MEDIA_PROVIDER=dry-run`, so nothing is billed.

## Every week by itself

The studio loads its newest backup into a database made for the test and compares it
([playbook](../DEPLOYMENT_DR_PLAYBOOK.md#from-the-console)). **Settings → Backups** shows
*Restore tested on …* or what failed; `POST /v1/maintenance/restore-test` starts one. The drills
below cover what that test can't: the SQL dumps, the volumes and the whole stack.

## Drill 1 — Database backup and restore

Prerequisites: the stack is running and holds at least one production that reached
screening.

```bash
DC="docker compose --env-file .env -f deploy/docker-compose.yaml"
# 1. Record counts
$DC exec postgres psql -U postgres ulr -c "SELECT status, COUNT(*) FROM productions GROUP BY status;"
# 2. Back up
$DC exec -T postgres pg_dump -U postgres ulr > /tmp/ulr_backup.sql
wc -l /tmp/ulr_backup.sql
# 3. Restore into a scratch database and compare
$DC exec postgres psql -U postgres -c "CREATE DATABASE ulr_restore_test;"
$DC exec -T postgres psql -U postgres ulr_restore_test < /tmp/ulr_backup.sql
$DC exec postgres psql -U postgres ulr_restore_test -c "SELECT status, COUNT(*) FROM productions GROUP BY status;"
# 4. Clean up
$DC exec postgres psql -U postgres -c "DROP DATABASE ulr_restore_test;"
```

Pass: the backup is non-empty, counts match, the restore has no errors and takes under
5 minutes.

## Drill 2 — Media backup and restore

```bash
docker run --rm -v thestudio_object-store-data:/data -v /tmp:/backup alpine \
  tar czf /backup/object-store.tgz -C /data .
docker volume create dr_object_store_test
docker run --rm -v dr_object_store_test:/data -v /tmp:/backup alpine \
  tar xzf /backup/object-store.tgz -C /data
docker run --rm -v thestudio_object-store-data:/a -v dr_object_store_test:/b alpine \
  sh -c 'cd /a && find . -type f | sort | xargs md5sum > /tmp/a; cd /b && find . -type f | sort | xargs md5sum > /tmp/b; diff /tmp/a /tmp/b && echo MATCH'
docker volume rm dr_object_store_test
```

Pass: `MATCH`, and the screening page plays a restored master after a full restore.

## Drill 3 — Cold start

```bash
date
make down            # keeps volumes
make up
sh scripts/wait_for_stack_ready.sh
curl -f http://localhost:8200/readyz
curl -f http://localhost:8201/health
curl -s -X POST http://localhost:8200/v1/productions -H "x-api-key: $ORCHESTRATOR_ADMIN_API_KEY" \
  -H "Content-Type: application/json" -d '{"title":"DR cold start","tier":"short","target_runtime_s":60}'
date
```

Pass: every container is healthy within 5 minutes, both health checks return 200, a draft
production is created, total time 15 minutes or less.

## Drill 4 — Orchestrator restart during a production

1. Start a dry-run production and call `/produce`.
2. While it is shooting: `docker compose ... kill orchestrator`, then `docker compose ... up -d`.
3. Within 90 seconds the production page says that the last run was interrupted. Then call `/produce` again.

Repeat with `restart` instead of `kill`: running work gets 45 seconds, then the same message.

Pass: the production is not lost or corrupted, the second run skips finished shots and
passes, spend holds are released or kept correctly (check the cost meter), and the
production reaches screening.

## Drill 5 — Redis outage

```bash
docker compose ... stop redis
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8200/readyz   # expect 503
docker compose ... start redis
sh scripts/wait_for_stack_ready.sh
```

Pass: the gateway reports not ready instead of crashing, `/readyz` recovers after Redis is
back, and productions are unchanged (they live in PostgreSQL).

## Evidence

Save each drill as `docs/evidence/dr/drill-<n>-<name>-YYYYMMDD.md` with the date, operator,
environment, command output, timings, the pass criteria ticked or explained, and a verdict
(PASS, PARTIAL or FAIL).

## Schedule

| Drill | Frequency | Last run |
|---|---|---|
| 1 — Database backup and restore | Monthly | Not yet run for theStudio |
| 2 — Media backup and restore | Monthly | Not yet run |
| 3 — Cold start | Before each release | Not yet run |
| 4 — Orchestrator restart | Quarterly | Not yet run |
| 5 — Redis outage | Quarterly | Not yet run |

## References

- [../DEPLOYMENT_DR_PLAYBOOK.md](../DEPLOYMENT_DR_PLAYBOOK.md)
- [../OPERATIONS_RUNBOOK.md](../OPERATIONS_RUNBOOK.md)
- theFactory's drill set: `docs/archive/factory-era/runbooks/dr_validation_runbook.md`
in git history ([how to read it](../DOCUMENTATION_INDEX.md#documents-that-left-the-tree))
