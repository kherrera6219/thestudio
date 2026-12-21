# Protocol Envelopes

Document number: TS-3.08
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Maintainers, AI coding agents, and anyone building a bus consumer

theStudio has **two envelope transports**, inherited from theFactory. They carry
different fields, use different priority vocabularies and correlate differently. Most of
the traffic they were built for (missions, pods, specialists) went away with the software
pipeline; this document says what still flows and what the contracts are.

## 1. The two transports at a glance

| | **Event envelope** | **Bus message envelope** |
|---|---|---|
| Schema | `schemas/event.envelope.schema.json` | `MessageEnvelope` in `services/protocol-bus-mcp/protocol_bus/mcp_server.py` |
| Written by | `heartbeat_service.py` (role heartbeats and state changes) | `POST /send` on protocol-bus-mcp, through `orchestrator/protocol_bus_producer.py` |
| Validated by | `shared_runtime.protocol.validate_envelope` and `EnvelopeValidator` (`orchestrator/protocol.py`) | Pydantic models, `extra="forbid"`, `strict=True` |
| Carries today | `agent.heartbeat` and `agent.state.changed` telemetry | Rho lane traffic-control messages |
| Transport | Redis stream `STATE_STREAM` (default name `missions.state`, left from theFactory) | Redis streams per protocol lane |
| Priority | `NORMAL` \| `HIGH`, plus the bus vocabulary accepted additively | `low` \| `normal` \| `high` \| `critical` |

Production status changes are **not** sent on either transport. They are rows in the
production events table, read by the gateway's SSE stream and the console.

---

## 2. Event envelope

Required fields, all of them (`additionalProperties: false`):

| Field | Notes |
|---|---|
| `event_id` | `evt-<uuid4>` |
| `topic` | Must be a member of `protocol/topics.yaml`. Enforced outside the schema |
| `timestamp` | RFC 3339, **timezone required** — enforced explicitly, not only by `format` |
| `producer` | `settings.producer_name` |
| `correlation_id` | The role id for heartbeat telemetry (see §4) |
| `payload_ref` | Must match `^registry://` |
| `schema` | `agents.telemetry.v1` for the only envelopes written today |
| `priority` | See §3 |

The envelope carries **no payload** — only a `payload_ref` pointing at where the
data lives. This is deliberate and should not be changed to inline payloads.

## 3. Priority — the reconciled vocabulary (UPG-22)

The two transports historically disagreed, and the event schema rejected the
bus's vocabulary outright. That was **a live failure mode, not a cosmetic
mismatch**: `DEFAULT_EVENT_PRIORITY` is operator-settable and was written through
unvalidated, so setting it to `normal` — the natural thing to type, since the bus
`/send` API uses lowercase — made **every state envelope fail
validation**.

The fix is additive in both directions:

- `schemas/event.envelope.schema.json` now accepts **all six** values, so no
  previously-valid envelope became invalid and no in-flight event is rejected.
- Writers normalise through `shared_runtime.protocol.to_event_priority`, so what
  is written stays in the canonical `NORMAL`/`HIGH` vocabulary.
- An unrecognised value raises `ProtocolValidationError` at the write site rather
  than silently downgrading priority.

### Mapping

| Bus value | Event value | | Event value | Bus value |
|---|---|---|---|---|
| `low` | `NORMAL` | | `NORMAL` | `normal` |
| `normal` | `NORMAL` | | `HIGH` | `high` |
| `high` | `HIGH` | | | |
| `critical` | `HIGH` | | | |

`low` and `critical` have **no event-envelope equivalent** and survive only on the
bus transport. Round-tripping `critical` through the event vocabulary yields
`high`, not `critical` — the mapping is lossy in that direction by design, because
the event transport has never distinguished more than two levels.

### Helpers

```python
from shared_runtime.protocol import (
    EVENT_PRIORITIES,      # ("NORMAL", "HIGH")
    BUS_PRIORITIES,        # ("low", "normal", "high", "critical")
    to_event_priority,     # any vocabulary -> NORMAL | HIGH
    to_bus_priority,       # any vocabulary -> low | normal | high | critical
)
```

Both are idempotent on already-canonical values, which is what keeps existing
configurations byte-identical.

**Nothing routes on priority today.** It is recorded, never dispatched on. Any
future change that makes priority load-bearing must first decide which vocabulary
is authoritative — this document reconciles representation, not semantics.

---

## 4. Correlation

| Transport | `correlation_id` |
|---|---|
| Event envelope (heartbeats) | The role id, e.g. `STUDIO-02-DIRECTOR` |
| Bus (any lane) | Whatever the producer passes, or `{protocol}-{uuid4}` when none is given |

On the bus, `correlation_id` is also the **replay-rejection key** and the
**deduplication key** (`mcp:dedup:{correlation_id}`). Two messages with the same value
inside the dedup window: the second gets **409** and is dropped. Any new producer must
make each emission's id distinct (for example `{lane}-{production_id}-{step}`), and a
consumer that wants a production's traffic must parse the id or carry the production id in
the payload, not match by equality.

## 5. Lanes in use

| Lane | Producer | Consumer | Effect |
|---|---|---|---|
| Rho (ρ) | `llm_delegation/providers.py` on an HTTP 429 from a text provider | Orchestrator's protocol bus consumer (`main.py`, `_handle_rho_traffic_control`) | `broker_throttle.py` lowers concurrency for a while |

The other lanes (alpha, beta, delta, sigma, omega) still exist on the bus and have
producer helpers in `protocol_bus_producer.py`, but nothing in theStudio sends on them.
The orchestrator subscribes as `AGENT-03-BROKER`, an identity left from theFactory's
roster. The operations summary (`/internal/operations/summary`, `lane_activity`) and the console's
protocol bus page show per-lane activity.

## 6. Invariants — do not weaken

- `additionalProperties: false` stays on the event envelope.
- Timestamps require a timezone; the explicit `parse_date_time` check stays,
  because `jsonschema`'s `date-time` format assertion only fully applies when the
  optional `rfc3339-validator` package is installed.
- `payload_ref` keeps its `^registry://` pattern. The envelope carries a
  reference, never inline payload data.
- Priority changes must remain additive. Narrowing the enum would reject in-flight
  events, since `additionalProperties: false` leaves no escape hatch.
- The bus's per-protocol payload models keep `extra="forbid"` and `strict=True`.

## 7. Related

- [runbooks/protocol_bus_incident_runbook.md](runbooks/protocol_bus_incident_runbook.md)
- [SCHEMA_REGISTRY_AND_VERSIONING.md](SCHEMA_REGISTRY_AND_VERSIONING.md)
- Contract tests: `tests/services/test_envelope_schema_contract.py`,
  `tests/services/test_envelope_priority_normalisation_unit.py`
- theFactory's version of this document, with the mission and pod lane map:
  [archive/factory-era/PROTOCOL_ENVELOPES_FACTORY_2026-12-18.md](archive/factory-era/PROTOCOL_ENVELOPES_FACTORY_2026-12-18.md)
