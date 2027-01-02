# theStudio Foundation

Document number: TS-0.09
Document version: 2.23
Last updated: 2027-01-02
Status: Canonical
Audience: Operators, developers, maintainers, and AI coding agents

theStudio is an AI movie studio built on theFactory's platform. It turns an idea into
finished video, from short-form clips for TikTok, YouTube Shorts and Facebook up to
episodes and full films. This document records the product decisions, what was carried
over from theFactory, and how the conversion went, build-out PR by PR. The conversion is
finished: theFactory's software pipeline is gone, and current state is in
[IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

theStudio is a separate project from theFactory. It shares the core idea of a governed
multi-agent pipeline, but it does not pull changes from theFactory.

---

## Product decisions (2026-12-20)

| Topic | Decision |
|---|---|
| First target | A finished video of 65 seconds to 2 minutes |
| Content | All types: narrative, explainers and faceless channels, ads, music videos. Styles from lifelike to animation |
| Real people | None. Everything is generated, with no real footage. Characters may resemble people, but copyrighted material is avoided |
| Budget | Set per production. The Producer estimates the cost and the person approves it with the brief, like theFactory's SOW and spend cap |
| Models | Cloud models through APIs only, with providers swappable for the best current video, image and audio models |
| Control | A person brings an idea to the Producer (theFactory's PM). The Producer asks questions and locks the brief, then the studio runs and returns only when it needs a decision |
| Publishing | Manual for now: the studio hands over files. Platform uploads can be connected later |

## How a production runs

1. **Pitch and brief.** The Producer (`STUDIO-01-PRODUCER`) chats with the person and fills in a `ProductionBrief` (`studio/brief.py`). Open problems become clarifying questions. The person locks the brief and its cost estimate together.
2. **Script and storyboard.** The Story department writes the script; the storyboard artist draws frames.
3. **Look development.** Character and location reference art that keeps every shot consistent.
4. **Shot generation.** Shots wait only on the references they use, so independent shots generate in parallel and a failed shot is retried alone (`studio_shoot.py`).
5. **QC.** Technical QC (resolution, frame rate, duration, loudness, captions: `studio/platform_specs.check_master`) and creative QC against the brief.
6. **Edit and sound.** Assembly, voice, score, effects, color and titles.
7. **Screening.** The person reviews the finished cut.
8. **Platform masters.** One master per aspect ratio, captions and a thumbnail.

## The studio domain layer

All studio vocabulary lives in `services/orchestrator/orchestrator/studio/`. The modules are
pure and side-effect free; the `studio_*` service modules next to them do the I/O.

| Module | Replaces in theFactory | What it holds |
|---|---|---|
| `roster.py` | `agent_registry.py` (43 software agents) | 38 studio roles: Producer, Director, four departments (Story, Art and Look, Camera and Shots, Sound and Post) each with a head and a reviewer, craft specialists, and a support ring. The factory agents were removed in PR 10d |
| `production_tiers.py` | `build_tiers.py` | Short (15 s to 3 min), Episode (3 to 30 min), Feature (30 min and up) |
| `brief.py` | The SOW / feature contract | `ProductionBrief`, `normalize_brief`, the rights screen and `lock_brief` |
| `platform_specs.py` | Toolchain syntax gates | Delivery specs for TikTok, YouTube Shorts, Instagram and Facebook Reels, YouTube, Facebook and a film master, plus `check_master` |
| `shots.py` | Slice planning for code files | `Scene`, `Shot`, and the check of their length against the brief |
| `cost.py` | `sow_estimator.py`, `llm_pricing.py` (text model prices) | Cost per production from the shot list and configured rates, and the budget gate |
| `media_providers.py` | `llm_delegation` (text only) | The `MediaProvider` interface for image, video, voice, music and sound effects, a registry that fails closed, and a no-network dry-run provider |
| `producer.py` | The PM chat intake | The Producer's turn: editable brief fields, questions for what is open, the model prompt and its parser, and the no-model fallback |
| `personas.py` | `agent_personas.py` | Film-production personas and the standing rules for every studio role |
| `script.py` | The planner's slice plan | Script drafting and review rules, runtime fitting, storyboard frame prompts, the shot-list estimate |
| `providers/` | Provider adapters in `llm_delegation` | Gemini image, video, voice and music adapters and each provider's commercial-use terms (the one part of `studio/` that calls the network) |
| `rights.py` | Compliance review | The Legal and Clearances verdict, bound to a digest of the text it read, and what blocks a lock |
| `production_records.py` | Mission state rules | Production statuses and their allowed moves, shot-plan validation, take and asset rules, and the spend check against the approved cap |

Shot specialists are bound to visual style (photoreal, stylized, animation), not to a vendor.
Each specialist is then bound to whichever video provider is configured, so the best model
can be swapped in without changing the roster.

## Stored productions (build-out PR 1)

A production is stored in five tables from migration `V015_productions.sql`:

| Table | Holds |
|---|---|
| `productions` | Title, tier, status, the brief, the cost estimate, the approved cap and actual spend |
| `production_scenes` | Ordered scenes |
| `production_shots` | Ordered shots per scene, with duration, style, characters, location, camera and dialogue, and the selected take |
| `production_assets` | Every generated image, clip, voice, music, effect, caption and master, stored as an object-store key with its cost |
| `production_takes` | Every generation attempt per shot, numbered per shot, with its status, score and review notes |

Statuses move `draft` → `brief_locked` → `in_production` → `in_review` → `delivered`, with
`cancelled` reachable before delivery. Screening notes send `in_review` back to
`in_production`, and a locked brief can be re-opened to `draft` before generation starts.
Notes change shots only through a priced plan the client agrees to (`studio/changes.py`);
until then the run and the shoot are refused.
The brief is locked together with the cost estimate and an approved cap that covers it,
and only when the rights screen and brief check report nothing open. The shot plan can be
replaced only before generation starts. A take or asset whose cost would pass the cap is
refused, and selecting a take marks the shot approved.

`storage_productions.py` reads and writes these rows. The orchestrator serves them under
`/internal/productions` (`routes/productions/`): list, create, read with the shot plan,
update, `lock-brief`, `shot-plan`, `assets`, and per-shot `takes`. `PRODUCE_VIDEO` is the
mission type for a production; the pipeline that acts on it arrives in later build-out PRs.
Tests run against a real PostgreSQL 16 (`tests/services/test_studio_productions.py`).

## Producer intake (build-out PR 2)

The person and the Producer build the brief together, one turn at a time, through
`POST /internal/productions/{id}/producer`. Each turn updates the draft brief and returns
the Producer's reply, the questions still open, and a runtime-based estimate. Turns run
on the Producer's own model route (`STUDIO-01-PRODUCER`, advanced tier) and fall back to a
deterministic turn with no provider key, so intake always works.

- **Saved conversation.** `metadata.producer` holds the last 60 messages, the open questions,
  what is still missing and the estimate, so the console can show the conversation again.
- **Picked answers.** `answers` maps a question's id to the option picked. They go into the
  brief before the model runs (`producer.answer_updates`).

- **Estimate at lock.** No shot list exists when the brief locks, so the Line Producer
  prices it from runtime and tier (`cost.estimate_from_runtime`): video with retakes,
  reference sheets, storyboard frames, voice, music, sound effects, the QC model watching
  footage, and writing. Rates default to the Gemini API's prices and can be overridden
  with `STUDIO_RATES_JSON`. The lock keeps the higher of this figure and any figure the
  caller sends. PR 4 re-prices from the shot list and stops if that passes the cap.
- **Rights review.** `POST /internal/productions/{id}/rights-review` runs Legal and
  Clearances: the phrase screen plus a model check for named real people, existing
  characters, brands and lyrics (`studio/rights.py`, `studio_intake.py`). The verdict is
  stored with a digest of the exact brief it read. A brief locks only after a clear model
  review of that same brief, or with a written `rights_override_note` that is recorded
  with the production. A phrase-only review (no model available) never clears a brief.
- **Keys.** Provider keys arrive per request in `vault`, are visible only to that
  request's model calls, and are never stored.

## Live studio roster (build-out PR 3)

The 38 studio roles are the live roster: synthesized heartbeats, `/health` agent counts, the
agent integrations snapshot and the console's Agents page all report it. PR 3 added the
roster behind a `STUDIO_MODE` flag; PR 10d removed the flag and the factory's 43 agents, so
the studio roster is the only one.

- **Personas.** Each role has its own film-production persona in `studio/personas.py` (scope,
  background, traits, methods, standards, mistakes to avoid, what it works from) plus the
  studio's standing rules. `agent_personas.py` sends all of it as the system prompt of the
  role's model calls. The Head Writer and Creative QC also carry the craft of the roles they
  cover (`roster.covered_by`).
- **Guidance by project.** `studio/project_guidance.py` says how each role changes its
  approach for each content type and visual style. Task prompts add it once the brief is
  known, so the system prompt stays the same on every call and can be cached. Fixed-step
  roles have a persona and guidance on the Agents page, but no model reads them.
- **Playbooks.** `knowledge/film/` holds a core playbook for each project type and 26 how-to
  guides. A role's sections of the core playbook are part of its guidance and always reach it.
  The guides are published to the knowledge lake in PostgreSQL, and a search picks up to three
  for each job. See [KNOWLEDGE_LAKE_AND_EMBEDDINGS.md](KNOWLEDGE_LAKE_AND_EMBEDDINGS.md).
- **Status sheet.** Before each model call on a production, the role reads one page of facts
  from the records: decided, done, open notes, next (`studio/status_sheet.py`,
  `studio_context.py`). Work done for an earlier version of the brief is left out. Creative QC
  and the Art Reviewer do not see their own earlier verdicts, and Legal sees no sheet or guides.
- **Models.** Each role has a tier (`studio/roster.py` `STUDIO_MODEL_TIER`): flagship,
  advanced or economy, from the build plan. It resolves to a model the same way the
  factory's tiers do (Gemini 4 Carbon, Gemini 4 Neon or Gemini Helium; the matching OpenAI and Claude
  tiers when those are selected). Per-role overrides in Settings accept studio ids.
- **Build status.** `ONLINE_IN_BUILD_PR` records the PR in which each role starts real
  work. The Agents page labels roles whose PR has not landed as planned.
- **Heartbeats.** Studio roles are in-process model calls, so their heartbeats are
  synthesized and they never claim a live probe. A role shows as busy only while one of its
  steps is running (`studio/activity.py`).
- The Producer and Legal and Clearances now call models under their own ids
  (`STUDIO-01-PRODUCER`, `STUDIO-30-LEGAL`).

## Script, review and storyboard (build-out PR 4)

`POST /internal/productions/{id}/script` runs the Story department on a locked brief:

1. The Head Writer drafts scenes and shots with durations (`studio/script.py`,
   `studio_writing.py`). Durations are scaled so the total lands within 10% of the target
   runtime, with shots of 10 to 15 seconds (one generated clip each). A runtime of 16 to 19
   seconds can't be made of such clips, so it becomes 15 or 20 (`cost.clip_runtime`).
2. The Script Editor reviews it. Rule checks always run (runtime, shot length, speakable
   dialogue, characters that are in the brief) and block on their own; a model review adds
   notes. The writer revises on those notes up to twice.
3. Legal and Clearances reviews the finished script. Any flag stops it.
4. The approved script becomes the shot plan, and the Storyboard Artist gets one frame
   prompt per shot. The frames are recorded as planned; PR 5 generates their images.
5. The Line Producer re-prices from the shot list. When that passes the cap, the
   production keeps the plan but stops (`metadata.cost_hold`) and cannot move to
   `in_production` until `POST .../approve-estimate` sets a cap that covers it. The same route raises the
   cap of a production whose shoot stopped at it; the next run then carries on.

The answer's `status` is `ready`, `needs_approval`, `needs_revision` or `rights_blocked`,
and the whole record is kept in `metadata.script`. With no model available the writer
falls back to a plain three-act skeleton of the logline and synopsis that an operator can
edit with `PUT .../shot-plan`.

## Media providers (build-out PR 5)

Gemini API is the first real provider (`studio/providers/gemini.py`): Nano Banana
2.1 for images, Omni 1.2 Flash for video (whole seconds, 3 to 15; speech and sound included),
Gemini 3.8 Flash TTS for voice (WAV) and Lyria 3.5 for music, all through the Interactions
API with `store: false`; a video request is stored, because Google asks for that, and deleted
once the clip is here. Model ids are settings (`STUDIO_GEMINI_*_MODEL`). A setting that
names a model Google has shut down shows a warning in Settings and is never called.
Clips are asked for in 1080p; Omni enlarges them to that size itself, and Grok Imagine films
1080p natively but stops at 720p for shots with reference images. `STUDIO_MEDIA_PROVIDER=dry-run`
swaps in placeholders with no network and no cost. `sample` makes a finished film for free: test
patterns and tones marked SAMPLE, and scripted answers for the text roles
([Sample mode](SETTINGS_REFERENCE.md#sample-mode)).

- **Keys.** `gemini_api_key` in the request's `vault`, else `GEMINI_API_KEY`. Never stored.
  With neither, generation answers 503: routing fails closed.
- **Every prompt is reviewed.** Legal runs the phrase screen and the model check on each
  prompt before the provider sees it; a flag answers 409 and nothing is charged.
- **Refusals are rewritten, not retried.** The Director of Photography rewrites a refused
  prompt once, Legal reviews the rewrite, and the provider gets one more try. A second
  refusal answers 422 `escalated` with both prompts for a person to decide.
- **Spend.** The provider's estimate must fit the remaining cap before the call; the actual
  cost is charged when the asset is recorded against a per-job reservation (PR 6).
- **Storage.** Bytes go to object storage at `productions/{id}/{kind}/{sha256}.{ext}`, and
  the asset keeps the prompt, any rewrite, the rights reviews and the provider's terms URL.
- **Terms.** `GET /internal/studio/providers` shows the provider, models, prices and the
  commercial-use summary from `studio/providers/__init__.py` `PROVIDER_TERMS`.
- **Routes.** `POST /internal/productions/{id}/generate` makes one asset;
  `POST .../storyboard/generate` turns the script's planned frames into images.

Sound effects come from ElevenLabs (added after PR 13, see "Sound pass" below); lip sync
still relies on the video model's own dialogue audio. The console Settings panel for this
lands with the studio console (PR 9). Live adapter tests run only with
`STUDIO_LIVE_MEDIA_TESTS=1` and a real key.

## Shot production (build-out PR 6)

`POST /internal/productions/{id}/shoot` runs the shoot in the background (or inline with
`"wait": true`) and `GET` on the same path reports progress. The engine
(`studio_shoot.py`, planning in `studio/shoot.py`):

1. Moves a locked production to `in_production`.
2. Makes one reference image per character and location in the shot plan, once, so every
   shot of a subject is anchored to the same look.
3. Shoots each planned shot as a video clip, up to `max_parallel` at a time (default 3),
   with the shot's references attached. Each attempt is a take; a provider error retries
   once, after a short random pause or the wait the provider asks for (up to two minutes), a refused prompt goes through the rewrite path and then becomes a decision.
4. Writes the report to `metadata.shoot`: `complete`, `stopped_at_cap`, `needs_decision`
   or `partial`.

Spend is reserved before every job (`storage_spend.py`, table `studio_spend_reservations`).
A reservation counts against the production cap together with spend already charged, and
against `STUDIO_MONTHLY_CAP_USD` across every production in the calendar month (UTC). A
refused reservation stops the shoot before the provider is called; the finished asset
settles the reservation at the actual cost. A failed job releases it only when nothing was
sent or the provider certainly billed nothing; one that was sent and then lost or cancelled
settles at its estimate (V021 records when it was sent). A run that dies is closed the same
way within about 75 seconds (V022, `storage_jobs.py`); its lost clips are filmed again when a
person carries on, also those an xAI order was already open for. Text calls (the
Producer chat, writing, Legal, QC) reserve and settle the same way from the tokens the
provider reports, or at the estimate when the answer to a sent call is lost
(`studio_text_spend.py`), also while the brief is a draft; the benchmark
counts toward the monthly cap alone.
A request that is sent twice with one `Idempotency-Key` reserves once (V028, `idempotency.py`).
`GET /internal/studio/spend?period=YYYY-MM` shows settled, held and remaining spend.

## Render, masters and screening (build-out PR 7)

`services/render-worker` is FFmpeg behind a small API. It runs on `render-net`, a compose
network with no route out, as a non-root user on a read-only file system with a capped
`/tmp`. FFmpeg and ffprobe may open local files only (`-protocol_whitelist file`), every
process has a wall-clock timeout plus CPU and file-size limits, and input names are checked
against a strict pattern. One render runs at a time and a few wait (`RENDER_QUEUE`). FFmpeg
runs in its own process group, which is killed, and its files removed, when the render is
stopped or the caller goes away (`render_worker/work.py`). The orchestrator posts the spec and the input files; the worker
returns the master, its SRT captions and its measurements.

- **The cut** (`studio/edit.py`): one clip per shot in plan order. A selected take wins,
  then the newest clip; a shot without a clip falls back to its storyboard frame as a
  still; a rejected or empty shot is a gap and stops the render unless `allow_gaps`.
- **Masters:** one per distinct shape the brief's platforms need (9:16 and 16:9 for
  TikTok plus YouTube). Clips are scaled to cover and cropped, given silence where they
  have no audio, voice lines land at their shot's start, music is lowered and faded, and
  the mix is measured first and then moved to the platform's loudness target (-14 LUFS for
  social) with one gain, so quiet and loud parts keep their distance. Sound is AAC at 320 kbit/s.
  Dialogue becomes captions, burned in where the platform needs them and kept as SRT. Each
  gets time for its length and may stay up over silent shots; captions faster than 20
  characters a second are named on the screening page.
- **Technical check:** ffprobe and the EBU R128 scanner measure every master; the
  platform spec checks size, frame rate, loudness, captions, an audio track and a true
  peak at or below -1 dBFS. Passing masters move the production to `in_review`.
- **Routes:** `POST/GET /internal/productions/{id}/render`, `GET .../masters`,
  `GET .../assets/{asset_id}/content` and `POST .../review` (`approve` delivers, `changes`
  needs notes and returns the production to `in_production`). The gateway exposes the
  read routes and the review under `/v1/productions`.
- **Screening room:** the console's `/screening` page plays each master and records
  approve or send back with notes.

## Creative QC and the production run (build-out PR 8, Milestone 1)

- **Dailies** (`studio/dailies.py`, `studio_dailies.py`): up to four clips are reviewed at
  once. If any fails, every clip there is, rejected ones too, is joined into a draft (a
  `video` asset with the role `draft`, never a master). The Mix Reviewer and Creative QC look
  at it as a whole and agree on one fix per failed shot. `studio_fix_plan.py` prices what
  carrying on would film.
- **New takes** (`studio/retakes.py`, `studio_takes.py`): Creative QC writes an order on the
  shot (`metadata.retake`: why, what is wrong, what stays, the fix, `change` or `refilm`).
  `change` sends the clip itself to Omni; when that is refused, or the clip came from such a
  change already, the shot is filmed again. When three or more clips fail, and more than
  half, they wait for the client.
- **Flow** (`studio_frames.py`): shots that follow each other in one place are filmed in
  order. Omni gets the last picture of the shot before (`previous_frame`) in place of the
  location picture; Grok and Seedance do not get it.
- **The client's word** (`studio_clip_choice.py`): a note for the whole film
  (`metadata.client_note`), and for each clip keep, change, film new or leave out. Refused
  while a job holds the production.
- **Watching** (`studio_viewing.py`): an agent whose task holds no pictures may answer
  `{"watch": [...]}` with shot ids, `draft` or `film`; it then gets its task again with those
  videos (Gemini) or frames of them.
- **Pilot** (`studio_takes.py`): a film without any clip starts with its first shot alone, and
  its shape is measured before the other shots are ordered.
- **Creative QC** (`studio/qc.py`, `studio_qc.py`): the render worker makes a small
  copy of each clip with its sound and samples pictures of it (`POST /keyframes`). The Creative
  QC role watches it (`studio/watching.py`: eight pictures a second, Gemini only; another model
  gets up to 16 pictures) with the brief, the shot and up to three character and location
  references inline, and says what moves, from where to where. It scores
  brief match, continuity, visual quality and safety from 0 to 10. A shot passes at 6 or
  more everywhere and 8 or more on safety, or 6 or more when the reviewer names no safety
  problem. A failed shot is regenerated once with the
  reviewer's fix in its prompt (`metadata.qc_feedback`); a shot that fails again, or any
  safety problem, becomes a decision for a person. Scores and notes land on the take and
  the shot; the report is `metadata.qc`. If the model is unavailable the shot is marked
  `unreviewed` and does not block.
- **Flow Master** (`studio/flow.py`, `studio_flow.py`, role CONTINUITY): after the script is
  approved it plans how each shot opens, ends and comes in (`metadata.flow` of the shot, sent
  with the clip order). In QC it looks at five pictures from each side of every cut whose two
  clips it has not seen together. Its verdict is `flows`, `trim`, `soften` or `retake`; the
  report is the production's `metadata.flow` and holds only for the two clips it names.
  `flow.smooth` puts trims and joins into the draft and the film before the client's own
  timeline. A `retake` joins the orders of the reviewers, and a clip that passed by itself waits
  for a person. A look that fails is recorded and stops nothing.
- **The production run:** `POST /internal/productions/{id}/produce` takes a locked brief
  through shoot, QC with redos and render, and stops at `in_review` or when it needs a
  decision; `GET` on the same path reports where it stands. `POST .../stop` starts nothing new,
  waits for what was sent and keeps it; `/produce` then makes only what is missing. A picture
  that waited for its review or its redo when the run stopped is picked up there. `POST .../qc` runs QC alone.
- **Benchmark** (`studio/benchmark.py`, `studio_benchmark.py`, V017): five fixed test
  briefs (narrative, explainer, ad, music video, faceless) are written, reviewed by Legal
  and scored from 0 to 100 on runtime fit, shot lengths, hook, dialogue pace, cast, editor
  approval, rights and drafts needed. `POST /internal/studio/benchmark` stores each run and
  compares it with the last; `GET` lists runs. No media is generated.

## Provenance and AI labels (build-out PR 8b)

- **Every generated asset** keeps `metadata.provenance`: AI-generated flag, provider,
  model, the provider terms URL and the date the studio last checked them, and a SHA-256
  of the final prompt (`studio/provenance.py`).
- **Every master** gets a provenance manifest (`thestudio.provenance.v1`): its
  ingredients (clips, frames, voice, music, character and location references) with
  provider, model, terms and digests, the master's own SHA-256, and the platform's
  AI-disclosure step. The manifest is stored next to the master and served at
  `GET /internal/productions/{id}/masters/{asset_id}/provenance` (gateway
  `/v1/productions/...`). The render worker writes `ai_generated=true`, the manifest digest
  and an AI-generated comment into the MP4's metadata; the technical check reads them back.
- **Approval needs it:** a production cannot be approved unless the newest master of each
  platform carries its manifest, the AI flag, the embedded tag and a disclosure step. The
  Screening page shows the label to set at upload (TikTok "AI-generated content", YouTube
  "AI use", Meta "AI info") and links the manifest.
- **Signed C2PA Content Credentials:** when `deploy/c2pa` holds `chain.pem` and `key.pem`
  (mounted read-only at `/run/c2pa`), the render worker signs each master with c2pa-python
  after FFmpeg (`render_worker/c2pa_sign.py`). The signed claim says the media was made by
  generative AI (IPTC `trainedAlgorithmicMedia`) and carries the production, the platform,
  the providers and the provenance-manifest digest. The worker reads the file back, and
  the master record keeps `c2pa_signed`, the validation state and whether the signer is
  trusted. The installed app makes a signer of its own on first start
  (`c2pa` in its user data folder). A signing failure blocks approval; no certificate leaves the master unsigned.
  `python scripts/make_c2pa_cert.py` makes a local signer: verifiers show files signed
  with it as valid but from an untrusted signer. Public trust needs a certificate from a CA
  on the C2PA trust list, in the same two files. No timestamp authority is used, because
  the worker has no network. Google's own SynthID watermark stays in Gemini-generated
  pictures and video.

## Studio console (build-out PR 9)

- **Productions** (`/productions`): the list of productions with their status and spend,
  this month's studio spend against `STUDIO_MONTHLY_CAP_USD`, and a box to start a new one.
- **Production detail** (`/productions/detail?id=`): the Producer chat with its open
  questions and what the brief still lacks; the brief; the rights check and an optional
  sign-off note; locking the brief with a spend cap; writing the script and storyboard;
  the shot board (scene, description, length, status, Creative QC verdict and score);
  approving the estimate; starting the run ("Start filming") and watching its progress every
  five seconds; a cost meter (estimate, cap, spent); and the asset library.
- **Screening** gains a shot timeline under the player: a click on a shot seeks the cut.
- **Settings** shows the media provider, its models, estimate rates, commercial-use terms
  and the month's spend.
- The console's gateway proxy adds the operator's vault keys to the model-backed steps
  only (Producer, rights check, script, run, benchmark); the orchestrator uses them for that
  call and never stores them. The QC, production-run and benchmark routes now set the
  caller's keys for their model calls too.
- New gateway routes: `POST /v1/productions`, `POST /v1/productions/{id}/producer`,
  `/rights-review`, `/lock-brief`, `/script`, `/approve-estimate`, `/produce`,
  `GET /v1/productions/{id}/produce`, `GET /v1/productions/{id}/assets`,
  `GET /v1/studio/spend`, `GET /v1/studio/providers` and `GET/POST /v1/studio/benchmark`.
  Model-backed steps wait up to `GATEWAY_STUDIO_TIMEOUT_SECONDS` (default 600).

## Studio-only platform (build-out PR 10)

PR 10 removes the software factory in three slices.

- **10a, console.** The software pages (Chat, Missions, Builder, Repo Import, Projects,
  LogicNodes, Performance) and their local API routes are gone; Home is the studio overview.
- **10b, pipeline and services.** Removed the mission intake stream, Mission Flow v2 and
  its lifecycle engine, LangGraph, the code-generation prompts and generators, runtime QC,
  the sandbox runner and its language images, the dependency provisioner, the
  equivalence and contract oracles, the brownfield benchmark, and the `pod-worker`,
  `audit-worker` and `agent-runtime` services with the full-dedicated-agents compose file.
  The gateway no longer serves `/v1/missions`, `/v1/builder/preview`, LogicNodes, pod
  assignments or projects. Nothing in the stack mounts the Docker socket any more. The
  orchestrator keeps Redis, Postgres, the protocol bus (rho lane), the productions API, the
  roster and heartbeats.
- **10c, operations on productions.** Heartbeats, the Agents page, alerts and the
  operations feed read productions through `studio/workload.py`: a production keeps the
  roles of its current stage busy until it waits on the operator (a shoot decision or a
  screening). The mission storage modules are gone (their tables stay, unused), and the
  weekly qualification run keeps only the operator auth matrix.
- **10d, studio-only roster.** The 43 factory agents, the `STUDIO_MODE` flag and the
  software personas left the registry; per-role keys and vault slots use `STUDIO-*` ids.
- **10e, one vector store.** Milvus is gone (Qdrant followed later: nothing used it), about fifty
  dead factory settings and env vars were removed, the mission alerts became production
  alerts (`studio_production_*` metrics, `ProductionStalled`, `ProductionCancellationsHigh`)
  and AGENTS.md was rewritten for the studio. This completes Milestone 2 (studio-only).

## Multi-model routing (build-out PR 11)

- **Second video model.** `studio/providers/xai.py` adds xAI Grok Imagine
  (`grok-imagine-video-1.5`, clips of 1 to 15 s, up to three reference images). It is
  registered next to Gemini when a key arrives in the vault (`xai_api_key`, console slot
  `XAI-API-KEY`) or in `XAI_API_KEY`. The registry now holds several providers per kind;
  the first is the default and a request can name another.
- **Third video model.** `studio/providers/seedance.py` adds ByteDance Seedance 2.6 through
  BytePlus ModelArk (vault `seedance_api_key`, console slot `SEEDANCE-API-KEY`, or
  `SEEDANCE_API_KEY`): clips of 4 to 15 s in 720p, up to nine reference images without real
  faces, billed by tokens (about $0.25 for a second). It takes Grok Imagine's shots while there
  is no xAI key, and `STUDIO_VIDEO_ROUTES` can name it. BytePlus wants a balance above $30 for
  this model. Only mocked calls have been made, and its terms have not been read yet.
- **Routing.** `studio/routing.py` sends each shot to a model by type: dialogue to Gemini
  (Omni generates the speech), clips over 8 s, visual effects and animation to Grok Imagine,
  photoreal and stylized to Gemini. `STUDIO_VIDEO_ROUTES` overrides the table, and a
  missing provider falls back to the default. Visual-effects shots (the writer marks them
  `"vfx": true`) belong to the VFX Specialist, who comes online in this PR, so every role in
  the roster is now online.
- **Comparing models.** With `STUDIO_COMPARE_TAKES` (or a production's
  `metadata.compare_models`) set to `sample` (first shot of each scene) or `all`, a shot also
  gets a take from the other model. Creative QC scores both, records the winner on the shot
  (`model_comparison`) and reports wins per model and shot type (`model_wins`). The cut uses
  the winner unless you selected a take; a redo stays on the winning model. A model that
  fails every attempt on a shot hands it to the other model.
- **Terms (PR 11).** xAI's enterprise API terms (updated 2026-10-27) give the customer ownership of
  outputs and forbid presenting them as human-made, which the AI labels already cover.

## Episodes (build-out PR 12)

PR 12 lands in two slices. 12a makes the episode itself:

- **Chapters.** A brief on the Episode or Feature tier (or 3 minutes and up) is outlined
  into chapters of about 2.5 minutes, then each chapter is written as scenes and shots with
  episode-unique ids (`c01-sc01-sh01`). The Script Editor reviews the whole episode.
- **Markers.** The cut's chapters (consecutive shots of one chapter) are merged to YouTube's
  rules (three or more, the first at 0:00, each 10 s or longer), embedded in every full
  master and listed as description lines in the render report.
- **Cutdowns.** Two vertical cutdowns of up to 60 s: a teaser from the opening, and the
  best-scored shots in story order. Each is its own 9:16 master with captions, provenance
  and the AI label, so approval checks them too.
- **Thumbnail.** Generated from the best-scored shot with its references, 16:9, no text in
  the image; falls back to that shot's storyboard frame.

12b adds the media storage policy and the story and style bible:

- **Size limits.** Each media kind has a size limit (image 25 MB, video 512 MB, master
  4 GB and so on), checked before a file is stored. `STUDIO_STORAGE_POLICY_JSON` changes them.
  A mistake in it is shown in Settings and stops cleanups, so a typo cannot delete media.
- **Cleanup.** Losing takes, superseded masters, captions, voice lines, music beds and
  thumbnails wait out a retention window (14 days) while a production is live, then a
  cleanup may delete them; a delivered or cancelled production can be cleaned at once.
  References, storyboards, the cut's takes and the newest master of each shape always
  stay. The cleanup is a preview unless asked otherwise, because deleting media cannot be undone.
  Only films that are finished can be cleaned on a timer, a chosen number of days after
  delivery, and only after a person has switched that on in Settings. Purged rows stay, with a `purged://` uri.
- **Bible.** The story and style bible gathers the characters, places, look, tone, chapters
  and content rules with each subject's reference images.
- **Series.** Episodes that name the same `series` reuse each other's references for a
  recurring character or place instead of generating new ones. Reference search is a text
  search over names and the prompts the references were made from, not a visual search.

## Features (build-out PR 13)

- **Hierarchy.** A feature (30 minutes and up) is outlined as three to five acts, each split
  into sequences of a few minutes. Each sequence is written on its own as scenes and shots
  (ids like `a2-q03-sc01-sh01`), so no model call holds more than a few minutes of story.
  Sequences are the chapters viewers jump to; scenes carry their act.
- **Act by act.** The render makes a master for each act as well as the full film. Each act
  is screened on its own: approve it, or send the film back with notes on that act. The film
  is approved only after every act's newest master has been approved.
- **Trailer.** Up to two minutes, cut from the best-scored shots of every act but the last,
  each shot at most four seconds, in story order.
- **Long renders.** Masters render as staged jobs: each input is uploaded to the render
  worker on its own and the master comes back as a file, so a full film is limited by the
  job volume (40 GB of inputs, 20 GB of output by default), not by one request.

## Sound pass (after PR 13)

After Creative QC the Sound Effects role watches every clip in the cut
(`studio/spotting.py`): the video with its sound at eight pictures a second
(`studio/watching.py`) when a Gemini model runs the role, else up to 16 pictures. It names a background and up to four single sounds with the
second at which each starts, only where the clip lacks them; the shot's `sound_notes` go
first. ElevenLabs makes each one by itself, lower under dialogue. The answer is kept in the
shot's `sound_spotting`, so nothing is watched or bought twice. Seconds count from the start of
the clip, and `edit.render_spec` turns them into film time, so a trim keeps a sound on its
picture. A shot that can't be watched gets one cue from its description. Films of more than
60 shots get fewer single sounds per shot, because each is an input of the render.

An original instrumental score (Lyria) is added when the production has none; the shots'
`music_notes` go into its order. The render repeats a score that is shorter than the cut. Sound never
stops a production: without an ElevenLabs key the effects are skipped and the report says so.

## The crew at work (after PR 13)

Seven roles had instructions but no job. They now work on every production:

- **Creative plan.** `POST .../script` first makes a plan (`studio_direction.py`): the
  Director's vision, beats and pacing; the Production Designer's style guide (palette,
  lighting, camera, texture, a look per character and place); the Audience Analyst's advice;
  and, for narrated types, the Researcher's facts, searched on the web when Gemini runs the
  role. Legal checks the plan, and a flagged plan is set aside. It is kept in
  `metadata.direction` and reused until the brief changes. Episodes of one series share a
  style guide. The locked brief itself is never changed: `direction.directed_brief` makes a
  copy with the look, which the storyboard, references, shots, QC and thumbnail use.
- **Fact check.** The Researcher checks every draft of a narrated script. A claim found to be
  wrong sends it back to the Head Writer; the last check is kept with the script.
- **Voices.** Each character's voice from the brief goes into the prompts of its dialogue
  shots.
- **Art review.** The Art Reviewer looks at each new reference image before any video is paid
  for. A rejected one is made again once with the reviewer's fix. After a second rejection
  the run stops with no video made: continuing accepts the image, and `redo_references` on
  `POST .../produce` makes a new one. An image no model can look at (and every dry-run
  placeholder) is used unreviewed.
- **Missing references.** A reference image that fails is tried again. If it still can't be
  made, is refused, or can't be read from storage, the run stops with no video made.
  Continuing tries again, `redo_references` replaces an image that was lost, and
  `film_without` films without it. That choice is kept (`metadata.filmed_without`) until the
  reference is made again.
- **Final review.** After the render, the Mix Reviewer scores frames and, on Gemini, the
  sound of the first master, and the Director judges the cut against the plan. The notes
  (`metadata.final_review`) are advice in the screening room; they never block a cut.
- **Color.** The render worker evens out small color differences between clips of one scene
  and place (`render_worker/color.py`). Effects shots, stills and shots that differ a lot
  are left alone. `STUDIO_COLOR_MATCH=0` turns it off.

Still not separate jobs: the five roles covered by the Head Writer or Creative QC, and a
Songwriter for music videos, which is not on the roster yet.

## What a person changes by hand

- **Before filming.** `studio_plan.py` and `studio/board.py` hold the storyboard with a picture
  per shot; `edit-shot` changes one shot after a rights check of its new words and prices the
  film again. The script is rewritten from a person's notes.
- **The comic.** `studio/comic.py` and `studio_comic.py`: the Storyboard Artist plans each shot as
  3 to 12 panels with notes on voices, sound, music and background. They are kept in the shot's
  metadata (`comic.KEYS`), drawn on pages of up to four panels (`storyboard/generate` with
  `comic`), and go into the clip's order and the Creative QC prompt. The model's notes never
  replace a person's. A new description empties the panels.
- **Own pictures and earlier films.** `studio_own_pictures.py` keeps a person's picture as the
  reference of a character, place, product or look. Legal's model looks at it first
  (`studio/own_pictures.py`), and without an answer nothing is stored: it fails closed. `cast`
  uses a character or place of an earlier film again; `studio/looks.py` has the ready-made
  looks. A look is stored as `own_look` and goes first in every prompt.
- **The cut.** `studio/timeline.py` lays a person's order, trims, takes, transitions and music
  level over the studio's own cut. A shot that was filmed or changed since then plays as the
  studio cut it. `studio_editor_export.py` writes the same cut as a Final Cut Pro 7 XML, the
  format that both Premiere Pro and DaVinci Resolve import. Neither has opened one yet.
- **Repair.** `studio_repair.py` has Gemini Omni change a clip of up to 10 seconds. It costs
  what filming its seconds costs. The new clip is a take of its own and is not reviewed by the
  crew, so the person should watch it. Google does not change uploaded clips in the EEA,
  Switzerland and the UK.
- **Other languages.** `studio_translate.py` translates the spoken lines, keeps them, and stores
  an SRT file per language. With a dub the narrator speaks them in masters of their own
  (`metadata.language`). Dialogue inside clips is not dubbed. A script the render worker's font
  lacks (Hindi, Korean, Japanese, Chinese) is never drawn into the picture.
- **What to publish it with.** `studio_publishing.py` has the Audience Analyst, with web search on,
  suggest titles, and a description with hashtags for each platform of the film's shape.
  `studio/publishing.py` holds each platform's limits and cuts every answer to them. Legal's
  findings are shown beside them (`metadata.publishing.legal`) and block nothing, because a
  person posts by hand.
- **Which render.** Every master carries `metadata.revision`, one more with each render; a dub
  has the number of the cut it was made from.

## Who approved what

Every decision about money, films, keys and backups adds one entry to an activity log that only
grows (V025, `storage_audit.py`), saved together with the decision. It names the key, not the
person. **Activity log** in the console lists, checks and exports it; see
[STORAGE_LAYER.md](STORAGE_LAYER.md#storage_auditpy).

## Lists, trash and export

The console finds and counts all productions, not only the newest 50. Deleting one puts it in
the trash for `STUDIO_TRASH_DAYS` (30); after that its rows and files go for good, while the
spend record and the activity log stay. A production can be exported as one zip. What is stored
where, and what each provider gets, is written once, in
`apps/mission-control/app/lib/data-care.json`; Settings, the setup wizard and a test read it from
there. See [STORAGE_LAYER.md](STORAGE_LAYER.md#studio_deletionpy).

## What carried over unchanged

The API gateway and auth, the six-lane protocol bus (only the Rho lane carries traffic now),
the agent audit tables, the encrypted vault, cost tracking, observability, the desktop app and the console
shell are kept from theFactory v2.3.0.

## Branding and isolation from theFactory

- Console: **theStudio Console** (was theFactory Mission Control). Desktop app id
  `com.thestudio.console`, so installing it never replaces a theFactory install.
- Docker: the base compose file sets `name: thestudio`, and the desktop app uses the
  `thestudio-app` project, so the two stacks never share containers or volumes. The app
  network has no fixed name (it becomes `thestudio_hgr-network`), so it never joins
  theFactory's `hgr-network` either.
- Published service images are `ghcr.io/<owner>/thestudio-*`.
- theStudio has its own host ports (console 3200, gateway 8200, orchestrator 8201, MCP 8202, dashboard 8280, and every data service shifted by 100), so both stacks can run on one machine.

## Conversion order (done)

All steps but the optional eighth were completed between PR #56 and build-out PR 13 (#100), 2026-12-20.

1. **Foundation.** Rebrand, isolation from theFactory, and the studio domain layer with tests.
2. **Pipeline swap.** Replace the intake, delegation and build phase handlers with the brief, the roster and shot planning; load `STUDIO_ROSTER` as the live registry.
3. **Strip.** Remove the language extractors in `services/pod-worker`, the language sandbox images, code benchmarks, SBOM and patch exports, and language docs once nothing references them.
4. **First video, end to end.** One video provider, one voice provider, FFmpeg assembly in the render container, 9:16 and 16:9 masters with captions.
5. **Studio console pages.** Storyboard and shot board, a video player with timeline, the screening room and a cost meter.
6. **Quality and consistency.** Character references, the continuity reviewer, creative QC scoring, and routing across several video models.
7. **Episodes, then features.** Chapters and cutdowns for episodes; a nested act, sequence, scene and shot hierarchy for features.
8. **Distribution (optional).** Direct upload to YouTube, TikTok and Facebook.
