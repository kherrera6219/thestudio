<!--
Document number: TS-0.01
Document version: 4.3
Last updated: 2027-01-01
Status: Canonical
Audience: Everyone
-->
<div align="center">

# theStudio

**Tell it your idea. Approve the plan and the price. Get a finished video.**

[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.15%2B-blue)](pyproject.toml)
[![Node](https://img.shields.io/badge/node-26%2B-blue)](apps/mission-control/package.json)

[What you can make](#what-you-can-make) · [How it works](#how-it-works) · [Cost](#what-it-costs) · [Quick start](#quick-start) · [Documentation](#documentation)

</div>

theStudio is an AI movie studio that runs on your own computer. You describe a video in plain
words to an AI Producer. Together you settle the brief and a spending cap, and then a crew of
38 studio roles writes, films, checks, scores and edits it. You watch the result, change what you
like by hand or with notes, and approve it.

Everything on screen and on the soundtrack is generated: no camera, no actors, no stock footage.

![The Producer asks what the video should look like and who it is for, beside a brief that fills in as you talk and an estimated price](docs/images/producer.png)

<sub>The screenshots on this page show the real console. Those of the film "Fourth and Fur" (storyboard, look
and cast, filming, draft) come from a real production; the others show sample data.</sub>

> [!IMPORTANT]
> **Status: built, with the first real films under way.** Paid AI models have written two scripts and
> made the pictures and clips. The quality check has sent most of those clips back so far. What they
> showed wrong in the studio has been changed, but the newest parts (the comic, reviewers who watch the
> video, the Flow Master and timed sound effects) have not worked on a paid film yet. No film has been
> finished with paid models, so the quality and true cost of a whole film are still unknown.
> [What is proven and what isn't](docs/IMPLEMENTATION_STATUS.md)

## Why not just use a video generator?

A video model gives you one clip of a few seconds from one prompt. A finished video needs a
script, characters who look the same in every shot, sound, captions and an edit. theStudio does
that work around the models:

- **It plans before it films.** You see the creative plan, the script and the whole film as a comic,
  and can change each panel before any video is paid for.
- **It keeps things consistent.** Reference images of characters and places go with the shots that
  need them.
- **It checks its own work.** Creative QC watches every clip and scores it against the brief, then the
  reviewers watch the shots together as a draft. A clip that fails is changed, or filmed again, on its own.
- **It joins the shots.** The Flow Master plans how each shot opens and ends, looks at every cut, and
  trims or softens the ones that jump, for free.
- **It stays within your budget.** You set a cap for each production, and the studio stops and
  asks before going over it.
- **It changes only what you ask for.** Notes on a cut become a priced list of changes. Shots that
  aren't on the list stay as they are.
- **It leaves you in charge.** Edit shots and the cut yourself, use your own reference pictures, or
  take the whole film to Premiere Pro or DaVinci Resolve.

## What you can make

Stories, explainers, faceless channel videos, ads and music videos, in a lifelike, stylized or
animated look.

| Size | Length | What you get |
|---|---|---|
| **Short** | 15 seconds to 3 minutes | Vertical video for TikTok, YouTube Shorts, and Instagram and Facebook Reels, and a widescreen version if you also pick YouTube or Facebook |
| **Episode** | 3 to 30 minutes | Widescreen video for YouTube or Facebook with chapters, a thumbnail and two vertical cutdowns. Episodes of a series share their look, cast and places |
| **Feature** | 30 minutes and up | A film in acts, with a master for each act, a trailer and a 3840×2160 film master |

Videos of 65 seconds to 2 minutes are the first target. Music videos get an instrumental score;
the studio doesn't write or sing lyrics yet. A finished film can also get subtitles in 15 languages
and a version with the narrator dubbed.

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
works on its own and stops only when it needs an answer. The page always shows the next step, who is
working on what and about how long it takes.

1. **Brief.** Say what you want to make. The Producer asks about the choices that matter and
   suggests an answer to each; "You decide the rest" is an answer too. When the story
   needs more time than you gave it, the Producer offers lengths with their prices. If you like, pick a
   ready-made look, add your own pictures or bring back a character from an earlier film. After a
   rights check, you lock the brief together with its estimate and your spending cap.
2. **Script and storyboard.** The Director sets the vision, the Head Writer writes the script and
   the shot list, and the Flow Master plans how each shot leads into the next. **Draw the comic** shows
   every shot panel by panel, with its dialogue, voices, sounds and music beside it. Ask for a rewrite,
   change panels and notes, or press **Start filming**.
3. **Filming.** One clip is made first to check its shape. Then each shot is generated separately by
   the video model that suits it. You can watch each one as soon as it is ready.
4. **Quality check.** The reviewers watch the clips and the cuts between them. A failed clip is changed
   where that can repair it, or filmed again, within a set limit. If some still don't pass, or most
   fail at once, the studio stops with a plan: why, what changes and what it costs. For each clip you
   can add notes and keep it, change it, film it new or leave it out. You can watch a draft of the
   unfinished film at any time.
5. **Sound and edit.** Narration, sound effects timed to the picture and an original score are added,
   then the cut is rendered in the shape each platform needs, with captions. Legal looks at the finished
   film for logos, real people and known characters.
6. **Screening.** Watch the cut. Approve it, edit it yourself, or write notes and choose which of the
   resulting changes to pay for.
7. **Delivery.** Save the finished videos and upload them yourself. Each one is marked as
   AI-generated, and the console shows which AI label to set on each platform. The studio suggests
   titles, descriptions and hashtags; it posts nothing.

**Before it films,** you see every shot in pictures. You can change it or have it drawn again, and the
price follows. This film was started before the comic was added; a new one shows several panels for each shot:

![The storyboard of "Fourth and Fur": three shots as AI-made pictures of cats playing football, each with its length and description](docs/images/storyboard.png)

**So that everyone looks the same in every shot,** the studio first makes a picture of each character
and place, and all shots follow them. You can pick a look and add pictures of your own:

![Look and cast: ten ready-made looks, and the pictures the film follows, a tuxedo cat with number 88, a stadium at night and an orange tabby with number 12](docs/images/cast.png)

**While it films,** the production page shows how far it is, who is working on what and for how long, and
beside that what it has cost so far:

!["Fourth and Fur" being made: about 32% done, with a list of the crew's finished steps and their times, the Art Reviewer checking a picture, and a Stop button](docs/images/shoot.png)

**Before it is finished,** you can watch all clips so far as one draft. Here the quality check had sent
five of them back, and the page names them under the video:

![The draft of "Fourth and Fur" in the player: an orange tabby quarterback in a white helmet in a stadium at night, under the words: all clips so far in one video, not the finished film](docs/images/draft.png)

**After you send a cut back,** your notes become changes with a price, and nothing is filmed until
you agree:

![Two changes made from notes: film shot 2 again for about $1.44, and leave out shot 12 at no cost. A request for a real orchestra is listed as not possible](docs/images/changes.png)

**When the film is finished,** ask for titles, a description and hashtags that fit each platform:

![Suggested titles for a film with a reason for each, and a TikTok description with hashtags, all with copy buttons](docs/images/publishing.png)

## What you can change yourself

| You want to | Where | Cost |
|---|---|---|
| Change a shot's description, panels, camera, words, sounds or length before filming | Storyboard, **Edit panels and notes** | A few cents for the rights check; the film is priced again |
| Follow your own picture of a character, place, product or look | Look and cast | A few cents for the rights check |
| Use a ready-made look, or a character or place of an earlier film | Look and cast | Free |
| Reorder and trim shots, swap takes, add fades, set the music's level | Screening, **Edit the cut** | Free |
| Change one thing in a clip, such as the color of a lamp | Screening, **Fix something in shot…** | What filming those seconds costs |
| Add subtitles, or dub the narrator | Screening, **Other languages** | Usually a few cents |
| Finish the film in another editor | Screening, **Export for Premiere and Resolve** | Free |

Changing a clip, the comic, the Flow Master, timed sound effects, the third video model, translation,
dubbing and the title suggestions have only been tested with stand-ins for the AI providers so far. The
export has not been opened in Premiere or Resolve yet.

## What it costs

theStudio is free. You pay the AI providers directly, through your own API keys. Chat
subscriptions such as Gemini Ultra or ChatGPT Pro don't include API use.

- **An estimate comes first.** With the default planning rates, a 75-second video with one
  character and one location is estimated at about $20, most of it for video, a 30-second one at
  about $9 and a 15-second one at about $6. No finished film has tested these figures yet.
- **Two caps limit spending.** One is for each production, and an optional one covers all
  productions in a calendar month. Each job reserves its cost against both before it starts.
- **Practice is nearly free.** A dry run goes through every step with placeholder pictures and
  sound. Only the writing uses a paid model, for a few cents.
  [Sample mode](docs/SETTINGS_REFERENCE.md#sample-mode) needs no key at all and makes a film of test
  patterns.

## Quick start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/), Python 3.15, Node 26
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
2. Put your Gemini key in **Settings**. Keys for xAI and BytePlus (more video models) and ElevenLabs
   (sound effects) are optional.
3. Follow [the first-production guide](docs/setup/05-first-production.md). It starts with a dry
   run.

No `make` on your machine, or something not working? The [setup guide](docs/setup/README.md) goes
step by step.

**Windows app.** The console can also run as a desktop app that starts the studio for you. There
is no ready-made download yet; you can
[build the installer yourself](docs/setup/06-windows-desktop-build-and-install.md). It isn't
code-signed, so Windows warns you when you open it.

## Your films and your data

- **Backups by themselves.** The studio copies everything once a day and tests a backup every week.
  The desktop app can keep a second copy on another drive.
- **Nothing gone by accident.** Deleted productions wait 30 days in the trash, and work that a
  restart cut short carries on where it stopped.
- **A Health page** says in plain words what is wrong and what to do.
- **An activity log** records every decision about money, films and keys.
- **Your keys** stay encrypted on your computer. **Settings → Your data** lists what each AI provider
  gets.

## Content rules

Every production follows three rules:

- Everything is generated. No real footage. Your own pictures only serve as references.
- No identifiable real people.
- No copyrighted characters, music, logos or other protected material.

Legal and Clearances, one of the AI roles, checks the brief, the script, your own pictures and any new
words in an order, and looks at the finished film. It is a safeguard, not legal advice.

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
| Camera and Shots | Director of Photography, Flow Master, Shot Specialists (photoreal, stylized, animation), Performance and Lip Sync, VFX |
| Sound and Post | Post Supervisor, Mix Reviewer, Voice Casting, Composer, Sound Effects, Editor, Colorist, Titles and Captions |
| Support ring | Line Producer, Legal and Clearances, Safety, Archivist, Version Keeper, Render Wrangler, Technical QC, Creative QC, Platform Packager, Audience Analyst |

The roster is defined in [`studio/roster.py`](services/orchestrator/orchestrator/studio/roster.py).

</details>

The agents work from film playbooks and how-to guides that come with the studio, and most of them
read a shared status sheet, so each knows what the others have decided and finished. An agent that
needs to see a shot, the draft or the film for its job can ask to watch it.

## AI models

The studio runs on your computer; the AI models run in the cloud, so your brief, script and
prompts are sent to the providers you use. These are the models it uses today:

| Job | Default provider | Alternatives |
|---|---|---|
| Writing, review, QC, translation | Gemini (tiered by role) | OpenAI, Anthropic Claude, local Ollama or vLLM |
| Video | Google Gemini Omni | xAI Grok Imagine for long, effects and animation shots when its key is present; ByteDance Seedance takes those shots when there is only a BytePlus key |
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
