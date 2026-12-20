<div align="center">

# theStudio

**An AI movie studio: from an idea to a finished film.**

*theStudio turns a plain-language idea into finished, platform-ready video, from short-form clips for TikTok, YouTube Shorts and Facebook up to episodes and full films. A Producer agent shapes the idea into a locked brief and budget, then specialist departments write, design, generate, edit and score it, with quality gates between every stage.*

[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)

</div>

---

> **Status: foundation.** theStudio started as a copy of [theFactory](https://github.com/kherrera6219/theFactory) v2.3.0, an AI software factory, and is being converted to film production. The platform (orchestrator, state machine, protocol bus, knowledge store, audit ledger, vault, console, desktop app) is in place. The studio domain layer is in [`services/orchestrator/orchestrator/studio/`](services/orchestrator/orchestrator/studio/), and the mission pipeline is being switched over to it phase by phase. Read [`docs/STUDIO_FOUNDATION.md`](docs/STUDIO_FOUNDATION.md) for the decisions and the conversion order.

## How a production runs

```
[ PITCH & BRIEF ] ➔ [ SCRIPT & BOARDS ] ➔ [ LOOK DEV ] ➔ [ SHOTS ] ➔ [ QC ] ➔ [ EDIT & SOUND ] ➔ [ SCREENING ] ➔ [ MASTERS ]
```

1. **Pitch and brief.** You bring an idea to the Producer. The Producer asks clarifying questions and writes a production brief: story, style, runtime, platforms, characters and a cost estimate. You lock the brief and the budget together. Nothing is generated before that.
2. **Script and storyboard.** The Story department writes the script and the storyboard artist draws the frames.
3. **Look development.** Character and location references keep faces, costumes and sets consistent from shot to shot.
4. **Shots.** Every shot is generated on its own. Shots that don't depend on each other run in parallel, and a shot that fails QC is regenerated alone.
5. **QC.** Technical checks (resolution, frame rate, duration, loudness, captions) and a creative review against the brief.
6. **Edit and sound.** Assembly, voices, score, sound effects, color and titles.
7. **Screening.** You review the finished cut.
8. **Masters.** One master per platform shape (9:16 and 16:9), captions and a thumbnail. Uploading is manual for now.

## Production tiers

| Tier | Runtime | Typical output |
|---|---|---|
| Short | 15 seconds to 3 minutes | 9:16 for TikTok, Shorts and Reels, plus a 16:9 cut |
| Episode | 3 to 30 minutes | YouTube or Facebook video, chapters, thumbnail, cutdowns |
| Feature | 30 minutes and up | Film master, trailer, social cutdowns |

## The studio roster

38 agents, organized the way a studio is:

| Group | Roles |
|---|---|
| Executive and interface | Producer, Director |
| Story | Head Writer, Script Editor, Screenwriter, Dialogue Writer, Hook Writer, Researcher |
| Art and Look | Production Designer, Art Reviewer, Character Designer, Environment Designer, Storyboard Artist |
| Camera and Shots | Director of Photography, Continuity Reviewer, Shot Specialists (photoreal, stylized, animation), Performance and Lip Sync, VFX |
| Sound and Post | Post Supervisor, Mix Reviewer, Voice Casting, Composer, Sound Effects, Editor, Colorist, Titles and Captions |
| Support ring | Line Producer, Legal and Clearances, Safety, Archivist, Version Keeper, Render Wrangler, Technical QC, Creative QC, Platform Packager, Audience Analyst |

Each department has a head and a reviewer, the same manager-and-auditor pattern theFactory uses for its pods.

## Content rules

Every production follows three standing rules: all footage, characters, voices and music are generated, with no real footage; no identifiable real people; and no copyrighted characters, music, logos or other protected material. The Producer's brief carries these rules, and a rights screen flags briefs that ask for otherwise.

## Models

Generation runs on cloud models through their APIs. Image, video, voice, music and sound-effect providers sit behind one interface ([`studio/media_providers.py`](services/orchestrator/orchestrator/studio/media_providers.py)), so the best current model can be swapped in from settings. Writing and review use the same multi-provider text routing theFactory had (Gemini, Claude, GPT, or local models).

## Quick start

The platform setup is unchanged from theFactory. The full guide is in [`docs/setup/README.md`](docs/setup/README.md).

```bash
git clone https://github.com/kherrera6219/thestudio.git
cd thestudio
cp .env.example .env
# Replace all CHANGE_ME_* values (see docs/setup/02-environment-and-secrets.md)
python scripts/check_env.py
make tls-certs
make up-condensed
```

Then open the console at [http://localhost:3200](http://localhost:3200). theStudio uses its own ports (console 3200, API gateway 8200, orchestrator 8201, and every data service shifted by 100), so it can run next to theFactory on the same machine. Its Docker project (`thestudio`) and desktop app (`theStudio Console`) are separate, so they never overwrite each other's containers, data or install.

## Platform

These parts carry over from theFactory and are documented in [`docs/`](docs/DOCUMENTATION_INDEX.md):

- **Orchestrator and Mission Flow v2**: the state machine, recovery and approvals ([`docs/MISSION_FLOW_V2.md`](docs/MISSION_FLOW_V2.md)).
- **Protocol bus**: six typed Redis streams for directives, production, audit, knowledge, user updates and traffic ([`docs/PROTOCOL_ENVELOPES.md`](docs/PROTOCOL_ENVELOPES.md)).
- **Knowledge store**: PostgreSQL plus vector search, which becomes the story and style bible ([`docs/KNOWLEDGE_LAKE_AND_EMBEDDINGS.md`](docs/KNOWLEDGE_LAKE_AND_EMBEDDINGS.md)).
- **Audit ledger and signing**: provenance for every asset and decision.
- **Vault, cost tracking and spend caps**: provider keys stay local and encrypted.
- **Console and desktop app**: Next.js web console and a Windows desktop app ([`docs/ELECTRON_INSTALLER.md`](docs/ELECTRON_INSTALLER.md)).
- **Architecture**: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). Software-specific parts (language specialists, code sandboxes, SBOMs) are still present and will be removed as the pipeline converts.

## License

theStudio is free and open-source software licensed under the [MIT License](LICENSE).
