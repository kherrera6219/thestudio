# Product Overview

Document number: TS-0.05
Document version: 2.4
Last updated: 2026-12-29
Status: Canonical
Audience: Operators, developers, evaluators, and new contributors

This is the five-minute orientation for theStudio. Read it first if you are new to the
project.

## What theStudio is

theStudio is an AI movie studio that runs on your own machine. You bring an idea; a Producer
agent turns it into a locked brief with a cost estimate and a spend cap; and a roster of 38
studio roles writes, designs, generates, checks, scores, renders and delivers a finished
video. Short-form clips for TikTok, YouTube Shorts, Instagram and Facebook Reels are the
first target, and the same pipeline makes episodes and full films.

The services and the data run locally in Docker. Generation runs on cloud models through
their APIs, with your own keys.

## What it is not

- **Not a single-prompt video generator.** A production is planned, written, reviewed,
  generated shot by shot, checked and edited, with a person deciding at the points that
  matter (brief, cost, screening).
- **Not a tool for real footage or real people.** Everything is generated. Real
  footage, identifiable real people and copyrighted characters, music or logos are out
  of scope, and the rights check blocks them.
- **Not an auto-publisher.** The studio hands over finished masters with their AI labels and
  suggests titles, descriptions and hashtags; you upload them yourself.
- **Not theFactory.** theStudio began as a copy of theFactory, an AI software factory, and
  is now a separate project. The software pipeline (missions, code sandboxes, language
  specialists) has been removed.

## How a production runs

| Step | Who | What happens | Your decision |
|---|---|---|---|
| Pitch and brief | Producer, Line Producer, Legal | The Producer asks questions until the brief is complete; Legal checks it; the Line Producer estimates the cost from the runtime | Lock the brief, the estimate and the cap together |
| Script and storyboard | Head Writer, Script Editor, Legal, Flow Master, Storyboard Artist | Script and shot list, review, rights check, how each shot opens and ends, the film as a comic when you ask for it, a shot-list estimate | Approve the estimate if it is over the cap; rewrite with notes; change or redraw single shots |
| Shots | Director of Photography, Shot Specialists | Each shot generated on the model that suits it, with character and location references; spend reserved per job | |
| QC and redos | Creative QC, Flow Master, Technical QC | Each clip watched and scored against the brief, then every cut and the draft as a whole; rough cuts trimmed or softened for free, failed clips changed or filmed again within a redo budget | Agree to the priced plan for shots QC could not pass; keep, change, film new or leave out each |
| Narration and sound | Voice, Composer, Sound Effects | Narration lines, effects at the moment they are seen, an original score | |
| Render | Render Wrangler, Platform Packager, Legal | FFmpeg cut, one master per platform shape, captions, chapters, thumbnail; Legal looks at the finished film | |
| Screening | You | Watch each master | Approve, edit the cut yourself, or send back with notes |
| Delivery | Packager, Audience Analyst | Provenance manifest, AI-generated tag, optional C2PA signature, the platform's AI label; titles, descriptions and hashtags when you ask | Upload by hand |

## What you can change by hand

- **Before filming:** each shot's words, comic panels, notes on voices, sound and music, camera and length; a ready-made look; your own
  reference pictures; characters and places of earlier films; the series a film belongs to.
- **After the first cut:** order, trims, takes, fades and music level; one thing inside a clip;
  subtitles in 15 languages and a dubbed narrator; an export for Premiere Pro and DaVinci Resolve.

How each works is in the [operator guide](user/OPERATOR_GUIDE.md#changing-the-film-yourself).

## Content types and styles

- **Content types:** narrative, explainer, faceless channel, ad, music video, other.
- **Visual styles:** photoreal, stylized, animation. The Director of Photography routes each
  shot to the shot specialist for its style.

## Production tiers

| Tier | Runtime | Output |
|---|---|---|
| Short | 15 s to 3 min | 9:16 (1080×1920) and 16:9 masters |
| Episode | 3 to 30 min | 16:9 master with chapters, a thumbnail and two vertical cutdowns; series share a story bible |
| Feature | 30 min and up | Acts, sequences, scenes and shots; a master per act, a trailer, and a film master (3840×2160, 24 fps) |

Delivery targets: TikTok, YouTube Shorts, Instagram Reels, Facebook Reels, YouTube, Facebook
video and a film master (`studio/platform_specs.py`).

## Money

- Every production has a cap, approved with the brief. The shot list is re-estimated after
  the script; an estimate over the cap stops the production until you approve it. A shoot that reaches the cap stops too, and
  carries on once you raise it.
- `STUDIO_MONTHLY_CAP_USD` caps spend across all productions in a calendar month.
- Each generation job reserves its cost before it starts and settles it afterwards, so two
  jobs cannot both spend the last dollar.
- `STUDIO_MEDIA_PROVIDER=dry-run` runs the whole pipeline with placeholder media at no media
  cost. `sample` makes a finished film of test patterns marked SAMPLE, with no key and no cost.

## Who it is for

- Creators making short-form video, explainers and faceless channels.
- Small teams producing series or ads who want a governed pipeline rather than one-off
  prompts.
- Developers who want an open, local-first base for multi-agent media production.

## Where to go next

| Need | Read |
|---|---|
| Install and run it | [setup/README.md](setup/README.md) |
| Make the first video | [setup/05-first-production.md](setup/05-first-production.md) |
| Use the console | [user/GETTING_STARTED.md](user/GETTING_STARTED.md) |
| Decisions and what each build-out PR added | [STUDIO_FOUNDATION.md](STUDIO_FOUNDATION.md) |
| How it is built | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Everything else | [DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md) |
