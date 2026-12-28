# Deployment, Backup & Disaster Recovery Playbook

Document number: TS-5.02
Document version: 2.6
Last updated: 2026-12-26
Status: Canonical  
Audience: Operators, maintainers, incident responders, and release owners

## Table of Contents

- [Pre-Deployment Checklist](#pre-deployment-checklist)
- [Deployment Procedure](#deployment-procedure)
- [Rollback Procedure](#rollback-procedure)
- [Backup Procedures](#backup-procedures)
- [Restore Procedures](#restore-procedures)
- [Disaster Recovery Playbook](#disaster-recovery-playbook)
- [Service Failure Playbooks](#service-failure-playbooks)
- [Reliability Qualification](#reliability-qualification)
- [Console E2E Verification](#console-e2e-verification)
- [Automation Scripts Reference](#automation-scripts-reference)

---

## Pre-Deployment Checklist

Before any deployment, run the full preflight check:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/pre_deploy_check.ps1
```

This validates:
- [ ] Docker Compose file syntax
- [ ] Schema file validity
- [ ] Service health/readiness endpoints reachable
- [ ] OpenAPI export completes successfully
- [ ] Environment template variables present

Also run:

```bash
make audit          # All 21 production audit checks must pass
make promotion-gate # Promotion policy must yield APPROVED
```

The promotion gate writes `reports/promotion-decision.local.json`. If the decision is `BLOCKED`, do not proceed.

---

## Deployment Procedure

### Standard Deployment (Core Stack)

```bash
# 1. Stop current stack
docker compose -f deploy/docker-compose.yaml down

# 2. Pull latest images / rebuild
docker compose -f deploy/docker-compose.yaml build --no-cache

# 3. Start stack
docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.ports.yaml up -d

# 4. Wait for health (all services should show healthy within 60s)
docker compose -f deploy/docker-compose.yaml ps

# 5. Verify endpoints
curl http://localhost:8200/health
curl http://localhost:8201/health
curl http://localhost:8202/health
curl http://localhost:8280/health
```

All 38 studio roles run inside the orchestrator; there is no per-agent container
profile. Media rendering runs in `render-worker` on the internal `render-net` network.

### Monitoring Stack Deployment

```bash
docker compose -f deploy/docker-compose.monitoring.yaml up -d
```

Verify:
- Prometheus: `http://localhost:9090`
- Grafana: `http://localhost:3001` (log in with `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD`)
- Alertmanager: `http://localhost:9093`
- Jaeger: `http://localhost:16786` (only with `COMPOSE_PROFILES=tracing`)

### Zero-Downtime Deployment (Planned)

Currently, the stack requires a brief ~30s downtime window on restart. For production multi-instance deployments, use a load balancer with rolling container replacement.

---

## Rollback Procedure

```bash
# 1. Stop current stack
docker compose -f deploy/docker-compose.yaml down

# 2. Checkout previous release tag
git checkout <previous-tag>

# 3. Restore database if migration was applied (see Restore section)
powershell -ExecutionPolicy Bypass -File scripts/restore_postgres.ps1 \
  -BackupFile backups/<pre-deploy-backup>.sql

# 4. Rebuild and restart
docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.ports.yaml up -d --build

# 5. Validate
curl http://localhost:8200/health
make audit
```

> **Important:** Always take a backup (`make backup`) immediately before deploying. Label it with the commit SHA.

### Going back with the backup made before the update

The first start of a new version saves the database as `studio-before-update-…` in the
backup folder before changing it. An older version refuses, or does not understand, a
database that a newer one has changed, so it needs an empty one:

1. Stop the stack. Remove only the PostgreSQL volume (`postgres-data`); keep
   `object-store-data`, which holds the media.
2. Start the older version. It makes an empty database.
3. Versions from before 2026-12-26 do not list these backups: rename the folder to
   `studio-backup-…` with the same date and time.
4. Restore it in **Settings → Backups**.

Spending since the update is not in that backup. Lower `STUDIO_MONTHLY_CAP_USD` for the
rest of the month by what was spent.

---

## Backup Procedures

The studio backs itself up every day; see [From the console](#from-the-console). That is all the
desktop app needs. The scripts below are for server installs.

### PostgreSQL Backup

```powershell
# Standard backup (creates backups/ulr_YYYYMMDD_HHMMSS.sql)
powershell -ExecutionPolicy Bypass -File scripts/backup_postgres.ps1

# CI/dry-run validation (no actual dump, validates connectivity)
powershell -ExecutionPolicy Bypass -File scripts/backup_postgres.ps1 -DryRun
```

Via make:
```bash
make backup
```

### Backup Retention Policy

Of the SQL dumps made with these scripts (the studio's own backups have
[their own rule](#from-the-console)):

| Frequency | Retention |
|-----------|-----------|
| Daily | 14 days |
| Weekly | 8 weeks |
| Pre-deployment | Indefinite (label with commit SHA) |

### From the console

**Settings → Backups** shows the last backup and its age, the last restore test, the second
copy and the next run, and can back up, test and restore at once.

- **Every day by itself.** A backup is due 22 hours after the last one. A day missed because the
  PC was off is made up a few minutes after the next start, once, and never while a film is being
  made. A failure is shown and tried again after 30 minutes, then ever later, up to 6 hours apart.
- **Media is stored once.** The backup folder holds one folder per backup (database tables and a
  manifest) and `media-pool`, where each media file is stored once under its SHA-256. A second
  backup adds only the new files. A backup made before this version is a folder of its own with
  its media inside; it still restores, but versions older than this one can't read the new kind.
- **What is kept.** Of the daily backups the newest of each of 7 days and of each of 4 weeks. A
  backup you made yourself stays until you delete its folder. The database copies made before an
  update or a restore stay 30 days, and always the newest three. Media that no backup needs is
  removed a day later. If a manifest can't be read, no media is removed at all.
- **Free space is checked first**; a backup that would fill the drive is not begun.
- **Every week a restore is tested**: the newest backup is loaded into a database made for the
  test and dropped afterwards, never into the real one. It checks every table file, the row
  counts, the activity log's chain, the size of every media file, and the checksums of a random
  sample of 25. A damaged media file is set aside, and the next backup stores it again.

`STUDIO_UPKEEP=off` stops all of this ([SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md)).

#### The second copy

A backup on the PC's own drive does not survive that drive. In the desktop app choose **Second
copy → Choose a place**: a USB drive, a network folder or a folder that a cloud service syncs.
The app makes a folder `theStudio backups` there and, after each backup and whenever the drive is
back, copies what is new. Each file is written under a temporary name, read back, checked and
only then renamed. Files already there are read again about once a month. It keeps 7 daily
and 8 weekly backups, and deletes only what this installation wrote. After 7 days without a
second copy the app says so.

#### On a new PC, after the old one is lost

A backup holds no passwords or keys and is not encrypted. So it needs **no key or password from
the old PC** to be restored, and whoever has the drive can see your films: keep it in a safe
place, or on an encrypted drive (BitLocker).

1. Install theStudio on the new PC and start it once. It makes new passwords by itself.
2. Plug in the drive. **Settings → Backups → Second copy → Choose a place**, and pick the folder
   that holds `theStudio backups` (or that folder itself).
3. Press **Bring … backups to this PC** and wait until it is done.
4. Press **Restore** at the newest backup.
5. Enter the provider API keys again in **Settings → API keys**. They are in no backup: keep them
   in a password manager, or make new ones at the providers.

Without the desktop app, copy the folders inside `theStudio backups` (`studio-…` and `media-pool`)
to `output/backups` and restore in the console. The activity log starts anew on the new PC, and
the old entries are added to it.

### What a restore leaves alone

A restore keeps the spending recorded since the backup, so the monthly cap still counts it.
It does not roll the activity log back either: the log goes on and says what was restored. On a
new PC the backup's own entries are added to the new log. `scripts/restore_postgres.ps1` works on
the whole database and does replace the log; export it first.

### Media backups

The database backup holds briefs, scripts, shot plans, takes, reviews and spend, but not
the media. Shots, renders, masters and provenance manifests live in the object store
(volume `object-store-data`, bucket from `OBJECT_STORAGE_BUCKET`). Back up that volume on
the same schedule, or a restored database will point at missing files:

```bash
docker run --rm -v thestudio_object-store-data:/data -v "$PWD/backups":/backup alpine \
  tar czf /backup/object-store-$(date +%Y%m%d).tgz -C /data .
```

Use `thestudio-app_object-store-data` for the desktop installer's stack. The operator
vault (stored provider keys) is in `mission-control-vault`, encrypted with AES-256-GCM under
`MISSION_CONTROL_ADMIN_KEY` from `.env`. A vault backup is useless without that key.

### Backup Storage

Backups are written to `backups/` in the repository root. For production:
- Copy backups to an off-host location (SeaweedFS/S3, external S3, network share)
- Do **not** commit backup files to Git

---

## Restore Procedures

### Full PostgreSQL Restore

```powershell
powershell -ExecutionPolicy Bypass -File scripts/restore_postgres.ps1 \
  -BackupFile backups/ulr_YYYYMMDD_HHMMSS.sql
```

### Manual Restore (emergency)

```bash
# 1. Stop all services (to prevent writes during restore)
docker compose -f deploy/docker-compose.yaml stop api-gateway orchestrator render-worker

# 2. Drop and recreate database
docker exec thestudio-postgres-1 psql -U postgres -c "DROP DATABASE IF EXISTS ulr;"
docker exec thestudio-postgres-1 psql -U postgres -c "CREATE DATABASE ulr;"

# 3. Restore from backup
docker exec -i thestudio-postgres-1 psql -U postgres -d ulr < backups/<backup-file>.sql

# 4. Verify row counts
docker exec thestudio-postgres-1 psql -U postgres -d ulr \
  -c "SELECT table_name, n_live_tup FROM pg_stat_user_tables ORDER BY n_live_tup DESC;"

# 5. Restart services
docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.ports.yaml up -d
```

### Validate Restore

```bash
curl http://localhost:8200/health
curl http://localhost:8201/health
# List productions and confirm the restored ones are there:
curl -H "x-api-key: $ORCHESTRATOR_READONLY_API_KEY" http://localhost:8200/v1/productions
```

---

## Disaster Recovery Playbook

### RTO / RPO Targets

| Metric | Target | How Achieved |
|--------|--------|-------------|
| **RTO** (Recovery Time Objective) | 30 minutes | Pre-built images + scripted restore |
| **RPO** (Recovery Point Objective) | 24 hours | Daily backup by the studio itself |
| **MTTR** (Mean Time to Recovery) | 15 minutes | Automated DR drill script with step-by-step playbook |

### DR Drill Execution

Run monthly to validate the playbook:

```powershell
# Full drill (requires running stack)
powershell -ExecutionPolicy Bypass -File scripts/dr_drill.ps1

# CI-safe dry-run (validates script logic without real disruption)
powershell -ExecutionPolicy Bypass -File scripts/dr_drill.ps1 -DryRun
```

The drill validates:
1. Service readiness before disruption
2. Fresh backup creation and file integrity check
3. Database readability post-backup
4. Recovery confirmation

### Phase 17 Evidence Bundle

For release hardening, pair the DR report with a fresh qualification summary and
Phase 17 evidence bundle:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/dr_drill.ps1 -DryRun -Timestamp phase17_YYYYMMDD
python scripts/qualification_gate_summary.py --output-file docs/evidence/qualification_gate_summary_phase17_YYYY-MM-DD.json
python scripts/phase17_release_hardening_evidence.py `
  --dr-report-file reports/dr-drill-latest.json `
  --qualification-summary-file docs/evidence/qualification_gate_summary_phase17_YYYY-MM-DD.json `
  --output-file docs/evidence/phase17_dr_release_hardening_YYYY-MM-DD.json
```

`qualification_gate_summary.py` is allowed to return non-zero when required live
evidence is stale. That is the expected fail-closed release posture; do not
promote until the qualification suites are rerun and the promotion gate is
approved.

### Total Stack Loss — Step-by-Step

| Step | Action | Command |
|------|--------|---------|
| 1 | Verify host is reachable | `ping <host>` |
| 2 | Check Docker service | `docker info` |
| 3 | Clone/update repository | `git clone https://github.com/kherrera6219/thestudio && cd thestudio` |
| 4 | Configure environment | `cp .env.example .env` then edit |
| 5 | Start stack | `docker compose -f deploy/docker-compose.yaml -f deploy/docker-compose.ports.yaml up -d --build` |
| 6 | Restore database and media | `scripts/restore_postgres.ps1 -BackupFile <latest>`, then untar the object store backup into its volume. Or, with the studio's own backups: copy them to `output/backups` and restore in **Settings → Backups** |
| 7 | Verify health | `curl http://localhost:8200/health` |
| 8 | Run audit | `make audit` |
| 9 | Run a dry-run production | See [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md#production-smoke-test-no-spend) |
| 10 | Restore monitoring | `docker compose -f deploy/docker-compose.monitoring.yaml up -d` |

---

## Service Failure Playbooks

### Gateway Unreachable (`:8200`)

```bash
docker compose -f deploy/docker-compose.yaml logs api-gateway --tail 100
docker compose -f deploy/docker-compose.yaml restart api-gateway
```

Common causes: Redis unavailable · Port conflict · Invalid `.env` configuration

### Orchestrator Crash

```bash
docker compose -f deploy/docker-compose.yaml logs orchestrator --tail 200
# Check for migration checksum errors, settings guardrails or provider preflight errors
docker compose -f deploy/docker-compose.yaml restart orchestrator
```

Within about 75 seconds the runs that broke off are marked interrupted and their money is
closed. They pick up again when you press **Carry on** (or call `/produce`); finished shots and
passes are skipped. Nothing paid starts by itself.

### Render Worker Failure

```bash
docker compose -f deploy/docker-compose.yaml logs render-worker --tail 200
docker compose -f deploy/docker-compose.yaml restart render-worker
```

A restart ends the render that is running; **Carry on** renders it again. Films are rendered one at
a time, so a second one waits.

Common causes: out of memory on a long film (`RENDER_MEM_LIMIT`, default 3 GB; inputs over
`RENDER_MAX_INPUT_BYTES`, default 1.5 GB, go through staged jobs), a full `render-jobs` volume, or a missing C2PA signer when
signing is on (see `deploy/c2pa/README.md`).

### Database Migration Failure

```bash
docker compose -f deploy/docker-compose.yaml logs orchestrator --tail 200 | grep -i migration
# Check for SQL errors, version conflicts, or permission issues
# A changed checksum on an applied V0NN_*.sql stops startup: restore the original file.
# Never edit an applied migration; add a new one.
```

- **A failed script** is undone completely and tried again every few seconds. The data as it
  was before the update is in `studio-before-update-…`.
- **"made by a newer version of theStudio":** install that version or a newer one.
- **"could not save a copy first":** make the backup folder (`output/backups`) writable for
  the orchestrator (user id 10001 on Linux), or free disk space.

---

## Reliability Qualification

Run monthly or before major releases to validate sustained-load behavior:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/reliability_qualification.ps1 -InjectOrchestratorRestart
```

Via make:
```bash
make reliability
```

The script:
- Runs time-based sustained load (configurable duration)
- Monitors readiness endpoints throughout
- Injects a controlled disruption (orchestrator restart)
- Validates recovery within acceptable window
- Emits JSON evidence: `docs/evidence/reliability_qualification_baseline_*.json`

**Pass criteria:** Success rate ≥ 95% · p95 latency ≤ configured threshold · Recovery within 60s

---

## Console E2E Verification

After any deployment, run the console's Playwright suite:

```bash
cd apps/mission-control
npm run test:e2e
```

Or via make:
```bash
make test-ui-e2e
```

It covers a production from idea to a running shoot, the operations and agents pages
(all 38 roles), settings and the vault, the protocol bus and databases pages, error states
(gateway 503) and accessibility checks. The Electron suite (`e2e/electron.spec.ts`) checks
that the desktop app opens its window and blocks external URLs.

---

## Automation Scripts Reference

| Script | Make Target | What It Does |
|--------|-------------|-------------|
| `scripts/pre_deploy_check.ps1` | `make predeploy` | Preflight validation suite |
| `scripts/backup_postgres.ps1` | `make backup` | PostgreSQL backup |
| `scripts/restore_postgres.ps1` | — | PostgreSQL restore from file |
| `scripts/run_automated_dr_drill.py` / `scripts/dr_drill.ps1` | `make dr` / `make dr-ps1` | Disaster recovery drill |
| `scripts/perf_smoke.ps1` | `make perf` | Performance smoke test |
| `scripts/reliability_qualification.ps1` | `make reliability` | Sustained-load reliability test |
| `scripts/debug_sweep.ps1` | `make sweep` | Debug and code sweep |
| `scripts/production_review_audit.py` | `make audit` | 21-check production audit |
| `scripts/promotion_gate.py` | `make promotion-gate` | Release promotion policy evaluation |
