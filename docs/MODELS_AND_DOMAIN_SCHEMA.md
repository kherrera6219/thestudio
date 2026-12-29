# Domain Models Reference

Document number: TS-3.06
Document version: 2.5
Last updated: 2026-12-29
Status: Canonical
Audience: Developers and maintainers

The records theStudio works with and where each is defined. The studio's own types are
dataclasses and constants in `services/orchestrator/orchestrator/studio/`; API bodies are
Pydantic models in the route modules. `orchestrator/models.py` holds the two bodies below.

## Production brief (`studio/brief.py`)

`ProductionBrief` (dataclass):

| Field | Type | Default | Notes |
|---|---|---|---|
| `title`, `logline`, `synopsis` | str | | |
| `content_type` | str | `narrative` | `narrative`, `explainer`, `faceless_channel`, `ad`, `music_video`, `other` |
| `visual_style` | str | `stylized` | `photoreal`, `stylized`, `animation` |
| `target_runtime_s` | int | 90 | Seconds |
| `tier` | str | `short` | From the runtime unless set; see tiers below |
| `platforms` | list[str] | `tiktok`, `youtube_shorts`, `youtube` | Keys of `PLATFORM_SPECS` |
| `aspect_ratios` | list[str] | from the platforms | |
| `tone`, `audience` | str | | |
| `characters` | list[`Character`] | | `name`, `description`, `voice` |
| `locations`, `deliverables`, `acceptance_criteria`, `out_of_scope` | list[str] | | |
| `content_rules` | list[str] | `DEFAULT_CONTENT_RULES` | Always the three standing rules |
| `budget_cap_usd` | float or None | | |
| `locked` | bool | false | |
| `series` | str | | Episodes of one series share a bible and references |

`normalize_brief(raw)` turns any dict into a valid brief (unknown values fall back to
defaults). The Producer may only change `EDITABLE_BRIEF_FIELDS` (`studio/producer.py`):
title, logline, synopsis, content type, style, runtime, tier, platforms, tone, audience,
characters, locations, acceptance criteria and out of scope.

## Production tiers (`studio/production_tiers.py`)

| Key | Runtime | Notes |
|---|---|---|
| `short` | 15 s to 180 s | Default |
| `episode` | 180 s to 1800 s | Chapters, thumbnail, cutdowns |
| `feature` | 1800 s and up | Acts, act masters, trailer |

## Statuses (`studio/production_records.py`)

| Record | Statuses |
|---|---|
| Production | `draft` → `brief_locked` → `in_production` → `in_review` → `delivered`; `cancelled` from any open status; `brief_locked` → `draft` and `in_review` → `in_production` go back (`PRODUCTION_TRANSITIONS`) |
| Shot | `planned`, `generating`, `generated`, `approved`, `rejected` |
| Take | `queued`, `running`, `succeeded`, `failed`, `rejected`, `selected` |
| Asset kind | `image`, `video`, `voice`, `music`, `sfx`, `caption`, `master` |
| Shot style | `photoreal`, `stylized`, `animation` |

Limits: title 300 characters, text fields 4000, 500 scenes and 5000 shots per production,
ids match `^[A-Za-z0-9._:-]{1,128}$`. `ProductionError` is raised for any rule a step
breaks; the routes answer it with `409`.

## Platform specs (`studio/platform_specs.py`)

`PlatformSpec(key, label, aspect_ratio, width, height, fps, target_lufs, captions_required)`
for `tiktok`, `youtube_shorts`, `instagram_reels`, `facebook_reels` (9:16, 1080×1920),
`youtube`, `facebook` (16:9, 1920×1080) and `film_master` (16:9, 3840×2160, 24 fps,
−24 LUFS, no captions required). `check_master` compares a rendered master with its spec.

## Roster (`studio/roster.py`)

`AgentDefinition` (from `agent_registry.py`) per role: `index`, `agent_id`
(`STUDIO-NN-NAME`), `short_code`, `name`, `tier`, `pod` (the department), `role`,
`category` (`interface`, `executive`, `pod_manager` for a department head, `pod_audit` for a
reviewer, `specialist`, `support`), `specialties` and `runtime_class`. Plus
`STUDIO_MODEL_TIER` (flagship, advanced, economy), `ONLINE_IN_BUILD_PR` and
`SHOT_SPECIALIST_BY_STYLE`.

## Request bodies (`routes/productions/`)

| Model | Used by | Fields |
|---|---|---|
| `ProductionCreate` | `POST /productions` | `title`, `tier`, `brief`, `target_runtime_s`, `metadata` (`project_id`, `mission_id` are unused leftovers) |
| `ProductionPatch` | `PATCH /productions/{id}` | `title`, `status`, `brief`, `target_runtime_s`, `metadata` |
| `ProducerMessage` | `/producer` | `message`, `history` (≤ 40 turns; used only until the production has a saved conversation), `answers` (question id to picked answer, ≤ 20), `vault` |
| `BriefLockRequest` | `/lock-brief` | `cost_cap_usd`, `cost_estimate_usd`, `locked_by`, `rights_override_note` |
| `EstimateApproval` | `/approve-estimate` | `cost_cap_usd`, `approved_by` |
| `RightsReviewRequest` | `/rights-review` | `vault` |
| `ScriptRequest` | `/script` | `notes` (what to change in a rewrite), `vault` |
| `ProduceRequest` | `/produce` | `wait`, `redo_references`, `film_without`, `use_pictures`, `vault` |
| `ShootRequest` | `/shoot` | `max_parallel` (1–8), `wait`, `redo_references`, `film_without`, `use_pictures`, `vault` |
| `GenerateRequest` | `/generate` | `kind`, `prompt`, `duration_s`, `aspect_ratio`, `shot_id`, `role`, `voice`, `resolution`, `vault` |
| `StoryboardRequest` | `/storyboard/generate` | `limit`, `shot_ids`, `redraw`, `comic` (panels instead of one picture), `vault` |
| `ShotEdit` | `/edit-shot` | `shot_id` and any of `description`, `camera`, `dialogue`, `narration`, `duration_s`, `panels`, `voice_notes`, `sound_notes`, `music_notes`, `setting_notes`, `setting_matters`, `clip_notes`; `vault` |
| `OwnPictureRequest` | `/own-picture` | `kind` (`character`, `location`, `product`, `style`), `name`, `picture_base64` (4 MB at most), `rights_confirmed`, `vault` |
| `CastRequest`, `SeriesRequest`, `LookRequest` | `/cast`, `/series`, `/look` | `asset_id` and `name`; `series`; `look_id` |
| `FixPlanRequest` | `/fix-plan` | `vault` |
| `FilmNoteRequest` | `/film-note` | `text` (1,000 characters at most) |
| `ClipChoiceRequest` | `/shots/{shot_id}/choice` | `choice` (`accept`, `change`, `refilm`, `leave_out`, `put_back`), `note` |
| `TimelineRequest` | `/timeline` | `items` (`shot_id`, `asset_id` of the take, `in_s`, `duration_s`, `enter` = `cut`, `fade` or `black`, `enter_s`; none brings the studio's cut back), `music` (`level_db`, `duck`), `wait` |
| `RepairRequest` | `/repair-shot` | `shot_id`, `instruction`, `vault` |
| `LanguageRequest` | `/language` | `language` (two letters), `dub`, `vault` |
| `PublishingRequest` | `/publishing` | `wish`, `vault` |
| `RenderRequest` | `/render` | `allow_gaps`, `wait` |
| `ReviewRequest`, `ActReviewRequest` | `/review`, `/acts/{act}/review` | `decision` (`approve` or `changes`), `notes`, `reviewer`, `master_asset_id` |
| `ChangePlanRequest` | `/changes` | `notes`, `vault` |
| `ApplyChangesRequest` | `/apply-changes` | `plan_id`, `items`, `wait`, `vault` |
| `CleanupRequest` | `/cleanup` | `dry_run` (default true) |
| `BenchmarkRequest` | `/studio/benchmark` | `label`, `keys`, `vault` |

The gateway has its own, narrower bodies for the public routes
(`api_gateway/routers/productions.py`).

## `models.py`

| Model | Used for |
|---|---|
| `AgentHeartbeatUpsert` | Role heartbeats |
| `AlertStateUpdate` | Acknowledging and resolving alerts |
