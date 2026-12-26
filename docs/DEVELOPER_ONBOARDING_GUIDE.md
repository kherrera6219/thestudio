# Developer Onboarding Guide

Document number: TS-6.04
Document version: 2.2
Last updated: 2026-12-26
Status: Canonical
Audience: New contributors

Your first day on theStudio: tools, a running stack, a dry-run production and the tests.
The full setup guide, with every secret explained, is [setup/README.md](setup/README.md).

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Docker Desktop | Current | Compose v2 included; on Windows with WSL 2 |
| Python | 3.14 | Matches the service images (`python:3.14-slim-trixie`) |
| Node.js | 24 | npm comes with it |
| Git | Any | |
| `make` | Any | Git Bash, WSL, or `winget install GnuWin32.Make` on Windows |
| FFmpeg | Any recent | Only to run render-worker tests outside Docker |
| PowerShell | 5.1+ | Some operational scripts are `.ps1` |

theStudio uses its own ports and Compose project, so it can run next to theFactory on the
same machine.

## Set up

```bash
git clone https://github.com/kherrera6219/thestudio
cd thestudio
cp .env.example .env
```

Fill in `.env` as described in [setup/02-environment-and-secrets.md](setup/02-environment-and-secrets.md)
(it includes a script that replaces every `CHANGE_ME` with a fresh secret). Leave
`STUDIO_MEDIA_PROVIDER=dry-run` for now: nothing is billed and shots are placeholders.
Provider keys go in the console vault later, never in chat or commits.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt \
  -r services/api-gateway/requirements.txt \
  -r services/orchestrator/requirements.txt \
  -r services/render-worker/requirements.txt \
  -r services/protocol-bus-mcp/requirements.txt \
  -r services/dashboard/requirements.txt
cd apps/mission-control && npm ci && cd ../..
```

## Start the stack

```bash
make up            # Windows: makes local TLS certs (PowerShell), then builds and starts everything
# Linux or macOS, where make's cert step needs PowerShell:
sh scripts/generate_dev_tls_certs.sh
docker compose --env-file .env -f deploy/docker-compose.yaml -f deploy/docker-compose.ports.yaml up -d --build
docker compose --env-file .env -f deploy/docker-compose.yaml ps
curl http://localhost:8200/readyz
curl http://localhost:8201/health
```

Open the console at `http://localhost:3200`. Optional monitoring: `make monitor-up`.

## Make a dry-run production

In the console: **Productions → New**, talk to the Producer, lock the brief, write the
script, run the production, then watch it in **Screening**. The same steps by API are in
[API_INTEGRATION_GUIDE.md](API_INTEGRATION_GUIDE.md).

## Run the tests

```bash
LIVE_GATEWAY_URL=http://127.0.0.1:1 LIVE_ORCHESTRATOR_URL=http://127.0.0.1:1 pytest -n 4
make test          # with coverage floors
make lint
make audit
cd apps/mission-control && npm run lint && npm test && npm run build
```

Storage tests need PostgreSQL 16 (see [TESTING_QUALITY_GATES.md](TESTING_QUALITY_GATES.md)).

## Find your way around

| Start with | Why |
|---|---|
| `services/orchestrator/orchestrator/studio/roster.py` | The 38 roles |
| `services/orchestrator/orchestrator/studio/brief.py` | What a production is |
| `services/orchestrator/orchestrator/routes/productions/` | Every production step the API exposes |
| `services/orchestrator/orchestrator/studio_qc.py` | `run_production`: shoot, QC, narration, sound, thumbnail, render |
| `services/render-worker/render_worker/` | How masters are made |
| `apps/mission-control/app/(shell)/productions/` | The console's production pages |

[ARCHITECTURE.md](ARCHITECTURE.md) explains how they connect.

## Common problems

| Symptom | Fix |
|---|---|
| Redis or Postgres logs mention missing cert files | Regenerate certs (`make tls-certs` or the `.sh` script), then restart the stack |
| Gateway returns 503 | Orchestrator or Redis is down: `docker compose ... logs orchestrator --tail 100` |
| Orchestrator exits on start | A migration failed or a startup guardrail tripped; read the last log lines |
| Port already in use | Change the `*_HOST_PORT` variable in `.env` (for example `API_GATEWAY_HOST_PORT`) |
| Console shows API errors | `NEXT_PUBLIC_API_BASE_URL` must point at the gateway (`http://localhost:8200`) |
| Coverage gate fails | `python scripts/check_coverage_thresholds.py --coverage-file coverage.xml` shows which module |

More in [setup/07-verification-gates-and-troubleshooting.md](setup/07-verification-gates-and-troubleshooting.md).

## Day-1 checklist

- [ ] `docker compose ps` shows every service healthy.
- [ ] The console opens at `http://localhost:3200` and the Agents page lists 38 roles.
- [ ] A dry-run production reaches screening.
- [ ] `pytest` passes and `make audit` reports 23/23.
- [ ] You have read [ARCHITECTURE.md](ARCHITECTURE.md) and [../AGENTS.md](../AGENTS.md).
