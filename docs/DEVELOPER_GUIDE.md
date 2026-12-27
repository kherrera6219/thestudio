# Developer Guide

Document number: TS-6.03
Document version: 2.1
Last updated: 2026-12-26
Status: Canonical
Audience: Engineers and maintainers

Day-to-day engineering in the theStudio repository. First-day setup is in
[DEVELOPER_ONBOARDING_GUIDE.md](DEVELOPER_ONBOARDING_GUIDE.md); rules for AI coding agents
are in [../AGENTS.md](../AGENTS.md).

## Read first

1. [../README.md](../README.md)
2. [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
3. [ARCHITECTURE.md](ARCHITECTURE.md) and [ARCHITECTURE_DATA_FLOWS.md](ARCHITECTURE_DATA_FLOWS.md)
4. [TESTING_QUALITY_GATES.md](TESTING_QUALITY_GATES.md)
5. [DOCUMENTATION_STANDARDS.md](DOCUMENTATION_STANDARDS.md)

## Workflow

1. Run the stack: `make up` (see [setup/04-launch-and-verify-stack.md](setup/04-launch-and-verify-stack.md)).
   Keep `STUDIO_MEDIA_PROVIDER=dry-run` while developing so nothing is billed, or
   `sample` (with `RENDER_SAMPLE_CLIPS=1`) for a finished film of test patterns.
2. Change code with its tests. Studio logic goes in the pure `studio/` package; I/O goes
   in the `studio_*` service modules and `storage_*` modules.
3. Validate:

   ```bash
   make validate      # ruff, docs, OpenAPI drift
   make test          # pytest with coverage floors
   make test-ui       # console lint and unit tests
   make audit         # production audit
   ```

4. If you changed gateway routes, run `python scripts/export_openapi.py`, then
   `npm run gen:api` in `apps/mission-control` (after `npm ci`), and commit both results.
5. If you added or moved files, regenerate the build map with
   `python scripts/generate_build_map.py` and delete the old `REPOSITORY_BUILD_MAP_*.md`.
6. Update the docs in the same change: [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
   for shipped behaviour, [SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md) for new settings,
   [ROUTES_REFERENCE.md](ROUTES_REFERENCE.md) for routes, and the [CHANGELOG](../CHANGELOG.md).

## Where things are

| Path | What |
|---|---|
| `apps/mission-control/` | The console (Next.js 16) and the Electron desktop app |
| `services/api-gateway/` | Public API, auth, rate limits, SSE |
| `services/orchestrator/orchestrator/studio/` | Pure studio domain: brief, roster, script, shots, cost, rights, QC, episodes, features, providers |
| `services/orchestrator/orchestrator/studio_*.py` | Studio passes that call models, storage and the render worker |
| `services/orchestrator/orchestrator/storage_*.py`, `migrations/` | PostgreSQL access and SQL migrations |
| `services/render-worker/` | FFmpeg assembly, masters, C2PA signing |
| `services/protocol-bus-mcp/`, `services/dashboard/` | Protocol bus and status dashboard |
| `shared_runtime/` | Code shared by the Python services |
| `deploy/` | Compose files, monitoring, Postgres and Redis config, C2PA signer |
| `schemas/`, `protocol/` | JSON schemas and the bus topic list |
| `scripts/` | Operational, audit and generator scripts |
| `tests/` | Python tests (`services`, `scripts`, `eval`, `security`, `shared_runtime`) |

The full tree is in the generated `docs/REPOSITORY_BUILD_MAP_<date>.md`.

## Changes that need extra care

These need docs, tests and a clear PR description before merge:

- Anything that spends money: spend reservations, caps, cost estimates, provider calls.
- Rights checks, Creative QC and their fail-closed behaviour.
- Provenance, AI labels and C2PA signing.
- Auth, keys, the vault and secret handling.
- Migrations (never edit an applied `V0NN_*.sql`; add a new one).
- Backup, restore and DR procedures.
- Anything that changes theStudio's isolation from theFactory (ports, Compose project and
  network names, app id, image names).

## Related

- [TESTING_QUALITY_GATES.md](TESTING_QUALITY_GATES.md)
- [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md)
- [RELEASE_TRUST_PROMOTION_GATE.md](RELEASE_TRUST_PROMOTION_GATE.md)
- [DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md)
