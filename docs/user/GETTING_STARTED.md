# Getting Started with the theStudio Console

Document number: TS-1.09
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Operators and new users

This guide takes you from a running stack to your first production in the console. For
installing the stack, see [`../setup/README.md`](../setup/README.md).

## Prerequisites

- Docker Desktop with Compose v2
- Python 3.14 or newer
- Node.js 24 or newer
- a populated `.env` file derived from [`.env.example`](../../.env.example)

## Start the stack

From the repository root:

```powershell
make up
# or, without make:
docker compose --env-file .env -f deploy/docker-compose.yaml up -d --build
```

| What | Where |
|---|---|
| Console (Docker stack) | `http://localhost:3200` |
| Console (`npm run dev` in `apps/mission-control`) | `http://localhost:3200` |
| API gateway | `http://localhost:8200` |
| Desktop app | Starts the stack itself; see [`../setup/06-windows-desktop-build-and-install.md`](../setup/06-windows-desktop-build-and-install.md) |

The local console starts unlocked. `/unlock` only redirects to **Settings**.

## First production

1. Open **Settings** and put your Gemini API key in a studio role slot, with **Apply this
   key to all 38 role slots** ticked. Add xAI and ElevenLabs keys if you have them, and
   click **Test** on each row.
2. Open **Productions**, enter a title and create the production.
3. In the **Producer** panel, describe the idea: what happens, the platform, the length,
   the style and the tone. Answer the Producer's questions until **Still missing from the
   brief** is gone.
4. Click **Run rights check**, set the cap, and click **Lock brief and cap**.
5. Click **Write script and storyboard**. Read the script and the shot board; use
   **Rewrite script** with notes if needed. If the shot-list estimate is over the cap,
   raise the cap and click **Approve estimate**.
6. Click **Make it**. The **Production run** panel and the **Cost** panel update as the
   studio works.
7. Open **Screening**, play each master and click **Approve** or **Send back with notes**.

The full walk-through, including a no-cost dry run and spend limits, is
[`../setup/05-first-production.md`](../setup/05-first-production.md).

## Main screens

| Group | Screen | What it shows |
|---|---|---|
| Studio | **Home** | Productions by stage (briefing, in production, to screen, delivered), monthly spend and system health |
| Studio | **Productions** | The production list; each production's Cost, Producer, Brief, Script and shot board, Production run and Asset library panels |
| Studio | **Screening** | The cut with its shot timeline, chapters, technical check, provenance and AI label, and the approve or send-back decision; act-by-act review for features |
| Observability | **Agents** | The 38 studio roles, their model tier, heartbeat and current work |
| Observability | **Protocol Bus** | Live protocol traffic |
| Observability | **Alerts** | Productions that need a person and system health alerts |
| Configuration | **Databases** | Data-plane health |
| Configuration | **Audit Log** | Activity log |
| Configuration | **Settings** | Runtime, API key vault slots, primary LLM provider, studio media providers, knowledge embeddings, version and maintenance |

Press **Ctrl+K** anywhere to search screens and productions.

## Troubleshooting

- Panels fail to load: check `http://localhost:8200/readyz`.
- Live updates stall: check the gateway stream at `http://localhost:8200/v1/stream/state`.
- A key test fails: the provider needs API billing turned on; chat subscriptions do not
  include API use.
- Vault keys disappear after a restart: `MISSION_CONTROL_ADMIN_KEY` must be exactly 64 hex
  characters.
- `HTTP 421` or `403` when opening the console by a hostname other than `localhost`: add
  the hostname to `MISSION_CONTROL_ALLOWED_HOSTS`.
- More symptoms and fixes: section 7 of
  [`../setup/05-first-production.md`](../setup/05-first-production.md) and
  [`../setup/07-verification-gates-and-troubleshooting.md`](../setup/07-verification-gates-and-troubleshooting.md).

## Next

- [Operator guide](OPERATOR_GUIDE.md)
- [Architecture](../ARCHITECTURE.md)
- [Operations runbook](../OPERATIONS_RUNBOOK.md)
