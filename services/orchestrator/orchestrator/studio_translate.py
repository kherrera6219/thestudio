"""studio_translate.py: subtitles and a dubbed narrator for a film that was cut.

A language is made after the cut and changes nothing in the film itself. The lines are
translated once and kept, so making a language again after a new cut pays only for lines that
changed. Rules are in ``studio/translate.py``.
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final

from . import (
    job_stop,
    render_client,
    storage_assets,
    studio_editor_export,
    studio_generation,
    studio_intake,
    studio_media,
    studio_render,
    studio_timeline,
    work_pools,
)
from . import storage_productions as sp
from .studio import activity, edit, narration
from .studio import translate as rules
from .studio.brief import normalize_brief
from .studio.media_providers import MediaKind, MediaProviderRegistry, MediaRequest
from .studio.production_records import ProductionError
from .studio_sound import _job

SUBTITLE_STATUSES: Final[frozenset[str]] = frozenset({"in_production", "in_review", "delivered"})
SRT: Final[str] = "application/x-subrip"
MAX_PARALLEL: Final[int] = 4


async def _translated(
    lines: list[dict[str, Any]], wanted: rules.Language, title: str, saved: Any
) -> dict[str, str]:
    texts = rules.still_good(lines, saved)
    new = [line for line in lines if line["id"] not in texts]
    for start in range(0, len(new), rules.BATCH):
        batch = new[start : start + rules.BATCH]
        raw, _model = await studio_intake._call_json(
            rules.AGENT_ID, rules.build_prompt(batch, wanted, title), rules.CALL
        )
        found = rules.parse(raw, batch)
        if found is None:
            raise ProductionError("no model gave a whole translation; try it again")
        texts |= found
    return texts


async def _keep_subtitles(
    settings: Any, production_id: str, wanted: rules.Language, cues: list[dict[str, Any]]
) -> str:
    body = studio_editor_export.captions(cues).encode("utf-8")
    saved = await work_pools.media(
        studio_media.put, settings, production_id, "caption", body, SRT, "srt"
    )
    asset = await asyncio.to_thread(
        functools.partial(
            storage_assets.record_asset,
            settings,
            production_id,
            kind="caption",
            uri=saved["uri"],
            role=f"subtitles-{wanted.code}",
            content_digest=saved["digest"],
            mime_type=SRT,
            metadata={"language": wanted.code, "bytes": saved["bytes"]},
        )
    )
    return str(asset["asset_id"])


def _spoken_before(film: studio_render.Film, code: str, voice: str) -> dict[str, dict[str, Any]]:
    """The newest line of each shot in this language and voice. The assets are newest first."""
    found: dict[str, dict[str, Any]] = {}
    for asset in film.assets:
        meta = asset.get("metadata") or {}
        if asset.get("role") != rules.DUB_ROLE or not str(asset["uri"]).startswith("s3://"):
            continue
        if meta.get("language") == code and meta.get("voice") == voice:
            found.setdefault(str(asset["shot_id"]), asset)
    return found


async def _speak(
    settings: Any,
    production: Mapping[str, Any],
    film: studio_render.Film,
    wanted: rules.Language,
    texts: Mapping[str, str],
    registry: MediaProviderRegistry,
    vault: dict[str, str],
) -> tuple[list[dict[str, Any]], list[Any]]:
    """Every narrated line in the other language, and what went wrong."""
    pid = str(production["production_id"])
    raw_brief = production.get("brief") or {}
    voice = narration.narrator_voice(raw_brief)
    brief = normalize_brief({"title": production["title"], **raw_brief})[0]
    before = _spoken_before(film, wanted.code, voice)
    gate = asyncio.Semaphore(MAX_PARALLEL)

    async def line(shot_id: str) -> tuple[Any, Any]:
        old = before.get(shot_id)
        if old and old["metadata"].get("text") == texts[shot_id]:
            return old, None
        async with gate:
            return await _job(
                settings,
                registry,
                pid,
                MediaRequest(
                    kind=MediaKind.VOICE,
                    prompt=texts[shot_id],
                    duration_s=narration.spoken_seconds(texts[shot_id]),
                    options={
                        "voice": voice,
                        "delivery": f"{narration.delivery(brief)}, in {wanted.name}",
                    },
                ),
                vault,
                role=rules.DUB_ROLE,
                shot_id=shot_id,
                metadata={
                    "cue": "narration",
                    "text": texts[shot_id],
                    "voice": voice,
                    "language": wanted.code,
                },
            )

    done = await job_stop.all_done(*(line(shot_id) for shot_id in _narrated(film)))
    return [a for a, _ in done if a is not None], [p for a, p in done if a is None]


def _narrated(film: studio_render.Film) -> list[str]:
    """The shots in which the narrator speaks."""
    return [
        str(a["shot_id"])
        for a in film.voice
        if a.get("kind") == "voice" and a.get("role") == narration.NARRATION_ROLE
    ]


async def _dubbed_masters(
    settings: Any,
    production: dict[str, Any],
    film: studio_render.Film,
    cut: edit.Cut,
    wanted: rules.Language,
    spoken: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Each shape of the film with the new narrator in place of the first one."""
    voice = [a for a in film.voice if a.get("role") != narration.NARRATION_ROLE] + spoken
    dubbed = studio_render.with_voice(film, cut, voice)
    render = studio_render.renderer(
        settings,
        production,
        render_client.default_client(),
        dubbed,
        wanted.style,
        wanted.drawable,
        studio_render.last_revision(film),
    )
    return [
        await render(
            cut,
            platform,
            role=f"{platform.key}-{wanted.code}",
            voice=voice,
            extra_metadata={"language": wanted.code},
        )
        for platform in edit.masters_for(film.platforms)
    ]


def _long_lines(film: studio_render.Film, spoken: list[dict[str, Any]]) -> list[str]:
    seconds = {i.shot_id: i.duration_s for i in film.cut.items}
    return [
        str(a["shot_id"])
        for a in spoken
        if narration.runs_long(a.get("duration_s"), seconds.get(str(a["shot_id"]), 0.0))
    ]


@activity.step("TITLES", doing="making the film in another language")
async def make_language(
    settings: Any, production_id: str, code: str, *, dub: bool, vault: dict[str, str]
) -> dict[str, Any]:
    """Subtitles in one language and, with ``dub``, masters with the narrator speaking it.

    Call it inside ``with_vault``.
    """
    wanted = rules.language(code)
    production, film = await studio_timeline.film_of(settings, production_id)
    if production["status"] not in SUBTITLE_STATUSES:
        raise ProductionError("other languages are made once the film has been cut")
    if dub and production["status"] not in edit.RENDERABLE_STATUSES:
        raise ProductionError(
            "the film is finished, so only subtitles can still be added; dub it before you approve"
        )
    narrated = _narrated(film)
    if dub and not narrated:
        raise ProductionError(
            "this film has no narrator; its characters speak inside the clips, so only "
            "subtitles can be made"
        )
    lines = rules.spoken_lines(film.cut, narrated)
    if not lines:
        raise ProductionError("nobody speaks in this film, so there is nothing to translate")
    languages = dict((production.get("metadata") or {}).get("languages") or {})
    texts = await _translated(
        lines, wanted, str(production["title"]), (languages.get(code) or {}).get("lines")
    )
    cut = rules.in_language(film.cut, texts)
    cues = edit.caption_cues(cut, wanted.style)
    report: dict[str, Any] = {
        "language": code,
        "name": wanted.name,
        "at": datetime.now(UTC).isoformat(),
        "lines": {str(x["id"]): {"source": x["text"], "text": texts[x["id"]]} for x in lines},
        "subtitles_asset_id": await _keep_subtitles(settings, production_id, wanted, cues),
        "masters": [],
        "problems": [],
        "long_lines": [],
        "in_the_clips": sum(1 for x in lines if not x["narrator"]),
    }
    # What was translated is kept, whatever happens to the voice.
    await _save(settings, production_id, languages, report)
    if dub:
        registry = studio_generation.registry_for(vault)
        spoken, report["problems"] = await _speak(
            settings, production, film, wanted, texts, registry, vault
        )
        report["long_lines"] = _long_lines(film, spoken)
        # A film in which the narrator falls silent is worse than none.
        if not report["problems"]:
            report["masters"] = await _dubbed_masters(
                settings, production, film, cut, wanted, spoken
            )
        await _save(settings, production_id, languages, report)
    return {"production_id": production_id, "made": report}


async def _save(
    settings: Any, production_id: str, languages: dict[str, Any], report: dict[str, Any]
) -> None:
    kept = {**languages, report["language"]: report}
    await asyncio.to_thread(
        lambda: sp.update_production(settings, production_id, metadata={"languages": kept})
    )
