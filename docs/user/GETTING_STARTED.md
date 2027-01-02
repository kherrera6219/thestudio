# Getting Started with the theStudio Console

Document number: TS-1.09
Document version: 2.10
Last updated: 2027-01-01
Status: Canonical
Audience: Operators and new users

This guide takes you from a running stack to your first production in the console. For
installing the stack, see [`../setup/README.md`](../setup/README.md).

## Prerequisites

- Docker Desktop with Compose v2
- Python 3.15 or newer
- Node.js 24 or newer (26 recommended)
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

1. Open **Settings** and choose **Configure** beside any role's key, such as the
   **Producer key**, paste your Gemini API key and tick **Use this key for all 38 roles**. Add xAI, Seedance and ElevenLabs keys if you have them, and
   click **Test** on each row.
2. On **Home**, say what you want to make and click **Start with the Producer**.
3. Talk it through. The Producer asks about the choices that matter, with a suggestion for
   each; pick one, type your own or click **You decide the rest**. The brief beside the
   conversation fills in as you talk.
   Under **Look and cast** you can pick a look, add your own pictures, bring back a character of an
   earlier film or name a series. All of it is optional.
4. When the brief is complete, the Producer shows a button for each next step: **Next: check
   the brief**, then **Next: lock it**. The same steps are in the **Brief** panel, where you can
   also change the cap: **Run rights check** and **Lock brief and cap**.
5. Click **Write script and storyboard**. Read the script, then click **Draw the comic** in the
   **Storyboard** to see every scene panel by panel. **Edit panels and notes** changes the action, dialogue,
   voices, sound effects, music and background that the clip is filmed from. Use **Rewrite script** if needed. If the shot-list estimate is over the cap,
   raise the cap and click **Approve estimate**. A bar shows about
   how far it is and what is being done. You can close the page while it writes.
6. Click **Start filming**. The Producer's message, **Progress** and **Cost** update as the studio
   works. **Stop** ends the run and keeps what is finished; **Carry on** makes the rest. When clips
   were rejected, the page first shows which shots it would make again, why and for how much, and you
   can keep, change, film new or leave out each clip.
   **Watch the draft** plays what there is so far. **How the shots join** says what was trimmed or softened at a cut.
7. Open **Screening**, play each master, change the cut under **Edit the cut** if you like, and click
   **Approve** or **Send back with notes**.
8. Under **Titles and hashtags**, ask for what to publish the film with. Then upload it yourself.

The full walk-through, including a no-cost dry run and spend limits, is
[`../setup/05-first-production.md`](../setup/05-first-production.md).

## Main screens

| Group | Screen | What it shows |
|---|---|---|
| Studio | **Home** | The box to start a production, what waits for you, productions by stage and system health |
| Studio | **Productions** | The production list and monthly spend; each production's conversation with the Producer, brief, look and cast, storyboard, shot board, draft, progress, cost and everything made so far |
| Studio | **Screening** | The cut, to play, save or open in your own video app, with its shot timeline, chapters, technical check, provenance and AI label, the approve or send-back decision, titles and hashtags, the timeline editor and other languages; act-by-act review for features |
| Monitor | **Crew** | The 38 studio roles, their model tier, heartbeat and current work |
| Monitor | **Protocol bus** | Live protocol traffic |
| Monitor | **Health** | What is wrong and what to do, then every service, disk space, backups, stuck work, spending near a cap and recent errors |
| Monitor | **Alerts** | Productions that need a person and system health alerts |
| System | **Databases** | State of the database, live-update store and media store |
| System | **Activity log** | Every production change and alert |
| System | **Settings** | Light or dark mode, technical names for support, API keys, main language model, media providers, knowledge search, version and maintenance |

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
