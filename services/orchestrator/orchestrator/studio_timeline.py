"""studio_timeline.py: the timeline of a finished cut, read and saved for a person.

Saving changes nothing that was filmed. The next render cuts the film that way, which only the
render worker does, so it is free (``studio/timeline.py`` holds the rules).
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from . import storage_productions as sp
from . import studio_intake, studio_render
from .studio import edit
from .studio import timeline as rules
from .studio.production_records import ProductionError


async def film_of(settings: Any, production_id: str) -> tuple[dict[str, Any], studio_render.Film]:
    """A film that was cut once, and what the next cut is made of."""
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if not (production.get("metadata") or {}).get("render"):
        raise ProductionError("the timeline opens once the film has been cut for the first time")
    return production, await studio_render.gather(settings, production, allow_gaps=True)


def _repair_price() -> Callable[[float], float | None]:
    rates = studio_intake.studio_rates()
    return lambda length_s: rules.repair_price(length_s, rates)


def _state(production: Mapping[str, Any], film: studio_render.Film) -> dict[str, Any]:
    saved = (production.get("metadata") or {}).get("timeline") or {}
    music = rules.music_of(saved)
    return {
        "production_id": production["production_id"],
        "editable": production["status"] in edit.RENDERABLE_STATUSES,
        "changed": bool(saved),
        "duration_s": film.cut.duration_s,
        "items": rules.describe(film.cut, film.plan, film.assets, repair_usd=_repair_price()),
        "gaps": film.cut.gaps,
        "music": {"there": film.music is not None, "level_db": music.level_db, "duck": music.duck},
        "warnings": rules.warnings(film.cut, film.voice),
    }


async def state(settings: Any, production_id: str) -> dict[str, Any]:
    """The timeline as the film would be cut now."""
    return _state(*await film_of(settings, production_id))


async def save(
    settings: Any,
    production_id: str,
    items: Sequence[Mapping[str, Any]],
    music: Mapping[str, Any],
) -> dict[str, Any]:
    """Keep the person's timeline; with no ``items`` the studio's own cut comes back."""
    production, film = await film_of(settings, production_id)
    if production["status"] not in edit.RENDERABLE_STATUSES:
        raise ProductionError(f"a {production['status']} production cannot be cut again")
    timeline: dict[str, Any] = {}
    if items:
        timeline = {
            "at": datetime.now(UTC).isoformat(),
            "items": rules.check(items, film.cut, film.plan, film.assets),
            "music": dict(music),
        }
    production = {**production, "metadata": {**production["metadata"], "timeline": timeline}}
    changed = await studio_render.gather(settings, production, allow_gaps=True)
    _check_length(changed)
    await asyncio.to_thread(
        functools.partial(
            sp.update_production, settings, production_id, metadata={"timeline": timeline}
        )
    )
    return _state(production, changed)


def _check_length(film: studio_render.Film) -> None:
    for platform in edit.masters_for(film.platforms):
        most = platform.max_duration_s
        if most and film.cut.duration_s > most:
            raise ProductionError(
                f"the film would last {film.cut.duration_s:g} seconds; "
                f"{platform.label} takes {most:g} at most"
            )
