# Migration Guide

Document number: TS-0.11
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Operators, integrators, developers, and maintainers

This guide tracks breaking or externally visible changes that require an operator,
integrator, or downstream automation update. Internal implementation-only changes
remain in `CHANGELOG.md` unless they alter commands, routes, environment variables,
storage contracts, deployment topology, or public API behavior.

## Current migration coverage

| Change | External action required | Status |
|---|---:|---|
| `minio` to `object-store` (SeaweedFS S3) migration | Yes (local `.env` / volumes) | Documented in [`docs/OBJECT_STORE_MIGRATION.md`](docs/OBJECT_STORE_MIGRATION.md) and below |
| `semantic-bus` to `protocol-bus` rename | Yes | Documented below |
| theFactory to theStudio (software pipeline removed, studio API, own ports) | Yes | Documented below |

## Validation

Before completing documentation-drift work, run:

```powershell
python scripts/validate_documentation.py
python scripts/export_openapi.py --check
```

`scripts/validate_documentation.py` verifies this migration guide has the current
metadata and still documents the active breaking-change set.

## theFactory → theStudio (2026-12-20)

theStudio began as a copy of theFactory v2.3.0 and was rebuilt as an AI movie studio in
build-out PRs 56 to 103. It is a separate project; nothing syncs back to theFactory.

| Area | theFactory | theStudio |
|---|---|---|
| Purpose | Software-engineering missions | Productions: brief → script → shots → render → screening |
| API | `/v1/missions`, `/v1/pm/*`, builder, repo import | `/v1/productions` and its steps, `/v1/studio/*` (see [docs/API_INTEGRATION_GUIDE.md](docs/API_INTEGRATION_GUIDE.md)) |
| Agents | 41 factory agents (`AGENT-NN-*`) | 38 studio roles (`STUDIO-NN-*`), all in the orchestrator |
| Vault slots | `AGENT-NN-*-API-KEY` | `STUDIO-NN-*-API-KEY`, `XAI-API-KEY`, `ELEVENLABS-API-KEY` (old `AGENT-*` slots are still read) |
| Services | pod-worker, audit-worker, agent-runtime, sandbox, LangGraph, Milvus | render-worker (FFmpeg, C2PA); those services are gone |
| Host ports | console 3100, gateway 8100, orchestrator 8101, MCP 8102 | +100: console 3200, gateway 8200, orchestrator 8201, MCP 8202, dashboard 8280, data services +100 |
| Compose project / desktop app id | theFactory's | `thestudio` (desktop `thestudio-app`) / `com.thestudio.console` |
| Removed settings | `STUDIO_MODE`, mission-flow and sandbox variables | Studio variables `STUDIO_*` (see [docs/SETTINGS_REFERENCE.md](docs/SETTINGS_REFERENCE.md)) |

### Action required

- Point clients at `/v1/productions`; mission routes return `404`.
- Use the new host ports and re-enter provider keys in the theStudio console vault.
- Mission tables stay in the database, unused; no data migration is needed for a fresh
  install. Some names keep the old wording (`factory_*` metrics, the
  `mission-audit-artifacts` bucket, the `missions.state` stream); they are listed for
  renaming in [docs/CURRENT_TODO.md](docs/CURRENT_TODO.md).

---

## `semantic-bus` → `protocol-bus` rename (#190)

The communications bus service was renamed from **semantic-bus** to **protocol-bus**
to match its actual behavior. Message routing is performed by lexical channel-string
concatenation (`protocol:{proto}:{recipient|broadcast}`), not semantic/embedding-based
matching. The old name implied a capability the service does not have.

> Note: this rename targets the *communications bus* only. Components that perform
> genuine semantic work (LogicNode extraction, Refined-IR, the pod-worker extraction
> engine) are unaffected and keep their "semantic" terminology.

### What changed

| Area | Before | After |
|---|---|---|
| Service directory | `services/semantic-bus-mcp/` | `services/protocol-bus-mcp/` |
| Python package | `semantic_bus` | `protocol_bus` |
| Docker Compose service | `semantic-bus-mcp` | `protocol-bus-mcp` |
| Docker network host | `semantic-bus-mcp:8090` | `protocol-bus-mcp:8090` |
| Prometheus job / target | `semantic-bus-mcp` | `protocol-bus-mcp` |
| Prometheus metric prefix | `semantic_bus_mcp_*` | `protocol_bus_mcp_*` |
| Alert rule | `SemanticBusMcpDown` | `ProtocolBusMcpDown` |
| Console UI route | `/semantic-bus` | `/protocol-bus` |
| Schema title | `SemanticBusEventEnvelope` | `ProtocolBusEventEnvelope` |
| Runbook | `docs/runbooks/semantic_bus_incident_runbook.md` | `docs/runbooks/protocol_bus_incident_runbook.md` |

The HTTP API surface (`/send`, `/dlq`, `/health`, `/readyz`, `/metrics`), ports (`8090`
internal, `8202` host), environment variables (`MCP_*`), and the six-protocol channel
naming (`protocol:{proto}:{recipient}`) are **unchanged**.

### Action required for external integrators

- Update any container/network references from `semantic-bus-mcp` to `protocol-bus-mcp`.
- Update Prometheus/Grafana queries that reference `semantic_bus_mcp_*` metric names or
  the `job="semantic-bus-mcp"` label to their `protocol_bus_mcp_*` / `protocol-bus-mcp`
  equivalents.
- Update bookmarks/links pointing at the console `/semantic-bus` page.

No payload, schema-field, or wire-protocol changes are required.

### Reserved schema field

`SigmaPayload.embedding_ref` remains in the schema but is **reserved for future semantic
routing**. It is not computed, stored, or matched anywhere today. Do not rely on it.

---

## `minio` → `object-store` (SeaweedFS S3) migration (2026-09-27)

Upstream archived `github.com/minio/minio` on 2026-02-13 and withdrew its Docker Hub images. The S3-compatible object store in `deploy/docker-compose.yaml` is now **`object-store`** (SeaweedFS, pinned by digest) serving the S3 API on internal port `9000` (theStudio host port `9100`). This change happened in theFactory before the fork.

### Action required for operators upgrading an existing `.env`

- Update `OBJECT_STORAGE_ENDPOINT` in `.env` from `http://minio:9000` to `http://object-store:9000`.
- Remove any stale `minio` container (`docker rm -f deploy-minio-1` or `thefactory-minio-1`).
- See [`docs/OBJECT_STORE_MIGRATION.md`](docs/OBJECT_STORE_MIGRATION.md) for the step-by-step migration and backup instructions.

