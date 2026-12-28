"""studio_writing.py — model calls behind the Story department (build-out PR 4).

The Head Writer drafts the script from the locked brief, the Script Editor
reviews it (rule checks always, a model review when one is available), and the
draft is revised up to ``script.MAX_REVISIONS`` times on the editor's notes.
Legal then reviews the finished script. Pure logic lives in ``studio/script.py``.

Episodes and features (build-out PR 12) are outlined into chapters first, then
written chapter by chapter, so no single model call has to hold a 30-minute
script; the Script Editor reviews the whole episode.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from . import studio_direction, studio_intake
from .studio import direction as creative
from .studio import episode, feature, progress, rights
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
    outline: list[dict[str, Any]] = field(default_factory=list)
    outline_source: str = ""
    acts: list[dict[str, Any]] = field(default_factory=list)
    # The Researcher's check of the last draft, for narrated pieces.
    fact_check: dict[str, Any] | None = None


def _scenes_to_raw(scenes: list[Scene]) -> list[dict[str, Any]]:
    return [
        {
            "id": scene.id,
            "title": scene.title,
            **({"chapter": scene.chapter} if scene.chapter else {}),
            **({"act": scene.act} if scene.act else {}),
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
                    **({"vfx": True} if shot.vfx else {}),
                    **({"narration": shot.narration} if shot.narration else {}),
                }
                for shot in scene.shots
            ],
        }
        for scene in scenes
    ]


async def _draft_raw(
    brief: ProductionBrief, notes: list[str], context: list[str] | None = None
) -> tuple[list[dict[str, Any]], str, str]:
    """One Head Writer draft as raw scenes. Falls back to the skeleton script on any failure."""
    prompt = sc.build_writer_prompt(brief, notes=notes, context=context)
    parsed, used = await studio_intake._call_json(
        HEAD_WRITER_AGENT_ID, prompt, "studio script writing"
    )
    raw = sc.parse_writer_response(parsed)
    if raw is not None:
        try:
            parse_shot_plan(raw)
            return raw, "model", used
        except ProductionError as exc:
            LOGGER.warning("writer draft was not a valid shot plan: %s", exc)
    return sc.fallback_script(brief), "fallback", ""


async def _draft(
    brief: ProductionBrief, notes: list[str], context: list[str] | None = None
) -> tuple[list[Scene], str, str]:
    """One Head Writer draft of a short."""
    raw, source, used = await _draft_raw(brief, notes, context)
    scenes = parse_shot_plan(raw)
    return sc.fit_to_runtime(scenes, brief.target_runtime_s), source, used


def _with_context(prompt: str, context: list[str] | None) -> str:
    """An outline prompt that also carries the creative plan."""
    return "\n".join([*context, "", prompt]) if context else prompt


async def _outline(
    brief: ProductionBrief, context: list[str] | None = None
) -> tuple[list[episode.ChapterPlan], str]:
    """The episode's chapters, from the Head Writer or, failing that, equal parts."""
    parsed, _used = await studio_intake._call_json(
        HEAD_WRITER_AGENT_ID,
        _with_context(episode.build_outline_prompt(brief), context),
        "studio episode outline",
    )
    outline = episode.parse_outline(parsed, brief.target_runtime_s)
    if outline is not None:
        return outline, "model"
    return episode.fallback_outline(brief), "fallback"


async def _act_outline(
    brief: ProductionBrief, context: list[str] | None = None
) -> tuple[list[feature.ActPlan], str]:
    """The feature's acts and sequences, from the Head Writer or the three-act fallback."""
    parsed, _used = await studio_intake._call_json(
        HEAD_WRITER_AGENT_ID,
        _with_context(feature.build_act_outline_prompt(brief), context),
        "studio feature outline",
    )
    acts = feature.parse_act_outline(parsed, brief.target_runtime_s)
    if acts is not None:
        return acts, "model"
    return feature.fallback_act_outline(brief), "fallback"


async def _draft_feature(
    brief: ProductionBrief,
    acts: list[feature.ActPlan],
    notes: list[str],
    context: list[str] | None = None,
) -> tuple[list[Scene], str, str]:
    """One draft of a whole feature, written sequence by sequence within each act."""
    raw_scenes: list[dict[str, Any]] = []
    sources: set[str] = set()
    models: list[str] = []
    for a_index, act in enumerate(acts):
        for q_index, plan in enumerate(act.sequences):
            raw, source, used = await _draft_raw(
                episode.chapter_brief(brief, plan),
                notes,
                context=[*(context or []), *feature.sequence_context(acts, a_index, q_index)],
            )
            sources.add(source)
            if used:
                models.append(used)
            raw_scenes += feature.tag_sequence(raw, a_index, q_index, act.title, plan.title)
    scenes = parse_shot_plan(raw_scenes)
    source = (
        "model" if sources == {"model"} else ("fallback" if sources == {"fallback"} else "mixed")
    )
    return sc.fit_to_runtime(scenes, brief.target_runtime_s), source, models[0] if models else ""


async def _draft_episode(
    brief: ProductionBrief,
    outline: list[episode.ChapterPlan],
    notes: list[str],
    context: list[str] | None = None,
) -> tuple[list[Scene], str, str]:
    """One draft of a whole episode, written chapter by chapter."""
    raw_scenes: list[dict[str, Any]] = []
    sources: set[str] = set()
    models: list[str] = []
    for index, plan in enumerate(outline):
        raw, source, used = await _draft_raw(
            episode.chapter_brief(brief, plan),
            notes,
            context=[*(context or []), *episode.chapter_context(outline, index)],
        )
        sources.add(source)
        if used:
            models.append(used)
        raw_scenes += episode.tag_chapter(raw, index, plan.title)
    scenes = parse_shot_plan(raw_scenes)
    source = (
        "model" if sources == {"model"} else ("fallback" if sources == {"fallback"} else "mixed")
    )
    return sc.fit_to_runtime(scenes, brief.target_runtime_s), source, models[0] if models else ""


async def _review(brief: ProductionBrief, scenes: list[Scene]) -> sc.EditorReview:
    rules = sc.rule_notes(scenes, brief)
    parsed, used = await studio_intake._call_json(
        SCRIPT_EDITOR_AGENT_ID,
        sc.build_editor_prompt(brief, scenes, rules),
        "studio script review",
    )
    return sc.combine_review(rules, sc.parse_editor_response(parsed), used)


def expected_calls(brief_dict: dict[str, Any], *, planned: bool) -> list[str]:
    """The model calls that a script takes when the first draft is approved.

    ``planned``: the creative plan is there already. Chapters are added once they are known.
    """
    brief, _issues = normalize_brief(brief_dict or {})
    narrated = sc.is_narrated(brief)
    calls = [] if planned else [progress.PLAN, progress.LOOK, progress.AUDIENCE]
    if not planned:
        calls += [progress.RESEARCH] if narrated else []
        calls.append(progress.PLAN_RIGHTS)
    if feature.uses_acts(brief):
        calls.append(progress.ACTS)
    elif episode.uses_chapters(brief):
        calls.append(progress.CHAPTERS)
    return [*calls, progress.WRITE, *_checks(brief), progress.SCRIPT_RIGHTS]


def _checks(brief: ProductionBrief) -> list[str]:
    """What follows each draft."""
    return [progress.REVIEW, *([progress.FACTS] if sc.is_narrated(brief) else [])]


async def write_script(
    brief_dict: dict[str, Any], direction: dict[str, Any] | None = None
) -> ScriptResult:
    """Draft, review and revise until the editor approves or revisions run out.

    ``direction`` is the creative plan from ``studio_direction.prepare``; the writer works
    from it, and the Researcher checks a narrated script against its facts.
    """
    brief, _issues = normalize_brief(brief_dict or {})
    context = creative.writer_context(direction)
    checked: dict[str, Any] | None = None
    notes: list[str] = []
    history: list[dict[str, Any]] = []
    scenes: list[Scene] = []
    review = sc.EditorReview(approved=False)
    source = "fallback"
    writer_model = ""
    drafts = 0
    outline: list[episode.ChapterPlan] = []
    acts: list[feature.ActPlan] = []
    outline_source = ""
    if feature.uses_acts(brief):
        acts, outline_source = await _act_outline(brief, context)
    elif episode.uses_chapters(brief):
        outline, outline_source = await _outline(brief, context)
    # One call for each chapter or sequence; a short is written in one.
    writing = [progress.WRITE] * (sum(len(act.sequences) for act in acts) or len(outline) or 1)
    progress.expect(*writing[1:])
    for _ in range(sc.MAX_REVISIONS + 1):
        if drafts:
            progress.expect(*writing, *_checks(brief), rewriting=True)
        if acts:
            scenes, source, writer_model = await _draft_feature(brief, acts, notes, context)
        elif outline:
            scenes, source, writer_model = await _draft_episode(brief, outline, notes, context)
        else:
            scenes, source, writer_model = await _draft(brief, notes, context)
        drafts += 1
        review = await _review(brief, scenes)
        if source != "fallback":
            checked = await studio_direction.fact_check(
                brief, sc.script_text(scenes), (direction or {}).get("research")
            )
            wrong = creative.fact_notes(checked)
            if wrong:
                review.approved = False
                review.notes = [*wrong, *review.notes][: sc.MAX_NOTES]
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
        outline=feature.flatten(acts) if acts else [c.to_dict() for c in outline],
        outline_source=outline_source,
        acts=[a.to_dict() for a in acts],
        fact_check=checked,
    )


async def review_script_rights(
    scenes: list[Scene], *, content_type: str = ""
) -> rights.RightsReview:
    """Legal's review of the finished script."""
    text = sc.script_text(scenes)
    return await studio_intake.review_text_rights(
        text,
        digest=rights.text_digest(text),
        phrase_flags=screen_text_for_rights(text, subject="script"),
        call_context="studio script rights review",
        content_type=content_type,
    )
