"""Planning the shoot: reference jobs, shot prompts and the shoot's outcome.

Character and location references come first so every shot can be generated
against them; then each shot becomes a video job. Pure: the engine that runs
the jobs is ``studio_shoot.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from . import comic, retakes
from .brief import ProductionBrief, normalize_brief
from .script import style_bible
from .shots import slug

CHARACTER_REF_ROLE: Final[str] = "character_ref"
LOCATION_REF_ROLE: Final[str] = "location_ref"
# Only a person brings these two: a product to show, and a sample of the look.
PRODUCT_REF_ROLE: Final[str] = "product_ref"
STYLE_REF_ROLE: Final[str] = "style_ref"
REFERENCE_ROLES: Final[frozenset[str]] = frozenset(
    {CHARACTER_REF_ROLE, LOCATION_REF_ROLE, PRODUCT_REF_ROLE}
)
# Production metadata: the references a person chose to film without.
FILMED_WITHOUT: Final[str] = "filmed_without"
MAX_ATTEMPTS: Final[int] = 2  # the first take plus one retry
MAX_PARALLEL: Final[int] = 3
MAX_SHOT_REFERENCES: Final[int] = 3  # what both video models accept


@dataclass(frozen=True, slots=True)
class ReferenceJob:
    """One look-development image: a character sheet or a location plate."""

    subject_kind: str  # "character" or "location"
    name: str
    prompt: str

    @property
    def role(self) -> str:
        return CHARACTER_REF_ROLE if self.subject_kind == "character" else LOCATION_REF_ROLE

    @property
    def subject(self) -> str:
        return f"{self.subject_kind}:{slug(self.name)}"


@dataclass(slots=True)
class ShootReport:
    """What a shoot run did, kept on the production as ``metadata.shoot``."""

    status: str = "running"
    references_made: int = 0
    references_existing: int = 0
    references_reused: int = 0
    references_redone: int = 0
    shots_generated: int = 0
    shots_skipped: int = 0
    shots_compared: int = 0
    takes: int = 0
    spent_usd: float = 0.0
    failures: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    stop_reason: str = ""
    # What the provider said when it turned down every order, whatever the shot.
    refusal: str = ""
    takes_by_provider: dict[str, int] = field(default_factory=dict)
    # A person pressed Stop.
    stopped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "references_made": self.references_made,
            "references_existing": self.references_existing,
            "references_reused": self.references_reused,
            "references_redone": self.references_redone,
            "shots_generated": self.shots_generated,
            "shots_skipped": self.shots_skipped,
            "shots_compared": self.shots_compared,
            "takes": self.takes,
            "takes_by_provider": dict(sorted(self.takes_by_provider.items())),
            "spent_usd": round(self.spent_usd, 4),
            "failures": self.failures[:100],
            "decisions": self.decisions[:100],
            "stop_reason": self.stop_reason,
            "refusal": self.refusal,
        }


def reference_jobs(brief: ProductionBrief, plan: list[dict[str, Any]]) -> list[ReferenceJob]:
    """Every character and location the shots use, once each, in first-use order."""
    descriptions = {c.name.strip().lower(): c.description for c in brief.characters}
    look = style_bible(brief)
    jobs: list[ReferenceJob] = []
    seen: set[str] = set()
    for scene in plan:
        for shot in scene.get("shots") or []:
            for name in shot.get("characters") or []:
                key = f"character:{slug(name)}"
                if key in seen or not str(name).strip():
                    continue
                seen.add(key)
                detail = descriptions.get(str(name).strip().lower(), "")
                jobs.append(
                    ReferenceJob(
                        "character",
                        str(name),
                        f"Character reference sheet of {name}"
                        + (f", {detail}" if detail else "")
                        + ". Front, three-quarter and side views on a plain background, "
                        f"consistent face, hands and costume. No labels or captions. Look: {look}. "
                        "Original character.",
                    )
                )
            location = str(shot.get("location") or "").strip()
            key = f"location:{slug(location)}"
            if location and key not in seen:
                seen.add(key)
                place_look = brief.location_looks.get(location.lower(), "")
                jobs.append(
                    ReferenceJob(
                        "location",
                        location,
                        f"Establishing reference plate of {location}"
                        + (f", {place_look}" if place_look else "")
                        # A picture with the story in it brings its props into every shot here.
                        + ". The empty place only: no people, no animals, no creatures and "
                        f"none of the story's objects. Look: {look}.",
                    )
                )
    return jobs


MAX_PROMPT_CHARS: Final[int] = 4000
# What a long prompt keeps free for the look of the film, and for its comic panels.
LOOK_ROOM: Final[int] = 700
MIN_STRIP_CHARS: Final[int] = 700


def join_lines(shot: Mapping[str, Any]) -> list[str]:
    """What the video model is told about the joins of a stored shot.

    Comic panels start and end with the same moments, so with them it is not said twice.
    """
    if comic.panels_of(shot):
        return []
    kept = (shot.get("metadata") or {}).get("flow") or {}
    return [
        f"{label}: {text.rstrip('.')}"
        for label, key in (("The clip opens like this", "opens"), ("It ends like this", "ends"))
        if (text := str(kept.get(key) or "").strip())
    ]


def shot_prompt(shot: dict[str, Any], brief: ProductionBrief) -> str:
    """The video prompt for one shot: action, camera, cast, place, look and dialogue.

    When it gets too long the comic panels are told in fewer words, so that neither the fix
    from a review nor the look of the film falls off its end.
    """
    prompt = _shot_words(shot, brief, comic.MAX_FILM_CHARS)
    look_cut = max(0, len(style_bible(brief)) - LOOK_ROOM)
    too_long = len(prompt) - look_cut - MAX_PROMPT_CHARS
    if too_long > 0 and (panels := comic.panels_of(shot)):
        told = min(comic.MAX_FILM_CHARS, sum(len(text) for text in panels))
        prompt = _shot_words(shot, brief, max(MIN_STRIP_CHARS, told - too_long))
    return prompt[:MAX_PROMPT_CHARS]


def _shot_words(shot: dict[str, Any], brief: ProductionBrief, strip: int) -> str:
    descriptions = {c.name.strip().lower(): c.description for c in brief.characters}
    voices = {c.name.strip().lower(): c.voice for c in brief.characters}
    parts = [str(shot.get("description") or "").strip()]
    # Right after the description: what happens in which order is easily filmed the wrong way.
    parts += comic.film_lines(shot, most=strip)
    # Early, so that no other words can push it out.
    feedback = str((shot.get("metadata") or {}).get("qc_feedback") or "").strip()
    if keep := str((retakes.current(shot) or {}).get("keep") or "").strip():
        parts.append(f"Keep from the last take: {keep.rstrip('.')}")
    if feedback:
        # Creative QC sent the last take back (build-out PR 8): say what to fix.
        parts.append(f"Fix from review: {feedback}")
    if shot.get("camera"):
        parts.append(f"Camera: {shot['camera']}")
    cast = []
    for name in shot.get("characters") or []:
        detail = descriptions.get(str(name).strip().lower())
        cast.append(f"{name} ({detail})" if detail else str(name))
    if cast:
        parts.append("Characters: " + "; ".join(cast))
    if shot.get("location"):
        parts.append(f"Location: {shot['location']}")
    if shot.get("dialogue"):
        parts.append(f'Dialogue: "{shot["dialogue"]}"')
        # The video model speaks the line, so each clip is told how its cast sounds.
        sounds = [
            f"{name}: {voice}"
            for name in shot.get("characters") or []
            if (voice := voices.get(str(name).strip().lower()))
        ]
        if sounds:
            parts.append("Voices, the same in every shot: " + "; ".join(sounds))
    elif shot.get("narration"):
        # The narrator is added in post; the clip itself carries no speech.
        parts.append("No one speaks on screen; ambient sound only")
    # Without this the model may cut inside the clip (Gemini API documentation, 2026-12-29).
    parts.append("One continuous take, no cuts inside it")
    parts += join_lines(shot)
    # One score runs under the whole film; music inside the clips would change at every cut.
    # The tone below can ask for music ("dramatic music"); that wish is for the score.
    parts.append(
        "Sound: only what is heard in the scene. No music and no singing, whatever the tone says"
    )
    # A thrown ball hung in the air until its catcher ran up to it.
    parts.append(
        "Things move as in life: they come from where they were thrown, dropped or pushed, "
        "and nothing hangs in the air, appears from nowhere or goes backward by itself"
    )
    # In a film of cats, a player nobody described came out as a man with a real brand's mark.
    parts.append(
        "Anyone else in the picture belongs to the same world and look as the characters. "
        "No brand logos or marks on clothes or things"
    )
    parts += [f"The client asks: {note}" for note in retakes.client_notes(shot, brief.client_note)]
    # Last, because it is the longest: a cut at the limit takes the end of the style guide.
    parts.append(f"Look: {style_bible(brief)}")
    return ". ".join(p for p in parts if p)


def _products_in(
    shot: dict[str, Any], references: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The products whose name stands in the shot's own words."""
    words = f"-{slug(str(shot.get('description') or ''))}-"
    return [
        asset
        for subject, asset in references.items()
        if subject.startswith("product:") and f"-{subject.partition(':')[2]}-" in words
    ]


def shot_references(
    shot: dict[str, Any], references: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The reference assets a shot should be generated against, characters first.

    Pictures that a reviewer blamed for a fault of the last take stay out of the next one.
    """
    blamed = set((retakes.current(shot) or {}).get("leave_out") or [])
    references = {subject: a for subject, a in references.items() if subject not in blamed}
    picked: list[dict[str, Any]] = []
    for name in shot.get("characters") or []:
        asset = references.get(f"character:{slug(name)}")
        if asset:
            picked.append(asset)
    # Before the place: a product that looks wrong is the worse mistake.
    picked += _products_in(shot, references)
    if shot.get("location"):
        asset = references.get(f"location:{slug(str(shot['location']))}")
        if asset:
            picked.append(asset)
    return picked[:MAX_SHOT_REFERENCES]


def aspect_ratio(production: Mapping[str, Any]) -> str:
    """Vertical when any of the brief's platforms is.

    The stored brief holds the platforms as the Producer wrote them ("TikTok"), so they are
    read through ``normalize_brief``, as the render does.
    """
    asked = production.get("brief") or {}
    brief = normalize_brief({"title": production.get("title"), **asked})[0]
    return "9:16" if "9:16" in brief.aspect_ratios else "16:9"


# The clip of a shot in one of these goes into the cut.
FILMED: Final[frozenset[str]] = frozenset({"generated", "approved"})


def wrong_shape(
    plan: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    aspect: str,
    *,
    statuses: frozenset[str] = FILMED,
) -> list[dict[str, Any]]:
    """Filmed shots whose clip is not ``aspect``, as long as the film was never cut.

    A cut film keeps its clips: a person has seen it, and new clips cost money.
    """
    if any(asset.get("kind") == "master" for asset in assets):
        return []
    newest: dict[str, dict[str, Any]] = {}
    for asset in assets:
        if asset.get("kind") == "video" and asset.get("role") == "clip" and asset.get("shot_id"):
            known = newest.get(asset["shot_id"])
            if known is None or str(asset.get("created_at")) > str(known.get("created_at")):
                newest[asset["shot_id"]] = asset

    def shape(shot: Mapping[str, Any]) -> str:
        meta = newest.get(str(shot.get("id")), {}).get("metadata") or {}
        return str((meta.get("provider_metadata") or {}).get("aspect_ratio") or aspect)

    return [
        shot
        for scene in plan
        for shot in scene.get("shots") or []
        if shot.get("status") in statuses and not left_out(shot) and shape(shot) != aspect
    ]


def left_out(shot: Mapping[str, Any]) -> bool:
    """Whether the user's notes took this shot out of the cut."""
    return (shot.get("metadata") or {}).get("left_out") is True


def shots_to_generate(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Shots still waiting for a clip; a shot left 'generating' by a crash is retried."""
    return [
        shot
        for scene in plan
        for shot in scene.get("shots") or []
        if shot.get("status") in {"planned", "generating"} and not left_out(shot)
    ]


def nothing_filmed(plan: list[dict[str, Any]]) -> bool:
    """Whether the film has no clip yet that goes into the cut."""
    return not any(
        shot.get("status") in FILMED for scene in plan for shot in scene.get("shots") or []
    )


def rejected_shots(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Shots that stopped for a person: refused, held by Legal, or escalated by QC."""
    return [
        shot
        for scene in plan
        for shot in scene.get("shots") or []
        if shot.get("status") == "rejected" and not left_out(shot)
    ]


def final_status(report: ShootReport, pending: int) -> str:
    """complete, stopped, stopped_at_cap, refused, needs_decision or partial."""
    if report.stopped:
        return "stopped"
    if report.stop_reason:
        return "stopped_at_cap"
    if report.refusal:
        return "refused"
    if report.decisions:
        return "needs_decision"
    if pending:
        return "partial"
    return "complete"
