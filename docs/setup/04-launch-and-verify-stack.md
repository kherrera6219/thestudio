# Step 04 — Launch and Verify the Stack

Document number: TS-1.05
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Operators and developers

This step builds and starts theStudio, checks that every service is healthy and that the 38
studio roles are routed to models, and shows how to stop it without losing data.

---

## 1. Start

```powershell
docker compose --env-file .env -f deploy/docker-compose.yaml up -d --build --wait
```

or `make up` (runs `check_env.py` and `make tls-certs` first). The Compose project is named
`thestudio`, so containers are called `thestudio-<service>-1`.

## 2. What runs and where

Every host port binds to `127.0.0.1` by default.

| Service | Host address | Purpose | Health |
|---|---|---|---|
| Console (`mission-control`) | `http://localhost:3200` | The studio console | container health check (loads the home page) |
| API gateway | `http://127.0.0.1:8200` | Public API, auth, rate limits, live stream | `GET /readyz` |
| Orchestrator | `http://127.0.0.1:8201` | Productions, studio roles, spend, operations | `GET /livez`, `GET /readyz` |
| Protocol bus | `http://127.0.0.1:8202` | Typed Redis protocol lanes | `GET /health` |
| Dashboard | `http://127.0.0.1:8280` | Small status page | container health check |
| Render worker | none (internal `render-net` only) | FFmpeg masters | container health check |
| PostgreSQL | `127.0.0.1:5533` | System of record (database `ulr`) | container health check |
| PgBouncer | `127.0.0.1:${PGBOUNCER_HOST_PORT}` | Connection pool in front of PostgreSQL | container health check |
| Redis | `127.0.0.1:6480` | Protocol streams, locks, live events | container health check |
| Qdrant | `127.0.0.1:6434` | Vector store (health-checked; not used by studio code yet) | container health check |
| Neo4j | `127.0.0.1:7574` (HTTP), `7787` (Bolt) | Graph store (health-checked; not used by studio code yet) | container health check |
| Object store (SeaweedFS) | `127.0.0.1:9100` | S3-compatible media and evidence store | container health check |
| Jaeger | `http://127.0.0.1:16786` | Traces | UI |

## 3. Check health

**Windows (PowerShell):**

```powershell
Invoke-RestMethod http://127.0.0.1:8200/readyz | ConvertTo-Json -Compress
$key = ((Get-Content .env | Where-Object { $_ -match '^INTERNAL_SERVICE_API_KEY=' }) -replace '^INTERNAL_SERVICE_API_KEY=', '').Trim()
$a = Invoke-RestMethod http://127.0.0.1:8201/internal/operations/agent-integrations -Headers @{ "x-api-key" = $key }
$a | Select-Object llm_strategy_version, llm_provider_counts, llm_model_counts | ConvertTo-Json -Depth 4
```

**macOS / Linux:**

```bash
curl -fsS http://127.0.0.1:8200/readyz; echo
KEY="$(grep -E '^INTERNAL_SERVICE_API_KEY=' .env | cut -d= -f2-)"
curl -fsS -H "x-api-key: $KEY" http://127.0.0.1:8201/internal/operations/agent-integrations \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print(json.dumps({k: d.get(k) for k in ('llm_strategy_version','llm_provider_counts','llm_model_counts')}, indent=2))"
```

With the default `GEMINI_MODEL=gemini-4-tiered`, the 38 roles split by tier:

```json
{
  "llm_provider_counts": { "gemini": 38 },
  "llm_model_counts": {
    "gemini-4-carbon": 8,
    "gemini-4-hydrogen": 13,
    "gemini-4-neon": 17
  }
}
```

The orchestrator's own health report shows each data store and the heartbeats:

```powershell
docker exec thestudio-orchestrator-1 python -c "import urllib.request, json; d=json.loads(urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=10).read()); print({k: d.get(k) for k in ('ok','db_ready','redis_healthy','qdrant_ready','neo4j_ready','object_storage_ready','protocol_ready','agents_total','agents_with_heartbeat')})"
```

`agents_total` is 38. `make topology` prints the running Compose topology and the matching
stop commands.

## 4. Optional: monitoring

```powershell
docker compose -f deploy/docker-compose.monitoring.yaml up -d    # or: make monitor-up
```

Prometheus (`127.0.0.1:9090`), Alertmanager (`127.0.0.1:9093`) and Grafana
(`127.0.0.1:3001`) start with the provisioned dashboards and the `studio_production_*`
alert rules. See [`../OBSERVABILITY_STACK.md`](../OBSERVABILITY_STACK.md).

## 5. Stop without losing data

```powershell
docker compose --env-file .env -f deploy/docker-compose.yaml down    # or: make down
```

`down` keeps every named volume: `postgres-data`, `redis-data`, `qdrant-data`, `neo4j-data`,
`object-store-data`, `render-jobs` and `mission-control-vault` (the console vault with your
keys). Only `make down-wipe` (`down -v`) deletes them, and that cannot be undone.

**Next step:** [Step 05 — First production](05-first-production.md)
