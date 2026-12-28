# theStudio Docs

Document number: TS-0.04
Document version: 2.4
Last updated: 2026-12-28
Status: Canonical
Audience: Operators, developers, maintainers, and auditors

The documentation for theStudio, an AI movie studio. The full map is
[DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md). theFactory-era documents live in
`docs/archive/factory-era/`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)) and don't describe the current app.

| Need | Read |
|---|---|
| What it is | [00_PRODUCT_OVERVIEW.md](00_PRODUCT_OVERVIEW.md) |
| Install and set up | [setup/README.md](setup/README.md) |
| Make a video | [user/GETTING_STARTED.md](user/GETTING_STARTED.md), [user/OPERATOR_GUIDE.md](user/OPERATOR_GUIDE.md), [setup/05-first-production.md](setup/05-first-production.md) |
| Where things stand | [HANDOFF_CURRENT.md](HANDOFF_CURRENT.md), [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md), [CURRENT_TODO.md](CURRENT_TODO.md) |
| How it is built | [ARCHITECTURE.md](ARCHITECTURE.md), [ARCHITECTURE_DATA_FLOWS.md](ARCHITECTURE_DATA_FLOWS.md), [ARCHITECTURE_DIAGRAMS.md](ARCHITECTURE_DIAGRAMS.md) |
| API | [API_INTEGRATION_GUIDE.md](API_INTEGRATION_GUIDE.md), [ROUTES_REFERENCE.md](ROUTES_REFERENCE.md), [api/README.md](api/README.md) |
| Run it | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md), [DEPLOYMENT_DR_PLAYBOOK.md](DEPLOYMENT_DR_PLAYBOOK.md), [OBSERVABILITY_STACK.md](OBSERVABILITY_STACK.md) |
| Develop it | [DEVELOPER_ONBOARDING_GUIDE.md](DEVELOPER_ONBOARDING_GUIDE.md), [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md), [TESTING_QUALITY_GATES.md](TESTING_QUALITY_GATES.md) |

## Snapshot (2026-12-28)

- All 13 build-out PRs and the work after them are merged. The studio runs end to end with free
  stand-ins (`dry-run`, `sample`). A first real film has clips from paid models; none is finished yet.
- Services: console (Next.js, also a Windows desktop app), api-gateway, orchestrator,
  render-worker (FFmpeg on an isolated network), protocol-bus-mcp, PostgreSQL
  through PgBouncer, Redis, SeaweedFS; optional: Jaeger, a status page.
- 38 AI roles: Producer, Director, four departments and a support ring; text models tiered flagship, advanced and economy.
- Media: Gemini (Omni, Nano Banana, TTS, Lyria), xAI Grok Imagine, BytePlus Seedance, ElevenLabs sound.
- CI runs the production audit (21 checks) and the documentation validator on every PR.

## Writing docs

Follow [DOCUMENTATION_STANDARDS.md](DOCUMENTATION_STANDARDS.md). Each doc starts with a
title and the `Document version`, `Last updated`, `Status` and `Audience` lines;
`python scripts/validate_documentation.py` checks them, the links and the diagrams.
