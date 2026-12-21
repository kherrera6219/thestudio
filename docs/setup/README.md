# theStudio Setup Guide

Document number: TS-1.01
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Operators, developers, and anyone installing theStudio

This folder takes you from a fresh clone of `kherrera6219/thestudio` to a finished first
video. Every command here comes from the checked-in configuration (`.env.example`,
`deploy/docker-compose.yaml`, `Makefile`, `scripts/` and `apps/mission-control/`).

---

## Choose how to run it

| Track | What runs | Use it for | Minimum machine |
|---|---|---|---|
| **A: Docker stack** (default) | `deploy/docker-compose.yaml`, Compose project `thestudio` | Development, evaluation and everyday use | 16 GB RAM, 4 cores, 30 GB free disk |
| **B: Windows desktop app** | `theStudio Console` (Electron) starts the same services under the Compose project `thestudio-app` | A workstation that should start the studio from the Start menu or tray | Windows 10/11 x64, 16 GB RAM, Docker Desktop on WSL 2 |

Both tracks need cloud API keys for generation. Writing and review can also run on a local
model (Ollama or vLLM), but video, images, voice and music need a cloud provider.

## Steps

| Step | Guide | What you do | Time |
|---|---|---|---|
| **01** | [Prerequisites and clone](01-prerequisites-and-clone.md) | Check Docker, Python 3.14 and Node 24, clone, set up `.venv` and the console's packages | 10 min |
| **02** | [Environment and secrets](02-environment-and-secrets.md) | Create `.env`, generate secrets, choose the text model provider, pass `check_env.py` | 5 min |
| **03** | [TLS certificates](03-tls-certificates.md) | Make the local PostgreSQL and Redis certificates | 2 min |
| **04** | [Launch and verify](04-launch-and-verify-stack.md) | Start the stack, check health and the roster, stop without losing data | 5 to 10 min |
| **05** | [First production](05-first-production.md) | Put provider keys in the vault, dry run at no cost, then a real video under a cap | 20 to 40 min |
| **06** | [Windows desktop app](06-windows-desktop-build-and-install.md) | Build and install `theStudio Console` | 10 min |
| **07** | [Checks and troubleshooting](07-verification-gates-and-troubleshooting.md) | Run the repository checks and fix common problems | Reference |

---

## Running next to theFactory

theStudio is set up to run on the same machine as theFactory without touching it: its own
Compose projects (`thestudio`, `thestudio-app`), its own desktop app id
(`com.thestudio.console`), its own images (`thestudio-*`) and host ports shifted by 100
(console 3200, gateway 8200, orchestrator 8201, protocol bus 8202, dashboard 8280,
PostgreSQL 5533, Redis 6480, Qdrant 6434, Neo4j 7574 and 7787, object store 9100,
Jaeger 16786).

## Related documents

- [Architecture](../ARCHITECTURE.md)
- [Developer onboarding](../DEVELOPER_ONBOARDING_GUIDE.md) and [contributing](../../CONTRIBUTING.md)
- [Settings reference](../SETTINGS_REFERENCE.md)
- [Operations runbook](../OPERATIONS_RUNBOOK.md) and [DR playbook](../DEPLOYMENT_DR_PLAYBOOK.md)
