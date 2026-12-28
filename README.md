<!--
Document number: TS-0.01
Document version: 3.4
Last updated: 2026-12-26
Status: Canonical
Audience: Everyone
-->
<div align="center">

# theStudio

**Tell it your idea. Approve the plan and the price. Get a finished video.**

[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.14%2B-blue)](pyproject.toml)
[![Node](https://img.shields.io/badge/node-26%2B-blue)](apps/mission-control/package.json)

[What you can make](#what-you-can-make) · [How it works](#how-it-works) · [Cost](#what-it-costs) · [Quick start](#quick-start) · [Documentation](#documentation)

</div>

theStudio is an AI movie studio that runs on your own computer. You describe a video in plain
words to an AI Producer. Together you settle the brief and a spending cap, and then a crew of
38 studio roles writes, films, checks, scores and edits it. You watch the result and either
approve it or send it back with notes.

Everything on screen and on the soundtrack is generated: no camera, no actors, no stock footage.

![The Producer asks what the video should look like and who it is for, beside a brief that fills in as you talk and an estimated price](docs/images/producer.png)

<sub>The screenshots on this page show the real console with sample data.</sub>

> [!IMPORTANT]
> **Status: built, but not yet proven on a real video.** The whole pipeline is in the code and
> can be tried with placeholder media. No production has run on live AI models yet, so picture
> quality and true cost are still unknown. The next step is
> [the first paid production](docs/setup/05-first-production.md).

## Why not just use a video generator?

A video model gives you one clip of a few seconds from one prompt. A finished video needs a
script, characters who look the same in every shot, sound, captions and an edit. theStudio does
that work around the models:

- **It plans before it films.** You see the creative plan, the script and a storyboard frame for
  every shot before any video is generated.
- **It keeps things consistent.** Reference images of characters and places go with the shots that
  need them.
- **It checks its own work.** Creative QC scores every shot against the brief, and a shot that
  fails is filmed again on its own.
- **It stays within your budget.** You set a cap for each production, and the studio stops and
  asks before going over it.
- **It changes only what you ask for.** Notes on a cut become a priced list of changes. Shots that
  aren't on the list stay as they are.

## What you can make

Stories, explainers, faceless channel videos, ads and music videos, in a lifelike, stylized or
animated look.

| Size | Length | What you get |
|---|---|---|
| **Short** | 15 seconds to 3 minutes | Vertical video for TikTok, YouTube Shorts, and Instagram and Facebook Reels, and a widescreen version if you also pick YouTube or Facebook |
| **Episode** | 3 to 30 minutes | Widescreen video for YouTube or Facebook with chapters, a thumbnail and two vertical cutdowns. Episodes of a series can share characters and places (set through the API for now) |
| **Feature** | 30 minutes and up | A film in acts, with a master for each act, a trailer and a 3840×2160 film master |

Videos of 65 seconds to 2 minutes are the first target. Music videos get an instrumental score;
the studio doesn't write or sing lyrics yet.

## How it works

```mermaid
flowchart LR
    A([Your idea]) --> B[Brief and cap]
    B --> C[Script and storyboard]
    C --> D[Film the shots]
    D --> E[Quality check]
    E -->|failed shots| D
    E --> F[Sound and edit]
    F --> G[Screening]
    G -->|your notes| D
    G --> H([Finished videos])
```

You decide at three points: the brief, the script and the finished cut. In between, the studio
works on its own and stops only when it needs an answer.

1. **Brief.** Say what you want to make. The Producer asks about the choices that matter and
   suggests an answer to each; "You decide the rest" is an answer too. After a rights check, you
   lock the brief together with its estimate and your spending cap.
2. **Script and storyboard.** The Director sets the vision, the Head Writer writes the script and
   the shot list, and the Storyboard Artist draws a frame for each shot. Ask for a rewrite, or
   press **Make it**.
3. **Filming.** Each shot is generated separately by the video model that suits its look. You can
   watch each one as soon as it is ready.
4. **Quality check.** Failed shots are filmed again within a set limit. If one still doesn't pass,
   the studio asks you.
5. **Sound and edit.** Narration, sound effects and an original score are added, then the cut is
   rendered in the shape each platform needs, with captions.
6. **Screening.** Watch the cut. Approve it, or write notes and choose which of the resulting
   changes to pay for.
7. **Delivery.** Save the finished videos and upload them yourself. Each one is marked as
   AI-generated, and the console shows which AI label to set on each platform.

**While it films,** the production page shows every shot, the spend and what comes next:

![A production being filmed: four shots are ready to watch, one is being generated, and $7.90 of a $26.00 cap is spent](docs/images/shoot.png)

**After you send a cut back,** your notes become changes with a price, and nothing is filmed until
you agree:

![Two changes made from notes: film shot 2 again for about $1.44, and leave out shot 12 at no cost. A request for a real orchestra is listed as not possible](docs/images/changes.png)

## What it costs

theStudio is free. You pay the AI providers directly, through your own API keys. Chat
subscriptions such as Gemini Ultra or ChatGPT Pro don't include API use.

- **An estimate comes first.** With the default planning rates, a 75-second video with one
  character and one location is estimated at about $19, most of it for video. No paid run has
  tested that figure yet.
- **Two caps limit spending.** One is for each production, and an optional one covers all
  productions in a calendar month. Each job reserves its cost against both before it starts.
- **Practice is nearly free.** A dry run goes through every step with placeholder pictures and
  sound. Only the writing uses a paid model, for a few cents.

## Quick start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/), Python 3.14, Node 26
(24 also works), 16 GB of memory and a Google Gemini API key with billing turned on.

```bash
git clone https://github.com/kherrera6219/thestudio.git
cd thestudio
cp .env.example .env
# Replace all CHANGE_ME_* values (see docs/setup/02-environment-and-secrets.md)
python scripts/check_env.py
make tls-certs
make up
```

Then:

1. Open the console at [http://localhost:3200](http://localhost:3200).
2. Put your Gemini key in **Settings**. Keys for xAI (a second video model) and ElevenLabs (sound
   effects) are optional.
3. Follow [the first-production guide](docs/setup/05-first-production.md). It starts with a dry
   run.

No `make` on your machine, or something not working? The [setup guide](docs/setup/README.md) goes
step by step.

**Windows app.** The console can also run as a desktop app that starts the studio for you. There
is no ready-made download yet; you can
[build the installer yourself](docs/setup/06-windows-desktop-build-and-install.md). It isn't
code-signed, so Windows warns you when you open it.

## Content rules

Every production follows three rules:

- Everything is generated. No real footage.
- No identifiable real people.
- No copyrighted characters, music, logos or other protected material.

Legal and Clearances, one of the AI roles, checks the brief, the script and every generation
prompt. It is a safeguard, not legal advice.

## The crew

The 38 roles are organized the way a studio is. The main creative and review roles are AI agents
with their own instructions. Others, such as the Render Wrangler, are fixed steps in the code. The
**Crew** page shows what each one is doing.

<details>
<summary>See all 38 roles</summary>

| Group | Roles |
|---|---|
| Executive and interface | Producer, Director |
| Story | Head Writer, Script Editor, Screenwriter, Dialogue Writer, Hook Writer, Researcher |
| Art and Look | Production Designer, Art Reviewer, Character Designer, Environment Designer, Storyboard Artist |
| Camera and Shots | Director of Photography, Continuity Reviewer, Shot Specialists (photoreal, stylized, animation), Performance and Lip Sync, VFX |
| Sound and Post | Post Supervisor, Mix Reviewer, Voice Casting, Composer, Sound Effects, Editor, Colorist, Titles and Captions |
| Support ring | Line Producer, Legal and Clearances, Safety, Archivist, Version Keeper, Render Wrangler, Technical QC, Creative QC, Platform Packager, Audience Analyst |

The roster is defined in [`studio/roster.py`](services/orchestrator/orchestrator/studio/roster.py).

</details>

The agents work from film playbooks and how-to guides that come with the studio, and most of them
read a shared status sheet, so each knows what the others have decided and finished.

## AI models

The studio runs on your computer; the AI models run in the cloud, so your brief, script and
prompts are sent to the providers you use. These are the models it uses today:

| Job | Default provider | Alternatives |
|---|---|---|
| Writing, review, QC | Gemini (tiered by role) | OpenAI, Anthropic Claude, local Ollama or vLLM |
| Video | Google Gemini Omni | xAI Grok Imagine or ByteDance Seedance, routed by shot type when their key is present |
| Frames and references | Google Nano Banana | |
| Voice and narration | Gemini TTS | |
| Music | Google Lyria | |
| Sound effects | ElevenLabs (optional) | |

## Under the hood

The console is a Next.js app. Behind it, Python services run in Docker with PostgreSQL, Redis and
S3-compatible object storage.

<details>
<summary>Services and ports</summary>

| Service | Role |
|---|---|
| `services/api-gateway` | Public API (`/v1/productions*`, `/v1/studio/*`, `/v1/operations/*`), auth and rate limits |
| `services/orchestrator` | Productions, Producer intake, writing, shoot, QC, sound, spend and operations |
| `services/render-worker` | FFmpeg masters on the internal-only `render-net` |
| `services/protocol-bus-mcp` | Typed Redis protocol lanes for agent events |
| `services/dashboard` | Small status dashboard (optional) |
| `apps/mission-control` | The console (Next.js), also packaged as the Windows desktop app |

The console is on port 3200 and the API gateway on 8200, on this machine only. `make up` also
opens the services behind them for development (orchestrator 8201, protocol bus 8202, databases);
the installed app does not (`deploy/docker-compose.ports.yaml`).

</details>

See the [architecture guide](docs/ARCHITECTURE.md) for how the parts fit together.

## Documentation

| I want to | Read |
|---|---|
| Install it | [Setup guide](docs/setup/README.md) |
| Make my first video | [First production](docs/setup/05-first-production.md) |
| Learn the console | [Getting started](docs/user/GETTING_STARTED.md) and the [operator guide](docs/user/OPERATOR_GUIDE.md) |
| Understand the product | [Product overview](docs/00_PRODUCT_OVERVIEW.md) |
| Use the API or change settings | [API routes](docs/ROUTES_REFERENCE.md) and [settings](docs/SETTINGS_REFERENCE.md) |
| See what is done and what is next | [Implementation status](docs/IMPLEMENTATION_STATUS.md) and the [to-do list](docs/CURRENT_TODO.md) |
| Work on the code | [Contributing](CONTRIBUTING.md), and [AGENTS.md](AGENTS.md) for AI coding agents |
| Find anything else | [Documentation index](docs/DOCUMENTATION_INDEX.md) |

## License

theStudio is free and open-source software under the [MIT License](LICENSE). It began as a copy of
theFactory, an AI software factory, and is now a separate project.
