# Incident Runbook — Protocol Bus

Document number: TS-5.08
Document version: 2.1
Last updated: 2026-12-26
Status: Canonical  
Audience: Operators, developers, maintainers, and auditors

**Applies to:** Protocol Bus MCP service (`:8202`), Redis Streams-based event routing, protocol message failures
**Impact:** Low for theStudio. Productions do not depend on the bus: the only live traffic
is Rho lane throttle messages sent when a text provider returns 429 (see
[../PROTOCOL_ENVELOPES.md](../PROTOCOL_ENVELOPES.md)). With the bus down, those throttle
hints are lost and the console's protocol bus page shows errors; productions keep running.

Note: the bus only accepts sender and recipient ids shaped like `AGENT-NN-NAME`
(`AGENT_ID_PATTERN` in `mcp_server.py`). Studio role ids (`STUDIO-NN-NAME`) would be
rejected, which is why the orchestrator still subscribes as `AGENT-03-BROKER`.

---

> The orchestrator's and the protocol bus's host ports are open after `make up`. In the installed
> app they are closed: add `-f deploy/docker-compose.ports.yaml` to the `up` command first.

## Alert Summary

| Symptom | Severity | Signs |
|---------|----------|-------|
| Protocol Bus MCP down | HIGH | `http://localhost:8202/health` returns non-200 or no response |
| Protocol validation failures | MEDIUM | Messages appear in DLQ (`GET /dlq?protocol=<name>`) |
| Redis stream stall | HIGH | Consumer group lag growing; agents not receiving messages |
| DLQ growing | MEDIUM | `/dlq` returns increasing message count across protocols |
| Replay rejection (409) | LOW | `POST /send` returns 409 — duplicate correlation-id within TTL window. Expected behavior, not an incident unless the rate is high. |
| Redis unavailability causing 503 | HIGH | `POST /send` returns 503 with "Dedup service unavailable" or "Backpressure service unavailable" — Redis is unreachable. Treat as a Redis incident. |

---

## Step 0 — New Behavior Reference

As of PR #188, the protocol bus now:
- Returns HTTP 409 when a duplicate correlation-id is detected within the replay TTL window
- Returns HTTP 503 (not silently pass) when Redis is unreachable for dedup or backpressure checks
- Checks backpressure depth on ALL resolved channels, not just the first

These are improvements. A 503 means Redis is down; a 409 means a legitimate replay rejection.

---

## Step 1 — Confirm Status

```bash
# Check service health
curl http://localhost:8202/health

# Check container status
docker compose -f deploy/docker-compose.yaml ps protocol-bus-mcp

# Check recent logs
docker compose -f deploy/docker-compose.yaml logs protocol-bus-mcp --tail 100
```

---

## Step 2 — Check Redis Streams

```bash
# Messages are published to streams named protocol:<lane>:<recipient> or protocol:<lane>:broadcast
docker compose -f deploy/docker-compose.yaml exec redis \
  redis-cli --tls --cacert /usr/local/etc/redis/certs/ca.crt -p 6380 -a "$REDIS_PASSWORD" --scan --pattern 'protocol:*'

# Length of the Rho stream the orchestrator reads
docker compose -f deploy/docker-compose.yaml exec redis \
  redis-cli --tls --cacert /usr/local/etc/redis/certs/ca.crt -p 6380 -a "$REDIS_PASSWORD" XLEN protocol:rho:AGENT-03-BROKER
```

Zero-length streams after a Redis restart are expected; the orchestrator's consumer
reconnects on its own within a few seconds.

---

## Step 3 — Check DLQ

```bash
# Check DLQ for each protocol
for proto in alpha beta delta sigma omega rho; do
  echo "=== $proto ==="
  curl -s "http://localhost:8202/dlq?protocol=$proto" | jq 'length'
done
```

### Interpret DLQ Results

| DLQ Count | Likely Cause |
|-----------|-------------|
| 0 | No failures — MCP is routing successfully |
| 1-5 | Isolated message format errors — check sender logic |
| > 10 | Systematic validation failure — schema or sender mismatch |
| Growing | MCP consuming but failing — investigate validation errors |

---

## Step 4 — Diagnose Protocol Failures

```bash
# Inspect DLQ messages for specific protocol
curl http://localhost:8202/dlq?protocol=alpha | jq '.[0]'
```

Check for:
- Missing required fields (`schema_version`, `protocol`, `sender`, `recipient`, `priority`, `payload`)
- `x-agent-id` header mismatch with message `sender` field
- Invalid protocol value (must be `alpha|beta|delta|sigma|omega|rho`)
- Payload not matching protocol schema

Reference: `schemas/event.envelope.schema.json`

---

## Step 5 — Remediate

### Restart Protocol Bus MCP

```bash
docker compose -f deploy/docker-compose.yaml restart protocol-bus-mcp
```

After restart:
```bash
curl http://localhost:8202/health
curl http://localhost:8202/readyz
```

### Drain and Replay DLQ (if messages are valid but routing failed)

```bash
# Get DLQ messages
curl http://localhost:8202/dlq?protocol=alpha > /tmp/dlq-alpha.json

# Replay each message
# Note: Manual replay is a POST to /send with the same payload and correct headers
```

### Consumer Recovery

The orchestrator reads the bus with plain `XREAD` (no consumer group) and restarts its
consumer loop on its own. If lane activity stays empty after Redis is back:

```bash
docker compose -f deploy/docker-compose.yaml restart protocol-bus-mcp orchestrator
```

---

## Step 6 — Verify Recovery

```bash
# Health and readiness
curl http://localhost:8202/health
curl http://localhost:8202/readyz

# Send a test message
curl -X POST http://localhost:8202/send \
  -H "x-api-key: mcp-local-key" \
  -H "x-agent-id: AGENT-02-CEO" \
  -H "Content-Type: application/json" \
  -d '{
    "schema_version": "v1",
    "protocol": "sigma",
    "sender": "AGENT-02-CEO",
    "recipient": "AGENT-01-PM",
    "priority": "low",
    "payload": {"schema_version": "v1", "priority": "low", "status": "runbook-test"}
  }'

# Confirm DLQ is clear
curl http://localhost:8202/dlq?protocol=sigma | jq 'length'
```

---

## Escalation

If protocol bus does not recover within 15 minutes:
1. Check Redis cluster health: `docker compose logs redis --tail 200`
2. Check for memory pressure: `docker stats`
3. Productions do not need the bus; it is safe to leave it down while Redis is fixed
4. Document the incident and DLQ payload samples for postmortem

---

## Related

- Protocol schemas: `schemas/event.envelope.schema.json`
- Topic catalog: `protocol/topics.yaml`
- MCP API docs: `docs/API_INTEGRATION_GUIDE.md#protocol-bus-mcp`
- Observability: `docs/OBSERVABILITY_STACK.md`
