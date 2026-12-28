"""studio_publishing.py: titles, descriptions and hashtags to publish a finished film with.

The Audience Analyst writes them with web search on, then Legal reads them. What Legal finds is
shown beside them: the person publishes by hand and decides. Rules are in
``studio/publishing.py``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Final

from . import storage_productions as sp
from . import storage_shots, studio_direction, studio_intake
from .studio import activity, rights
from .studio import publishing as rules
from .studio.brief import normalize_brief, screen_text_for_rights
from .studio.production_records import ProductionError

STATUSES: Final[frozenset[str]] = frozenset({"in_review", "delivered"})


async def _legal(words: str, content_type: str) -> dict[str, Any]:
    """What Legal would not publish. ``read`` is false when no model could look."""
    review = await studio_intake.review_text_rights(
        words,
        digest=rights.text_digest(words),
        phrase_flags=screen_text_for_rights(words, subject="post"),
        call_context=rules.RIGHTS_CALL,
        content_type=content_type,
    )
    return {
        "read": review.checked_by == rights.CHECKED_BY_MODEL,
        "found": [
            *({"name": flag.name, "reason": flag.reason} for flag in review.flags),
            *({"name": "", "reason": text} for text in review.phrase_flags),
        ],
    }


@activity.step("AUDIENCE", doing="writing titles, descriptions and hashtags")
async def suggest(settings: Any, production_id: str, wish: str = "") -> dict[str, Any]:
    """Suggest what to publish the film with, and keep it as ``metadata.publishing``.

    Call it inside ``with_vault``.
    """
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] not in STATUSES:
        raise ProductionError("titles and hashtags are suggested once the film is finished")
    brief, _issues = normalize_brief(
        {"title": production["title"], **(production.get("brief") or {})}
    )
    platforms = rules.platforms_for(brief.platforms)
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    before = (production.get("metadata") or {}).get("publishing") or {}
    now = datetime.now(UTC)
    raw, model = await studio_direction.searching_call(
        rules.AGENT_ID,
        rules.build_prompt(
            brief,
            plan,
            platforms,
            today=now.date().isoformat(),
            wish=wish,
            before=[one["title"] for one in before.get("titles") or []],
        ),
        rules.CALL,
    )
    advice = rules.parse(raw, platforms)
    if advice is None:
        raise ProductionError("no model gave usable suggestions; try it again")
    report = {
        "at": now.isoformat(),
        "model": model,
        "wish": wish,
        **advice,
        "legal": await _legal(rules.words_of(advice), brief.content_type),
    }
    await asyncio.to_thread(
        lambda: sp.update_production(settings, production_id, metadata={"publishing": report})
    )
    return {"production_id": production_id, "publishing": report}
