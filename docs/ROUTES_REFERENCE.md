# API Routes Reference

Document number: TS-3.03
Document version: 2.18
Last updated: 2026-12-29
Status: Canonical
Audience: Developers and integrators

Every HTTP route theStudio serves, generated from the route code and checked against
[`openapi/api-gateway.v1.json`](openapi/api-gateway.v1.json) and
[`openapi/orchestrator.v1.json`](openapi/orchestrator.v1.json). Request and response
schemas are in those files. How to call the API: [API_INTEGRATION_GUIDE.md](API_INTEGRATION_GUIDE.md).

## Auth

| Where | Rule |
|---|---|
| Gateway `GET` routes | Operator read access: an API key with the `read` role (`AUTH_MODE=api_key`), or a bearer token in `hybrid` / `oidc` mode |
| Gateway `POST` routes | Mutation access: the `mutate` role |
| Gateway `/v1/maintenance/*` | Admin key |
| Orchestrator `internal` | `INTERNAL_SERVICE_API_KEY` (from the gateway, the console or another service) |
| Orchestrator `mutation` | A key with the `mutate` role in `ORCHESTRATOR_API_KEYS` |
| Orchestrator `maintenance` | `INTERNAL_SERVICE_API_KEY` (the gateway asks for an admin first) or the admin key. The per-role keys don't pass |
| Orchestrator `admin` | The admin key |
| Health and metrics | Open |

Every route is asked with every kind of key in `tests/security/test_route_access.py`; a new
route needs a line in its table. Requests over 2 MB get a 413.

Studio `POST` bodies that call models accept a `vault` object with provider keys for that
request only (`gemini_api_key`, `xai_api_key`, `elevenlabs_api_key`, ...). They are never stored.

## Gateway (`:8200`)

Public routes. Each forwards to the orchestrator route with the same path under `/internal`
unless noted.

Answers are described in `shared_runtime/api_models/`, errors in [ERROR_CODES.md](ERROR_CODES.md).

A 503 from the orchestrator (a store is away, no render worker, no key) is passed on with its
reason and `Retry-After`.

| Method | Path | What it does |
|---|---|---|
| `GET` | `/` | Service index. |
| `GET` | `/health` | Gateway health. |
| `GET` | `/metrics` | Prometheus metrics. |
| `GET` | `/readyz` | Gateway readiness: the orchestrator, its database and Redis answer. |
| `GET` | `/v1/audit` | The activity log, newest first: `production_id`, `action`, `limit` (200 at most) and `before` (the last answer's `next_before`). |
| `GET` | `/v1/audit/export` | The whole log as a signed file; `scripts/verify_audit_export.py` checks it. |
| `POST` | `/v1/audit/key-changes` | The console calls this before it changes a saved key, and again after (mutate role). Never send the key. |
| `GET` | `/v1/audit/verify` | Whether the log is whole and unchanged: `verified`, `not_verified` with the problems, or `empty`. |
| `GET` | `/v1/maintenance/backups` | List the backups and the last backup or restore (admin key). |
| `POST` | `/v1/maintenance/backup` | Start a backup of the database and all media (admin key). |
| `POST` | `/v1/maintenance/prune-audit` | Delete old event records (heartbeats and runtime events) past the retention time (admin key). Never touches the activity log. |
| `POST` | `/v1/maintenance/restore` | Start restoring a backup by name (admin key). |
| `POST` | `/v1/maintenance/restore-test` | Start a test of the newest backup in a database of its own (admin key). |
| `GET` | `/v1/maintenance/upkeep` | What the studio does by itself: when each task last worked, what failed and when it runs next (admin key). |
| `GET` | `/v1/maintenance/media-cleanup` | The files a clean-up of finished films would delete now, with `days` after delivery (admin key). |
| `POST` | `/v1/maintenance/media-cleanup` | Switch the clean-up of finished films on or off (admin key). |
| `POST` | `/v1/maintenance/diagnostics` | A support report without secrets or anything a person typed, as JSON (admin key). |
| `GET` | `/v1/operations/agent-events` | Recent agent action events. |
| `GET` | `/v1/operations/agent-integrations` | Each role's model routing, provider and model counts. |
| `GET` | `/v1/operations/agents` | The 38 roles with state, workload, model tier and heartbeat. |
| `GET` | `/v1/operations/alerts` | Alerts: productions that need a person and system health. |
| `POST` | `/v1/operations/alerts/{alert_id}/state` | Persist an operator's acknowledge/resolve action on a synthetic alert. |
| `GET` | `/v1/operations/events` | Studio events, newest first; `cursor` (the last answer's `next_cursor`) gets older ones. |
| `GET` | `/v1/operations/health` | What the Health page shows: services, disk, backups, work, spending near a cap and errors, each with a state and what to do. Answers while the orchestrator is away. |
| `GET` | `/v1/operations/settings` | Settings that are not used as they were written, and the temporary switches. |
| `GET` | `/v1/operations/summary` | Counts and health for Home. |
| `GET` | `/v1/productions` | List productions, newest first: `status` (one or several with commas), `q` (title or idea), `trash`, `summary` (short entries for a list), `limit` and `cursor` (the last answer's `next_cursor`). `total` counts all that match. |
| `POST` | `/v1/productions` | Create a production (title, tier, optional brief and runtime). |
| `GET` | `/v1/productions/{production_id}` | One production with brief, estimate, cap, spend and status; `running_job` (what is running, its step, and whether it was asked to stop), `interrupted_run` (when, where and why the last run broke off) and `stopped_run` (when, where and by whom it was stopped, and how many sent jobs were out). |
| `DELETE` | `/v1/productions/{production_id}` | Put a production in the trash. 409, with the reason, while the studio works on it. |
| `POST` | `/v1/productions/{production_id}/restore` | Take a production out of the trash, as it was. |
| `POST` | `/v1/productions/{production_id}/delete-for-good` | Remove a production in the trash, and its files, at once. |
| `GET` | `/v1/productions/{production_id}/export` | The films, captions, script, records, provenance and costs as one zip with checksums, made while it is sent. |
| `GET` | `/v1/productions/{production_id}/acts` | Each act's newest master, the decision on it, and the trailer. |
| `POST` | `/v1/productions/{production_id}/acts/{act}/review` | Screen one act: approve it, or send the film back with notes on that act. |
| `POST` | `/v1/productions/{production_id}/apply-changes` | Make the agreed changes, inside the approved cap, and run the studio to a new cut. |
| `POST` | `/v1/productions/{production_id}/approve-estimate` | Approve a higher cap after the shot-list estimate, or a shoot in progress, hit it. |
| `GET` | `/v1/productions/{production_id}/assets` | Assets of a production, newest first (filter by kind; `limit` up to 1000, default 200; `cursor` for the next page; `total`). |
| `GET` | `/v1/productions/{production_id}/assets/{asset_id}/content` | The stored bytes of one asset, for the player. |
| `GET` | `/v1/productions/{production_id}/bible` | The production's story and style bible, with each subject's reference images. |
| `GET` | `/v1/productions/{production_id}/changes` | The notes still open, the plan that waits for an answer and what is left to spend. |
| `POST` | `/v1/productions/{production_id}/changes` | Turn the open screening notes into a priced plan. Nothing is changed or generated yet. |
| `GET` | `/v1/productions/{production_id}/status-sheet` | The status sheet the crew reads before each job: decided, done, open, next. |
| `POST` | `/v1/productions/{production_id}/stop` | Start nothing new; what was already sent is still kept. ``now: true`` gives up on that too: it is lost and counts at its estimate. 409 when nothing runs. |
| `GET` | `/v1/productions/{production_id}/creative-record` | What a person decided about this film, in order, with dates and their own words. |
| `POST` | `/v1/productions/{production_id}/cleanup` | Preview, or with ``dry_run: false`` delete, media the production no longer uses. 409, with the reason, while `STUDIO_STORAGE_POLICY_JSON` has a mistake. |
| `POST` | `/v1/productions/{production_id}/draft` | Join the clips there are, rejected ones too, into one video to watch. Costs nothing. |
| `POST` | `/v1/productions/{production_id}/film-note` | Keep the client's note for every clip that is filmed or reviewed from now on. |
| `POST` | `/v1/productions/{production_id}/fix-plan` | What carrying on films, why, and what it costs. Changes and pays nothing. |
| `POST` | `/v1/productions/{production_id}/cast` | Use a character or place of an earlier film, with its picture and voice. Free. |
| `POST` | `/v1/productions/{production_id}/edit-shot` | Change one shot before the filming: Legal reads it and the film is priced again. |
| `GET` | `/v1/productions/{production_id}/export/editors` | The cut as a timeline for Premiere Pro and DaVinci Resolve, with all its files. |
| `POST` | `/v1/productions/{production_id}/language` | Subtitles in another language and, if asked, the film with its narrator speaking it. |
| `POST` | `/v1/productions/{production_id}/look` | Follow a ready-made look from the next picture on. It costs nothing. |
| `POST` | `/v1/productions/{production_id}/own-picture` | Take a person's own picture as a reference, once Legal has looked at it. |
| `POST` | `/v1/productions/{production_id}/publishing` | Suggest titles, descriptions and hashtags for a finished film. Nothing is posted. |
| `POST` | `/v1/productions/{production_id}/repair-shot` | Change one thing in a shot's clip. Paid like filming its seconds; the clip before stays. |
| `POST` | `/v1/productions/{production_id}/series` | Make the film an episode of a series, or start one. Only while it is a draft. |
| `POST` | `/v1/productions/{production_id}/shots/{shot_id}/choice` | Accept a clip, order a change or a new take, or leave the shot out. Pays nothing. |
| `POST` | `/v1/productions/{production_id}/storyboard/generate` | Draw the storyboard: with `comic`, each shot as pages of up to four panels; without it, one picture for each shot that has none yet. Paid. |
| `GET` | `/v1/productions/{production_id}/timeline` | The shots of the cut in order, with their takes and trims, and the music's level. |
| `POST` | `/v1/productions/{production_id}/timeline` | Save the timeline and cut the film that way. Nothing is filmed, so it costs nothing. |
| `GET` | `/v1/studio/looks` | The ready-made looks, lenses and camera moves. |
| `POST` | `/v1/productions/{production_id}/lock-brief` | Lock the brief with its estimate and cap; refuses with the open brief and rights issues. |
| `GET` | `/v1/productions/{production_id}/masters` | Rendered masters, newest first, with their technical check and the review history. |
| `GET` | `/v1/productions/{production_id}/masters/{asset_id}/provenance` | A master's provenance manifest: ingredients, digests, AI label and disclosure step. |
| `GET` | `/v1/productions/{production_id}/produce` | Where the studio's run stands: the last pipeline, QC and render reports. |
| `POST` | `/v1/productions/{production_id}/produce` | Run the studio on a locked brief: shoot, QC with redos, render. Stops for decisions. |
| `POST` | `/v1/productions/{production_id}/producer` | One turn of the Producer chat. Updates the draft brief and returns what is open. |
| `POST` | `/v1/productions/{production_id}/review` | Screening: approve the cut (delivered) or send it back with notes. |
| `POST` | `/v1/productions/{production_id}/rights-review` | Legal and Clearances reviews the current brief; the verdict binds to its digest. |
| `POST` | `/v1/productions/{production_id}/script` | The Story department writes and reviews the script for a locked brief. |
| `GET` | `/v1/stream/state` | Server-sent events: heartbeats and studio events from the Redis state stream. |
| `GET` | `/v1/studio/benchmark` | Recent benchmark runs, newest first. |
| `POST` | `/v1/studio/benchmark` | Write and score the fixed test briefs, store the run, compare with the last one. |
| `POST` | `/v1/studio/benchmark/stop` | Stop the benchmark that runs. 409 when none does. |
| `GET` | `/v1/studio/providers` | The configured media provider, its models, prices, commercial-use terms and the media storage policy with any mistakes in it. |
| `GET` | `/v1/studio/references` | Search earlier character and location references by name and description. |
| `GET` | `/v1/studio/spend` | This month's settled and reserved generation spend against the monthly cap. |

Model-backed steps (Producer, rights review, script, benchmark) wait up to
`GATEWAY_STUDIO_TIMEOUT_SECONDS` (default 600). Asset content streams with
`GATEWAY_MEDIA_TIMEOUT_SECONDS` (default 120).

With `Prefer: respond-async` the Producer, rights review, script, change plan and benchmark answer
202 at once, and `running_job` and then `step_problem` on the production say how it goes. Every
`POST`, `PATCH` and `DELETE` takes an `Idempotency-Key`. Both are explained in
[API_INTEGRATION_GUIDE.md](API_INTEGRATION_GUIDE.md#repeating-a-request-safely).

## Orchestrator (`:8201`)

Route modules: `routes/productions/` (the studio), `routes/operations.py` (console
operations), `routes/internal.py` (heartbeats, maintenance, prompt registry) and `routes/probes.py`
(health). Routes without a gateway twin (`/generate`, `/shoot`, `/qc`, `/render`,
`/storyboard/generate`, `/shot-plan`, `/estimate`, takes) are step-by-step controls for
tools, tests and debugging; the console uses the gateway routes, and **Start filming** runs the
whole chain through `/produce`.

| Method | Path | Module | Auth | What it does |
|---|---|---|---|---|
| `GET` | `/health` | `routes/probes.py` | open | Full health report: each data store, heartbeats, provider preflight. |
| `POST` | `/internal/agents/heartbeat` | `internal.py` | internal | Record a role heartbeat. |
| `GET` | `/internal/audit` | `audit.py` | internal | The activity log, newest first. |
| `GET` | `/internal/audit/export` | `audit.py` | internal | The whole log as a signed file. |
| `POST` | `/internal/audit/key-changes` | `audit.py` | mutation | Note a change to a saved key, before and after it. |
| `GET` | `/internal/audit/verify` | `audit.py` | internal | Whether the log is whole and unchanged. |
| `GET` | `/internal/broker/provider-health` | `internal.py` | internal | Text model provider health and circuit state. |
| `GET` | `/internal/maintenance/backups` | `internal.py` | maintenance | List the backups and the last job. |
| `POST` | `/internal/maintenance/backup` | `internal.py` | maintenance | Start a backup of the database and all media. |
| `POST` | `/internal/maintenance/restore` | `internal.py` | maintenance | Start restoring a backup. |
| `POST` | `/internal/maintenance/restore-test` | `internal.py` | maintenance | Start a test of the newest backup. |
| `GET` | `/internal/maintenance/upkeep` | `internal.py` | maintenance | State of the scheduled upkeep. |
| `GET` | `/internal/maintenance/media-cleanup` | `internal.py` | maintenance | What a clean-up of finished films would delete now. |
| `POST` | `/internal/maintenance/media-cleanup` | `internal.py` | maintenance | Switch the clean-up of finished films on or off. |
| `POST` | `/internal/maintenance/diagnostics` | `internal.py` | maintenance | A support report without secrets. |
| `GET` | `/internal/operations/agent-events` | `operations.py` | internal | Recent agent action events. |
| `GET` | `/internal/operations/agent-integrations` | `operations.py` | internal | Each role's model routing, provider and model counts. |
| `GET` | `/internal/operations/agents` | `operations.py` | internal | The 38 roles with state, workload, model tier and heartbeat. |
| `GET` | `/internal/operations/alerts` | `operations.py` | internal | Alerts: productions that need a person and system health. |
| `POST` | `/internal/operations/alerts/{alert_id}/state` | `operations.py` | mutation | Persist an operator's acknowledge/resolve action on a synthetic alert. |
| `GET` | `/internal/operations/events` | `operations.py` | internal | Recent studio events for the console feed. |
| `GET` | `/internal/operations/health` | `operations.py` | internal | The orchestrator's share of the Health page. |
| `GET` | `/internal/operations/settings` | `operations.py` | internal | Settings that are not used as they were written, and the temporary switches. |
| `GET` | `/internal/operations/summary` | `operations.py` | internal | Counts and health for Home. |
| `GET` | `/internal/productions` | `productions/records.py` | internal | List productions (`status`, `q`, `trash`, `summary`, `limit`, `cursor`; `total` counts all that match). |
| `POST` | `/internal/productions` | `productions/records.py` | mutation | Create a production (title, tier, optional brief and runtime). |
| `GET` | `/internal/productions/{production_id}` | `productions/records.py` | internal | One production with brief, estimate, cap, spend and status. |
| `PATCH` | `/internal/productions/{production_id}` | `productions/records.py` | mutation | Change title, brief, free metadata, or status (allowed moves only). 409 for `in_review`, `delivered` and any record the studio keeps itself (reviews, approvals, holds, rights results, reports). |
| `POST` | `/internal/productions/{production_id}/trash` | `productions/trash.py` | mutation | Put a production in the trash. 409 while the studio works on it. |
| `POST` | `/internal/productions/{production_id}/restore` | `productions/trash.py` | mutation | Take a production out of the trash, as it was. |
| `POST` | `/internal/productions/{production_id}/delete-for-good` | `productions/trash.py` | mutation | Remove a production that is in the trash. Its files go in the background. |
| `GET` | `/internal/productions/{production_id}/export` | `productions/trash.py` | internal | The whole production as one zip, made while it is sent. |
| `GET` | `/internal/productions/{production_id}/acts` | `productions/screening.py` | internal | Each act's newest master, the decision on it, and the trailer. |
| `POST` | `/internal/productions/{production_id}/acts/{act}/review` | `productions/screening.py` | mutation | Screen one act: approve it, or send the film back with notes on that act. |
| `POST` | `/internal/productions/{production_id}/apply-changes` | `productions/screening.py` | mutation | Make the agreed changes, inside the approved cap, and run the studio to a new cut. |
| `POST` | `/internal/productions/{production_id}/approve-estimate` | `productions/writing.py` | mutation | Approve a higher cap after the shot-list estimate, or a shoot in progress, hit it. |
| `GET` | `/internal/productions/{production_id}/assets` | `productions/records.py` | internal | Assets of a production (filter by kind; `limit`, `cursor`, `total`). |
| `POST` | `/internal/productions/{production_id}/assets` | `productions/records.py` | mutation | Record an asset (tools and tests). 409 for a master, or metadata that says a file passed a check. |
| `GET` | `/internal/productions/{production_id}/assets/{asset_id}/content` | `productions/screening.py` | internal | The stored bytes of one asset, for the player. |
| `GET` | `/internal/productions/{production_id}/bible` | `productions/library.py` | internal | The production's story and style bible, with each subject's reference images. |
| `GET` | `/internal/productions/{production_id}/changes` | `productions/screening.py` | internal | The notes still open, the plan that waits for an answer and what is left to spend. |
| `POST` | `/internal/productions/{production_id}/changes` | `productions/screening.py` | mutation | Turn the open screening notes into a priced plan. Nothing is changed or generated yet. |
| `POST` | `/internal/productions/{production_id}/stop` | `productions/filming.py` | mutation | Stop what runs on a production: nothing new starts, and what was sent is still kept. ``now: true`` ends the waiting too. 409 when nothing runs. |
| `GET` | `/internal/productions/{production_id}/status-sheet` | `productions/library.py` | internal | The status sheet the crew reads before each job: decided, done, open, next. |
| `GET` | `/internal/productions/{production_id}/creative-record` | `productions/library.py` | internal | What a person decided about this film, in order, with dates and their own words. |
| `POST` | `/internal/productions/{production_id}/cleanup` | `productions/library.py` | mutation | Preview, or with ``dry_run: false`` delete, media the production no longer uses. |
| `POST` | `/internal/productions/{production_id}/draft` | `productions/dailies.py` | mutation | Join the clips there are, rejected ones too, into one video to watch. Costs nothing. |
| `GET` | `/internal/productions/{production_id}/estimate` | `productions/briefing.py` | internal | The runtime estimate and, after the script, the shot-list estimate. |
| `POST` | `/internal/productions/{production_id}/film-note` | `productions/dailies.py` | mutation | Keep the client's note for every clip that is filmed or reviewed from now on. |
| `POST` | `/internal/productions/{production_id}/fix-plan` | `productions/dailies.py` | mutation | What carrying on films, why, and what it costs. Changes and pays nothing. |
| `POST` | `/internal/productions/{production_id}/cast` | `productions/casting.py` | mutation | Use a character or place of an earlier film, with its picture and voice. Free. |
| `POST` | `/internal/productions/{production_id}/edit-shot` | `productions/boards.py` | mutation | Change one shot of the script. Legal reads the new words and the film is priced again. |
| `GET` | `/internal/productions/{production_id}/export/editors` | `productions/trash.py` | internal | The cut as a timeline for Premiere Pro and DaVinci Resolve, with all its files. |
| `POST` | `/internal/productions/{production_id}/language` | `productions/languages.py` | mutation | Subtitles in another language and, if asked, the film with its narrator speaking it. |
| `POST` | `/internal/productions/{production_id}/look` | `productions/casting.py` | mutation | Follow a ready-made look from the next picture on. It costs nothing. |
| `POST` | `/internal/productions/{production_id}/own-picture` | `productions/casting.py` | mutation | Take a person's own picture as a reference, once Legal has looked at it. |
| `POST` | `/internal/productions/{production_id}/publishing` | `productions/publishing.py` | mutation | Suggest titles, descriptions and hashtags for a finished film. Nothing is posted. |
| `POST` | `/internal/productions/{production_id}/repair-shot` | `productions/cutting.py` | mutation | Change one thing in a shot's clip. Paid like filming its seconds; the clip before stays. |
| `POST` | `/internal/productions/{production_id}/series` | `productions/casting.py` | mutation | Make the film an episode of a series, or start one. Only while it is a draft. |
| `GET` | `/internal/productions/{production_id}/timeline` | `productions/cutting.py` | internal | The shots of the cut in order, with their takes and trims, and the music's level. |
| `POST` | `/internal/productions/{production_id}/timeline` | `productions/cutting.py` | mutation | Save the timeline and cut the film that way. Nothing is filmed, so it costs nothing. |
| `POST` | `/internal/studio/benchmark/stop` | `productions/library.py` | mutation | Make no more calls for the benchmark. It is not scored. 409 when none runs. |
| `GET` | `/internal/studio/looks` | `productions/casting.py` | internal | The ready-made looks, lenses and camera moves. |
| `POST` | `/internal/productions/{production_id}/generate` | `productions/generation.py` | mutation | Generate one image, clip, voice line or music cue and record it as an asset. |
| `POST` | `/internal/productions/{production_id}/lock-brief` | `productions/briefing.py` | mutation | Lock the brief with its estimate and cap; refuses with the open brief and rights issues. |
| `GET` | `/internal/productions/{production_id}/masters` | `productions/screening.py` | internal | Rendered masters, newest first, with their technical check and the review history. |
| `GET` | `/internal/productions/{production_id}/masters/{asset_id}/provenance` | `productions/screening.py` | internal | A master's provenance manifest: ingredients, digests, AI label and disclosure step. |
| `GET` | `/internal/productions/{production_id}/produce` | `productions/filming.py` | internal | Where the studio's run stands: the last pipeline, QC and render reports. |
| `POST` | `/internal/productions/{production_id}/produce` | `productions/filming.py` | mutation | Run the studio on a locked brief: shoot, QC with redos, render. Stops for decisions. |
| `POST` | `/internal/productions/{production_id}/producer` | `productions/briefing.py` | mutation | One turn of the Producer chat. Updates the draft brief and returns what is open. |
| `POST` | `/internal/productions/{production_id}/qc` | `productions/filming.py` | mutation | Creative QC every shot and regenerate the failures. |
| `GET` | `/internal/productions/{production_id}/render` | `productions/screening.py` | internal | The last render report and whether a render is running now. |
| `POST` | `/internal/productions/{production_id}/render` | `productions/screening.py` | mutation | Cut the shots into one master per shape. Runs in the background unless ``wait``. |
| `POST` | `/internal/productions/{production_id}/review` | `productions/screening.py` | mutation | Screening: approve the cut (delivered) or send it back with notes. |
| `POST` | `/internal/productions/{production_id}/rights-review` | `productions/briefing.py` | mutation | Legal and Clearances reviews the current brief; the verdict binds to its digest. |
| `POST` | `/internal/productions/{production_id}/script` | `productions/writing.py` | mutation | The Story department writes and reviews the script for a locked brief. |
| `GET` | `/internal/productions/{production_id}/shoot` | `productions/filming.py` | internal | The last shoot report and whether a shoot is running now. |
| `POST` | `/internal/productions/{production_id}/shoot` | `productions/filming.py` | mutation | Generate references, then a clip per shot. Runs in the background unless ``wait``. |
| `PUT` | `/internal/productions/{production_id}/shot-plan` | `productions/records.py` | mutation | Replace the scenes and shots (only before generation). |
| `GET` | `/internal/productions/{production_id}/shots/{shot_id}/takes` | `productions/records.py` | internal | Takes of one shot. |
| `POST` | `/internal/productions/{production_id}/shots/{shot_id}/choice` | `productions/dailies.py` | mutation | Accept a clip, order a change or a new take, or leave the shot out. Pays nothing. |
| `POST` | `/internal/productions/{production_id}/shots/{shot_id}/takes` | `productions/records.py` | mutation | Record a take (tools and tests). |
| `POST` | `/internal/productions/{production_id}/storyboard/generate` | `productions/generation.py` | mutation | Draw the storyboard from the approved script: comic pages with `comic`, else one image for each shot. |
| `PATCH` | `/internal/productions/{production_id}/takes/{take_id}` | `productions/records.py` | mutation | Change a take's status (select, reject). |
| `GET` | `/internal/prompt-registry` | `internal.py` | internal | Return all registered versioned prompt assets. |
| `GET` | `/internal/studio/benchmark` | `productions/library.py` | internal | Recent benchmark runs, newest first. |
| `POST` | `/internal/studio/benchmark` | `productions/library.py` | mutation | Write and score the fixed test briefs, store the run, compare with the last one. |
| `GET` | `/internal/studio/providers` | `productions/generation.py` | internal | The configured media provider, its models, prices, commercial-use terms and the media storage policy with any mistakes in it. |
| `GET` | `/internal/studio/references` | `productions/library.py` | internal | Search earlier character and location references by name and description. |
| `GET` | `/internal/studio/spend` | `productions/filming.py` | internal | This month's settled and reserved generation spend against the monthly cap. |
| `GET` | `/livez` | `routes/probes.py` | open | Liveness probe — returns 200 as soon as the process can serve a request. |
| `GET` | `/metrics` | `routes/probes.py` | open | Prometheus metrics. |
| `GET` | `/readyz` | `routes/probes.py` | open | Strict readiness: database, Redis and protocol state. |
| `POST` | `/internal/maintenance/prune-audit` | `operations.py` | maintenance | The gateway's way to the route below. |
| `POST` | `/v1/maintenance/prune-audit` | `operations.py` | admin | Delete audit rows older than the retention window. |

## Who asked

The body fields `created_by`, `locked_by`, `approved_by`, `reviewer` and `requested_by` are
accepted and ignored. Records and the activity log name the key of the request instead, such as
`console key 1a2b3c4d5e6f`. An `X-Request-Id` of plain characters is kept and shown in the logs
and in the entry.

## Errors

Studio routes answer `404` for an unknown production, `409` when a step is refused by the
production's state (brief not lockable, cap reached, a step already running) with a `detail`
that says why, and `422` for invalid bodies. While the orchestrator shuts down, a route that
starts work answers `503`. Codes and shapes: [ERROR_CODES.md](ERROR_CODES.md).
