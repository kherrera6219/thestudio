"""studio_writing.py — model calls behind the Story department (build-out PR 4).

The Head Writer drafts the script from the locked brief, the Script Editor
reviews it (rule checks always, a model review when one is available), and the
draft is revised up to ``script.MAX_REVISIONS`` times on the editor's notes.
Legal then reviews the finished script. Pure logic lives in ``studio/script.py``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from . import studio_intake
from .studio import rights
from .studio import script as sc
from .studio.brief import ProductionBrief, normalize_brief, screen_text_for_rights
from .studio.production_records import ProductionError, parse_shot_plan
from .studio.shots import Scene

LOGGER = logging.getLogger(__name__)

HEAD_WRITER_AGENT_ID = "STUDIO-03-HEAD-WRITER"
SCRIPT_EDITOR_AGENT_ID = "STUDIO-04-SCRIPT-EDITOR"


@dataclass(slots=True)
class ScriptResult:
    """A reviewed script, ready to become the production's shot plan."""

    raw_scenes: list[dict[str, Any]]
    scenes: list[Scene]
    review: sc.EditorReview
    drafts: int
    source: str  # "model" or "fallback"
    writer_model: str = ""
    history: list[dict[str, Any]] = field(default_factory=list)


def _scenes_to_raw(scenes: list[Scene]) -> list[dict[str, Any]]:
    return [
        {
            "id": scene.id,
            "title": scene.title,
            "shots": [
                {
                    "id": shot.id,
                    "description": shot.description,
                    "duration_s": shot.duration_s,
                    "style": shot.style,
                    "characters": list(shot.characters),
                    "location": shot.location,
                    "dialogue": shot.dialogue,
                    "camera": shot.camera,
                }
                for shot in scene.shots
            ],
        }
        for scene in scenes
    ]


async def _draft(brief: ProductionBrief, notes: list[str]) -> tuple[list[Scene], str, str]:
    """One Head Writer draft. Falls back to the skeleton script on any failure."""
    prompt = sc.build_writer_prompt(brief, notes=notes)
    parsed, used = await studio_intake._call_json(
        HEAD_WRITER_AGENT_ID, prompt, "studio script writing"
    )
    raw = sc.parse_writer_response(parsed)
    if raw is not None:
        try:
            scenes = parse_shot_plan(raw)
            return sc.fit_to_runtime(scenes, brief.target_runtime_s), "model", used
        except ProductionError as exc:
            LOGGER.warning("writer draft was not a valid shot plan: %s", exc)
    scenes = parse_shot_plan(sc.fallback_script(brief))
    return sc.fit_to_runtime(scenes, brief.target_runtime_s), "fallback", ""


async def _review(brief: ProductionBrief, scenes: list[Scene]) -> sc.EditorReview:
    rules = sc.rule_notes(scenes, brief)
    parsed, used = await studio_intake._call_json(
        SCRIPT_EDITOR_AGENT_ID,
        sc.build_editor_prompt(brief, scenes, rules),
        "studio script review",
    )
    return sc.combine_review(rules, sc.parse_editor_response(parsed), used)


async def write_script(brief_dict: dict[str, Any]) -> ScriptResult:
    """Draft, review and revise until the editor approves or revisions run out."""
    brief, _issues = normalize_brief(brief_dict or {})
    notes: list[str] = []
    history: list[dict[str, Any]] = []
    scenes: list[Scene] = []
    review = sc.EditorReview(approved=False)
    source = "fallback"
    writer_model = ""
    drafts = 0
    for _ in range(sc.MAX_REVISIONS + 1):
        scenes, source, writer_model = await _draft(brief, notes)
        drafts += 1
        review = await _review(brief, scenes)
        history.append({"draft": drafts, "source": source, **review.to_dict()})
        if review.approved or source == "fallback":
            # A fallback skeleton reads the same every time; revising it gains nothing.
            break
        notes = review.notes
    return ScriptResult(
        raw_scenes=_scenes_to_raw(scenes),
        scenes=scenes,
        review=review,
        drafts=drafts,
        source=source,
        writer_model=writer_model,
        history=history,
    )


async def review_script_rights(scenes: list[Scene]) -> rights.RightsReview:
    """Legal's review of the finished script."""
    text = sc.script_text(scenes)
    return await studio_intake.review_text_rights(
        text,
        digest=rights.text_digest(text),
        phrase_flags=screen_text_for_rights(text, subject="script"),
        call_context="studio script rights review",
    )
