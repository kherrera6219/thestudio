# Incident Runbook: Object Storage

Document number: TS-5.07
Document version: 2.3
Last updated: 2026-12-26
Status: Canonical
Audience: Operators, developers, maintainers, and auditors

Shots, takes, renders and masters are in the object store (SeaweedFS). While it is down,
filming, rendering and screening answer 503. Nothing already saved is lost.

| Alert | Condition |
|---|---|
| `ObjectStorageAdapterNotReady` | Switched on but not ready for 5 minutes |
| `ObjectStorageOperationErrorRateHigh` | More than 5% of calls fail for 10 minutes |
| `ObjectStorageOperationLatencyP95High` | The slowest 5% of calls take over 1.5 s for 10 minutes |

> The orchestrator's and the protocol bus's host ports are open after `make up`. In the installed
> app they are closed: add `-f deploy/docker-compose.ports.yaml` to the `up` command first.

## 1. Look

```bash
curl http://localhost:8201/health | jq '.object_storage_ready'
curl http://localhost:8201/metrics | grep orchestrator_optional_adapter_
docker compose -f deploy/docker-compose.yaml ps object-store
docker compose -f deploy/docker-compose.yaml logs object-store --tail 100
```

Usual causes:

- The container is stopped, or was stopped for lack of memory.
- The disk is full.
- `OBJECT_STORAGE_ENDPOINT` in `.env` is still `http://minio:9000`. It should be
  `http://object-store:9000`; see [OBJECT_STORE_MIGRATION.md](../OBJECT_STORE_MIGRATION.md).
- `OBJECT_STORAGE_ACCESS_KEY` or `OBJECT_STORAGE_SECRET_KEY` changed on one side only.

## 2. Fix

```bash
docker compose -f deploy/docker-compose.yaml restart object-store
```

The orchestrator checks again by itself; no restart is needed.

## 3. Check

```bash
curl http://localhost:8201/health | jq '.object_storage_ready'
LIVE_ENABLE_DISRUPTION_TESTS=true make test-live-extended
```

If it is not back in 30 minutes, check the PC's disk and memory and Docker's own log.

Alert rules: `deploy/monitoring/prometheus/rules/thestudio-alerts.yml`. Metrics:
[OBSERVABILITY_STACK.md](../OBSERVABILITY_STACK.md).
