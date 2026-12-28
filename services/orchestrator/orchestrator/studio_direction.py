"""studio_direction.py: model calls behind pre-production and the fact check.

The Director plans first; the Production Designer, Audience Analyst and Researcher then
work from that plan at the same time. Legal reads the result, because the style guide
rides on every generation prompt. Pure rules live in ``studio/direction.py``.
"""

from __future__ import annotations

import logging
from typing import Any

from . import job_stop, studio_intake
from .studio import activity, rights
from .studio import direction as rules
from .studio import script as sc
from .studio.brief import ProductionBrief, normalize_brief, screen_text_for_rights

LOGGER = logging.getLogger(__name__)

DIRECTOR_AGENT_ID = "STUDIO-02-DIRECTOR"
RESEARCHER_AGENT_ID = "STUDIO-08-RESEARCHER"
DESIGNER_AGENT_ID = "STUDIO-09-PRODUCTION-DESIGNER"
AUDIENCE_AGENT_ID = "STUDIO-38-AUDIENCE"


async def searching_call(agent_id: str, prompt: str, call_context: str) -> tuple[Any, str]:
    """A role's call with web search on (Gemini only; others answer from memory)."""
    from .llm_delegation.config import current_grounding_enabled

    token = current_grounding_enabled.set(True)
    try:
        return await studio_intake._call_json(agent_id, prompt, call_context)
    finally:
        current_grounding_enabled.reset(token)


async def _design(
    brief: ProductionBrief, plan: dict[str, Any] | None
) -> tuple[dict[str, Any] | None, str]:
    raw, used = await studio_intake._call_json(
        DESIGNER_AGENT_ID, rules.build_designer_prompt(brief, plan), "studio style guide"
    )
    return rules.parse_designer(raw), used


async def _advise(brief: ProductionBrief) -> tuple[dict[str, Any] | None, str]:
    raw, used = await studio_intake._call_json(
        AUDIENCE_AGENT_ID, rules.build_audience_prompt(brief), "studio audience advice"
    )
    return rules.parse_audience(raw), used


async def _research(brief: ProductionBrief) -> tuple[dict[str, Any] | None, str]:
    if not sc.is_narrated(brief):
        return None, ""
    raw, used = await searching_call(
        RESEARCHER_AGENT_ID, rules.build_research_prompt(brief), "studio research"
    )
    return rules.parse_research(raw), used


async def _series_guide(guide: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    return guide, "series"


async def prepare(
    brief_dict: dict[str, Any], *, series_guide: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The production's creative plan. ``series_guide`` keeps a series on one look."""
    with activity.saying("making the creative plan"):
        return await _prepare(brief_dict, series_guide)


async def _prepare(
    brief_dict: dict[str, Any], series_guide: dict[str, Any] | None
) -> dict[str, Any]:
    brief, _issues = normalize_brief(brief_dict or {})
    raw, used = await studio_intake._call_json(
        DIRECTOR_AGENT_ID, rules.build_director_prompt(brief), "studio creative plan"
    )
    plan = rules.parse_director(raw)
    results = await job_stop.all_done(
        _series_guide(series_guide) if series_guide else _design(brief, plan),
        _advise(brief),
        _research(brief),
    )
    direction: dict[str, Any] = {"models": {}}
    parts = zip(
        ("plan", "style_guide", "audience", "research"), [(plan, used), *results], strict=True
    )
    for key, (value, model) in parts:
        if value:
            direction[key] = value
            direction["models"][key] = model
    text = rules.review_text(direction)
    if not text:
        return direction
    review = await studio_intake.review_text_rights(
        text,
        digest=rights.text_digest(text),
        phrase_flags=screen_text_for_rights(text, subject="creative plan"),
        call_context="studio creative plan rights review",
        content_type=brief.content_type,
    )
    direction["rights_review"] = review.to_dict()
    if review.flags or review.phrase_flags:
        # A flagged plan would block every prompt built on it: work from the brief alone.
        LOGGER.warning("the creative plan was flagged by Legal and is not used")
        kept = {k: direction[k] for k in ("research",) if k in direction}
        return {
            **kept,
            "models": {k: v for k, v in direction["models"].items() if k in kept},
            "rights_review": review.to_dict(),
            "set_aside": "Legal flagged the creative plan, so the script follows the brief alone.",
        }
    return direction


async def fact_check(
    brief: ProductionBrief, script_text: str, research: dict[str, Any] | None
) -> dict[str, Any] | None:
    """The Researcher's check of a narrated script; None when it does not apply."""
    if not sc.is_narrated(brief):
        return None
    raw, used = await searching_call(
        RESEARCHER_AGENT_ID,
        rules.build_fact_check_prompt(script_text, research),
        "studio fact check",
    )
    found = rules.parse_fact_check(raw)
    if found is None:
        return {"checked_by": "none", "claims": [], "sources": [], "searched": False}
    return {"checked_by": "model", "model": used, **found}
