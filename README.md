<!--
Document number: TS-0.01
Document version: 2.1
Last updated: 2026-12-24
Status: Canonical
Audience: Everyone
-->
<div align="center">

# theStudio

**An AI movie studio: from an idea to a finished film.**

*theStudio turns a plain-language idea into finished, platform-ready video, from short-form clips for TikTok, YouTube Shorts and Facebook up to episodes and full films. A Producer agent shapes the idea into a locked brief and budget, then specialist departments write, design, generate, edit and score it, with quality gates between every stage.*

[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.14%2B-blue)](pyproject.toml)
[![Node](https://img.shields.io/badge/node-26%2B-blue)](apps/mission-control/package.json)

</div>

---

> **Status: built out, not yet proven on a paid run.** All four build-out milestones are in the code: the first finished video (Milestone 1), a studio-only platform (Milestone 2), episodes and series (Milestone 3) and features (Milestone 4). The next step is the first real production with live provider keys; see [`docs/setup/05-first-production.md`](docs/setup/05-first-production.md). theStudio began as a copy of theFactory, an AI software factory, and is now a separate project.

## How a production runs

```
[ PITCH & BRIEF ] ➔ [ SCRIPT & BOARDS ] ➔ [ SHOTS ] ➔ [ QC & REDOS ] ➔ [ NARRATION & SOUND ] ➔ [ RENDER ] ➔ [ SCREENING ] ➔ [ MASTERS ]
```

1. **Pitch and brief.** You bring an idea to the Producer. The Producer asks clarifying questions and fills in a production brief: story, style, runtime, platforms, characters and tone. Legal and Clearances checks the brief, and you lock it together with its cost estimate and a spend cap. Nothing is generated before that.
2. **Script and storyboard.** The Head Writer writes the script and shot list, the Script Editor reviews it, Legal reads it, and the Storyboard Artist draws a frame per shot. If the shot-list estimate is over your cap, the production waits for you.
3. **Shots.** Every shot is generated on its own, routed to the video model that suits its style. Character and location references keep faces, costumes and sets consistent. Each job reserves its cost before it starts.
4. **QC and redos.** Creative QC watches every shot against the brief, and a failed shot is regenerated alone, within a redo budget.
5. **Narration and sound.** Narration, sound effects under each shot, and an original score.
6. **Render.** The render worker (FFmpeg on a network with no route out) assembles the cut and makes one master per platform shape, with captions, chapters and a thumbnail.
7. **Screening.** You watch each master and approve it or send it back with notes. The Director turns your notes into a priced list of changes, and only the shots you agree to are made again.
8. **Masters.** Approved masters carry a provenance manifest, an embedded AI-generated tag and, when a signer is set up, C2PA Content Credentials. Save the videos from the console; uploading to platforms is manual for now.

## Production tiers

| Tier | Runtime | Typical output |
|---|---|---|
| Short | 15 seconds to 3 minutes | 9:16 for TikTok, Shorts and Reels, plus a 16:9 cut |
| Episode | 3 to 30 minutes | YouTube or Facebook video with chapters, a thumbnail and two vertical cutdowns; episodes of one series share a story bible |
| Feature | 30 minutes and up | Acts, sequences and scenes; a master per act, a trailer, and a film approval that needs every act approved |

## The studio roster

38 roles, organized the way a studio is:

| Group | Roles |
|---|---|
| Executive and interface | Producer, Director |
| Story | Head Writer, Script Editor, Screenwriter, Dialogue Writer, Hook Writer, Researcher |
| Art and Look | Production Designer, Art Reviewer, Character Designer, Environment Designer, Storyboard Artist |
| Camera and Shots | Director of Photography, Continuity Reviewer, Shot Specialists (photoreal, stylized, animation), Performance and Lip Sync, VFX |
| Sound and Post | Post Supervisor, Mix Reviewer, Voice Casting, Composer, Sound Effects, Editor, Colorist, Titles and Captions |
| Support ring | Line Producer, Legal and Clearances, Safety, Archivist, Version Keeper, Render Wrangler, Technical QC, Creative QC, Platform Packager, Audience Analyst |

Each department has a head and a reviewer. The roster is in [`studio/roster.py`](services/orchestrator/orchestrator/studio/roster.py).

## Content rules

Every production follows three standing rules: all footage, characters, voices and music are generated, with no real footage; no identifiable real people; and no copyrighted characters, music, logos or other protected material. The brief carries these rules, and Legal and Clearances screens the brief, the script and every generation prompt before money is spent.

## Models

Generation runs on cloud models through their APIs, and each provider is swappable behind one interface ([`studio/media_providers.py`](services/orchestrator/orchestrator/studio/media_providers.py)):

| Job | Default provider | Alternatives |
|---|---|---|
| Writing, review, QC | Gemini (tiered by role) | OpenAI, Anthropic Claude, local Ollama or vLLM |
| Video | Google Veo | xAI Grok Imagine, routed by shot type when an xAI key is present |
| Frames and references | Google Imagen | |
| Voice and narration | Gemini TTS | |
| Music | Google Lyria | |
| Sound effects | ElevenLabs (optional) | |

`STUDIO_MEDIA_PROVIDER=dry-run` makes placeholder media, so the whole flow can be tested at no cost.

## Quick start

The full guide is in [`docs/setup/README.md`](docs/setup/README.md). You need Docker Desktop, Python 3.14 and Node 26 (24 also works).

```bash
git clone https://github.com/kherrera6219/thestudio.git
cd thestudio
cp .env.example .env
# Replace all CHANGE_ME_* values (see docs/setup/02-environment-and-secrets.md)
python scripts/check_env.py
make tls-certs
make up
```

Then open the console at [http://localhost:3200](http://localhost:3200), put your provider keys in **Settings**, and follow [the first-production guide](docs/setup/05-first-production.md).

theStudio uses its own ports (console 3200, API gateway 8200, orchestrator 8201, protocol bus 8202, and every data service shifted by 100), its own Docker project (`thestudio`) and its own desktop app (`theStudio Console`), so it can run next to theFactory on the same machine.

## What runs

| Service | Role |
|---|---|
| `services/api-gateway` | Public API (`/v1/productions*`, `/v1/studio/*`, `/v1/operations/*`), auth and rate limits |
| `services/orchestrator` | Productions, Producer intake, writing, shoot, QC, sound, spend and operations |
| `services/render-worker` | FFmpeg masters on the internal-only `render-net` |
| `services/protocol-bus-mcp` | Typed Redis protocol lanes for agent events |
| `services/dashboard` | Small status dashboard |
| `apps/mission-control` | The console (Next.js), also packaged as the Windows desktop app |

Data: PostgreSQL (through PgBouncer), Redis, Qdrant, Neo4j and S3-compatible object storage (SeaweedFS). See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Documentation

- [Documentation index](docs/DOCUMENTATION_INDEX.md)
- [Product overview](docs/00_PRODUCT_OVERVIEW.md) and [studio foundation](docs/STUDIO_FOUNDATION.md) (decisions and what each build-out PR added)
- [Using the console](docs/user/GETTING_STARTED.md) and [operator guide](docs/user/OPERATOR_GUIDE.md)
- [API routes](docs/ROUTES_REFERENCE.md) and [settings](docs/SETTINGS_REFERENCE.md)
- [Contributing](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md) for AI coding agents

## License

theStudio is free and open-source software licensed under the [MIT License](LICENSE).
