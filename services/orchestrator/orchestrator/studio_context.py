"""studio_context.py: what an agent reads before its task.

``with_context`` puts two things ahead of a role's prompt when it works on a production: the
status sheet (``studio/status_sheet.py``), read fresh from PostgreSQL, and the few how-to
guides from the knowledge lake that fit the job. The core playbook for the project type is not
handled here; it is part of the role's own guidance and does not depend on the database.

Nothing here can stop a production: if the records or the lake cannot be read, the role gets
its task alone and the failure is logged.
"""

from __future__ import annotations

import asyncio
import logging

from . import storage_knowledge, storage_shots
from . import storage_productions as sp
from .settings import load_settings
from .studio import activity, playbooks, status_sheet
from .studio.brief import ProductionBrief, normalize_brief
from .studio.roster import STUDIO_ROSTER_BY_ID

LOGGER = logging.getLogger(__name__)

TASK_MARK = "YOUR TASK"
# Words for what each project type always needs, whatever its brief says.
TYPE_NEEDS = {
    "explainer": "narration facts",
    "faceless_channel": "narration facts",
    "ad": "product claim",
    "music_video": "tempo rhythm flash",
}


def job_needs(role: str, call_context: str, brief: ProductionBrief, notes: list[str]) -> str:
    """Search words for the job: what the call is for, what the video needs, what went wrong."""
    words = [call_context.removeprefix("studio "), role.replace("_", " ").lower()]
    words.append(TYPE_NEEDS.get(brief.content_type, ""))
    if brief.characters:
        words.append("character consistency")
    if "9:16" in brief.aspect_ratios:
        words.append("vertical")
    return " ".join([*words, *notes])


def _read(role: str, production_id: str, call_context: str) -> list[str]:
    settings = load_settings()
    production = sp.get_production(settings, production_id)
    if production is None:
        return []
    sheet = status_sheet.build_sheet(
        production, storage_shots.production_progress(settings, production_id)
    )
    lines = status_sheet.sheet_lines(sheet, role)
    brief, _issues = normalize_brief({"title": production["title"], **(production["brief"] or {})})
    try:
        found = storage_knowledge.search(
            settings,
            playbooks.film_pack().pack_id,
            role=role,
            needs=job_needs(role, call_context, brief, status_sheet.open_notes(sheet, role)),
            about=f"{brief.logline} {brief.synopsis} {brief.tone}",
            content_type=brief.content_type,
            visual_style=brief.visual_style,
            tier=production["tier"],
        )
    except Exception:
        LOGGER.warning("the knowledge lake could not be searched", exc_info=True)
        return lines
    guides = playbooks.pick(found)
    LOGGER.info(
        "%s on %s reads guides %s", role, production_id, [g["doc_id"] for g in guides] or "none"
    )
    return [*lines, "", *playbooks.guide_lines(guides)]


async def with_context(agent_id: str, prompt: str, call_context: str) -> str:
    """``prompt`` with the status sheet and guides ahead of it, or unchanged."""
    production_id = activity.current_production.get()
    role = STUDIO_ROSTER_BY_ID[agent_id].short_code
    if not production_id or role not in playbooks.READERS:
        return prompt
    try:
        lines = await asyncio.to_thread(_read, role, production_id, call_context)
    except Exception:
        LOGGER.warning("no status sheet for %s on %s", role, production_id, exc_info=True)
        return prompt
    if not lines:
        return prompt
    # The task goes last, so its instructions and answer format are what the model reads last.
    return "\n".join([*lines, "", f"{TASK_MARK}:", prompt])
