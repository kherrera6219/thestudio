"""Validation and lifecycle rules for stored productions.

Pure helpers behind ``storage_productions.py`` and the production API routes:
statuses and their allowed transitions, shot-plan validation, take and asset
vocabularies, and row-to-dict mappers. Nothing here touches the database.
"""

from __future__ import annotations

import math
import re
import uuid
from typing import Any

from .production_tiers import normalize_tier
from .shots import JOINS, Flow, Scene, Shot, runtime_issues, slug

PRODUCTION_STATUSES = (
    "draft",
    "brief_locked",
    "in_production",
    "in_review",
    "delivered",
    "cancelled",
)

# Forward flow plus the two loops a production really takes: screening notes
# send a cut back into production, and a draft brief can be re-opened before
# anything is generated.
PRODUCTION_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"brief_locked", "cancelled"}),
    "brief_locked": frozenset({"draft", "in_production", "cancelled"}),
    "in_production": frozenset({"in_review", "cancelled"}),
    "in_review": frozenset({"in_production", "delivered", "cancelled"}),
    "delivered": frozenset(),
    "cancelled": frozenset(),
}

# The shot plan may only be rewritten before generation starts.
PLAN_EDITABLE_STATUSES = frozenset({"draft", "brief_locked"})

SHOT_STATUSES = ("planned", "generating", "generated", "approved", "rejected")
TAKE_STATUSES = ("queued", "running", "succeeded", "failed", "rejected", "selected")
ASSET_KINDS = ("image", "video", "voice", "music", "sfx", "caption", "master")
SHOT_STYLES = ("photoreal", "stylized", "animation")

# Status moves that belong to a studio step, with what to do instead. The general edit
# route refuses them; the step that makes the checks writes the status itself.
STEP_OWNED_STATUSES: dict[str, str] = {
    "in_review": "a production goes to review when its finished cut passes the technical "
    "checks; render it",
    "delivered": "a production is delivered by approving its cut in the screening room",
}

# Production metadata only the studio's own steps write: a person's decisions (reviews,
# approvals, holds, rights results) and the reports those decisions rest on. A new
# ``update_production(metadata={...})`` key belongs here too; a test checks it.
RESERVED_METADATA_KEYS = frozenset(
    {
        "act_reviews",
        "dailies",
        "draft",
        "agreed_changes",
        "brief_locked_by",
        "changes",
        "client_note",
        "cost_hold",
        "direction",
        "estimate_approval",
        "estimate_at_lock",
        "filmed_without",
        "final_review",
        "flow",
        "languages",
        "look_changes",
        "narration",
        "notes_handled_through",
        "own_look",
        "pipeline",
        "producer",
        "publishing",
        "qc",
        "render",
        "reviews",
        "rights_override",
        "rights_review",
        "sample",
        "score_wanted",
        "script",
        "shoot",
        "sound",
        "storage",
        "timeline",
    }
)

# Asset metadata that says a file passed a check.
RESERVED_ASSET_METADATA_KEYS = frozenset(
    {"art_review", "measurements", "own_picture", "provenance", "technical_issues"}
)

MAX_TITLE_LEN = 300
MAX_TEXT_LEN = 4000
MAX_FLOW_LEN = 300
MAX_SCENES = 500
MAX_SHOTS = 5000

_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class ProductionError(ValueError):
    """A request that breaks a production rule (bad input or a forbidden move)."""


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4()}"


def clean_id(raw: Any, label: str) -> str:
    value = str(raw or "").strip()
    if not _ID_RE.fullmatch(value) or ".." in value:
        raise ProductionError(f"invalid {label}")
    return value


def clean_text(value: Any, limit: int = MAX_TEXT_LEN) -> str:
    return str(value or "").strip()[:limit]


def clean_money(value: Any, label: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError) as exc:
        raise ProductionError(f"{label} must be a number") from exc
    if not math.isfinite(amount) or amount < 0:
        raise ProductionError(f"{label} must be zero or more")
    return round(amount, 4)


def clean_tier(value: Any) -> str:
    tier = normalize_tier(str(value or "short"))
    if tier is None:
        raise ProductionError("tier must be short, episode or feature")
    return tier


def check_transition(current: str, target: str) -> None:
    """Raise unless a production may move from *current* to *target*."""
    if target not in PRODUCTION_TRANSITIONS:
        raise ProductionError(f"unknown production status: {target}")
    if target == current:
        return
    if target not in PRODUCTION_TRANSITIONS.get(current, frozenset()):
        raise ProductionError(f"a production cannot move from {current} to {target}")


def check_edit_status(status: str | None) -> None:
    """Refuse a plain edit that would skip the step which approves this status."""
    if status in STEP_OWNED_STATUSES:
        raise ProductionError(STEP_OWNED_STATUSES[status])


def _refuse_reserved(metadata: dict[str, Any] | None, reserved: frozenset[str]) -> None:
    taken = sorted(reserved.intersection(metadata or {}))
    if taken:
        raise ProductionError(
            f"the studio keeps these records itself and they cannot be edited: {', '.join(taken)}"
        )


def check_edit_metadata(metadata: dict[str, Any] | None) -> None:
    """Refuse caller metadata that would write a review, approval, hold or studio report."""
    _refuse_reserved(metadata, RESERVED_METADATA_KEYS)


def check_added_asset(kind: str, metadata: dict[str, Any] | None) -> None:
    """Refuse a caller's asset that would pass for a checked one."""
    if kind == "master":
        raise ProductionError("masters come from the render worker; render the production")
    _refuse_reserved(metadata, RESERVED_ASSET_METADATA_KEYS)


def check_delivery(metadata: dict[str, Any] | None) -> None:
    """A production becomes delivered only in the same write as the approval of its cut."""
    reviews = (metadata or {}).get("reviews")
    last = reviews[-1] if isinstance(reviews, list) and reviews else None
    if not isinstance(last, dict) or last.get("decision") != "approve":
        raise ProductionError(STEP_OWNED_STATUSES["delivered"])


def check_brief_lock(
    current_status: str,
    *,
    brief: dict[str, Any],
    cost_estimate_usd: float | None,
    cost_cap_usd: float | None,
) -> None:
    """The Producer locks a brief only with an approved estimate and a cap that covers it."""
    check_transition(current_status, "brief_locked")
    if not brief:
        raise ProductionError("the production has no brief to lock")
    if cost_estimate_usd is None or cost_cap_usd is None:
        raise ProductionError("a cost estimate and an approved cap are required to lock the brief")
    if cost_cap_usd < cost_estimate_usd:
        raise ProductionError("the approved cap is below the cost estimate")


def check_plan_editable(status: str) -> None:
    if status not in PLAN_EDITABLE_STATUSES:
        raise ProductionError(f"the shot plan cannot change once a production is {status}")


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [clean_text(item, 120) for item in value if clean_text(item, 120)]


def _flow_of(raw_shot: dict[str, Any]) -> Flow:
    """A new script has it on the shot, a stored one in the shot's metadata."""
    raw = raw_shot.get("flow")
    if not isinstance(raw, dict):
        meta = raw_shot.get("metadata")
        raw = meta.get("flow") if isinstance(meta, dict) else None
    if not isinstance(raw, dict):
        return Flow()
    join = str(raw.get("join") or "")
    return Flow(
        clean_text(raw.get("opens"), MAX_FLOW_LEN),
        clean_text(raw.get("ends"), MAX_FLOW_LEN),
        join if join in JOINS else JOINS[0],
    )


def parse_shot_plan(raw_scenes: Any) -> list[Scene]:
    """Validate a submitted plan (scenes, each with shots) into ``Scene`` objects.

    Scene and shot ids are optional; missing ones are derived from the order so
    a plan can be resubmitted unchanged. Every id must be unique in the plan.
    """
    if not isinstance(raw_scenes, list) or not raw_scenes:
        raise ProductionError("a shot plan needs at least one scene")
    if len(raw_scenes) > MAX_SCENES:
        raise ProductionError(f"a shot plan can have at most {MAX_SCENES} scenes")

    seen: set[str] = set()
    scenes: list[Scene] = []
    shot_count = 0
    for s_index, raw_scene in enumerate(raw_scenes, start=1):
        if not isinstance(raw_scene, dict):
            raise ProductionError(f"scene {s_index} must be an object")
        scene_id = clean_id(raw_scene.get("id") or f"sc{s_index:03d}", "scene id")
        title = clean_text(raw_scene.get("title"), MAX_TITLE_LEN) or f"Scene {s_index}"
        raw_shots = raw_scene.get("shots")
        if not isinstance(raw_shots, list) or not raw_shots:
            raise ProductionError(f"scene {scene_id} needs at least one shot")
        if scene_id in seen:
            raise ProductionError(f"duplicate id in shot plan: {scene_id}")
        seen.add(scene_id)

        shots: list[Shot] = []
        for h_index, raw_shot in enumerate(raw_shots, start=1):
            if not isinstance(raw_shot, dict):
                raise ProductionError(f"shot {h_index} in scene {scene_id} must be an object")
            shot_id = clean_id(raw_shot.get("id") or f"{scene_id}-sh{h_index:03d}", "shot id")
            if shot_id in seen:
                raise ProductionError(f"duplicate id in shot plan: {shot_id}")
            seen.add(shot_id)
            description = clean_text(raw_shot.get("description"))
            if not description:
                raise ProductionError(f"shot {shot_id} needs a description")
            try:
                raw_duration: Any = raw_shot.get("duration_s")
                duration = float(raw_duration)
            except (TypeError, ValueError) as exc:
                raise ProductionError(f"shot {shot_id} needs a duration in seconds") from exc
            if not math.isfinite(duration) or duration <= 0:
                raise ProductionError(f"shot {shot_id} duration must be above zero")
            style = str(raw_shot.get("style") or "stylized").strip().lower()
            if style not in SHOT_STYLES:
                raise ProductionError(
                    f"shot {shot_id} style must be one of {', '.join(SHOT_STYLES)}"
                )
            shots.append(
                Shot(
                    id=shot_id,
                    scene_id=scene_id,
                    description=description,
                    duration_s=round(duration, 3),
                    style=style,
                    characters=_as_str_list(raw_shot.get("characters")),
                    location=clean_text(raw_shot.get("location"), 200),
                    dialogue=clean_text(raw_shot.get("dialogue")),
                    camera=clean_text(raw_shot.get("camera"), 300),
                    vfx=raw_shot.get("vfx") is True,
                    narration=clean_text(raw_shot.get("narration")),
                    flow=_flow_of(raw_shot),
                )
            )
        shot_count += len(shots)
        if shot_count > MAX_SHOTS:
            raise ProductionError(f"a shot plan can have at most {MAX_SHOTS} shots")
        scenes.append(
            Scene(
                id=scene_id,
                title=title,
                shots=shots,
                chapter=clean_text(raw_scene.get("chapter"), MAX_TITLE_LEN),
                act=clean_text(raw_scene.get("act"), MAX_TITLE_LEN),
            )
        )
    return scenes


def plan_warnings(scenes: list[Scene], target_runtime_s: float | None) -> list[str]:
    """Runtime warnings for a plan; empty when there is no target to compare with."""
    if not target_runtime_s:
        return []
    return runtime_issues(scenes, float(target_runtime_s))


def scene_rows(production_id: str, scenes: list[Scene]) -> list[tuple[Any, ...]]:
    """Insert parameters for ``production_scenes``: (scene_id, production_id, ordinal, title,
    metadata). The metadata carries the scene's chapter and act, when it has them.

    Stored ids are prefixed with a production-scoped slug so two productions can
    reuse the same plan ids without colliding in the shared table.
    """
    return [
        (
            scoped_id(production_id, scene.id),
            production_id,
            index,
            scene.title,
            {
                **({"chapter": scene.chapter} if scene.chapter else {}),
                **({"act": scene.act} if scene.act else {}),
            },
        )
        for index, scene in enumerate(scenes, start=1)
    ]


def shot_rows(production_id: str, scenes: list[Scene]) -> list[tuple[Any, ...]]:
    """Insert parameters for ``production_shots`` in plan order."""
    rows: list[tuple[Any, ...]] = []
    for scene in scenes:
        for index, shot in enumerate(scene.shots, start=1):
            rows.append(
                (
                    scoped_id(production_id, shot.id),
                    production_id,
                    scoped_id(production_id, scene.id),
                    index,
                    shot.description,
                    shot.duration_s,
                    shot.style,
                    shot.location or None,
                    shot.camera or None,
                    shot.dialogue or None,
                    list(shot.characters),
                    {
                        **({"vfx": True} if shot.vfx else {}),
                        **({"narration": shot.narration} if shot.narration else {}),
                        **({"flow": shot.flow.to_dict()} if shot.flow != Flow() else {}),
                    },
                )
            )
    return rows


def scoped_id(production_id: str, plan_id: str) -> str:
    return f"{slug(production_id)[:60]}:{plan_id}"


def plan_id(scoped: str) -> str:
    """Strip the production scope from a stored scene or shot id."""
    return scoped.split(":", 1)[1] if ":" in scoped else scoped


def check_take_status(status: str) -> str:
    value = str(status or "").strip().lower()
    if value not in TAKE_STATUSES:
        raise ProductionError(f"take status must be one of {', '.join(TAKE_STATUSES)}")
    return value


def check_asset_kind(kind: str) -> str:
    value = str(kind or "").strip().lower()
    if value not in ASSET_KINDS:
        raise ProductionError(f"asset kind must be one of {', '.join(ASSET_KINDS)}")
    return value


def check_asset_uri(uri: str) -> str:
    """Assets live in the studio object store; refuse anything that looks like a host path."""
    value = str(uri or "").strip()
    if not value or len(value) > 1024:
        raise ProductionError("asset uri is required")
    if value.startswith(("/", "\\", "file:")) or ".." in value:
        raise ProductionError("asset uri must be an object-store key or an s3:// uri")
    return value


def remaining_budget(cost_cap_usd: float | None, cost_actual_usd: float) -> float | None:
    if cost_cap_usd is None:
        return None
    return round(max(0.0, cost_cap_usd - cost_actual_usd), 4)


def check_spend(cost_cap_usd: float | None, cost_actual_usd: float, add_usd: float) -> None:
    """Refuse a take or asset whose cost would push spend past the approved cap."""
    if add_usd <= 0 or cost_cap_usd is None:
        return
    if cost_actual_usd + add_usd > cost_cap_usd + 1e-9:
        raise ProductionError(
            f"this would spend ${cost_actual_usd + add_usd:.2f}, over the approved cap "
            f"of ${cost_cap_usd:.2f}"
        )
