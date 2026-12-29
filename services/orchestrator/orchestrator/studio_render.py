"""studio_render.py — render and assembly (build-out PR 7).

Collects the cut (``studio/edit.py``), sends each master's spec and the input
files to the isolated render worker (``services/render-worker``), stores the
masters and their captions, runs the technical check on the worker's
measurements and moves a passing production into review. Screening decisions
(approve or send back with notes) are recorded here too.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import json
import tempfile
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from shared_runtime import flags

from . import (
    job_stop,
    render_client,
    storage_assets,
    storage_shots,
    storage_takes,
    studio_media,
    work_pools,
)
from . import storage_productions as sp
from .studio import activity, art, edit, episode, feature, progress, provenance, sound, spotting
from .studio import shoot as shoot_rules
from .studio import timeline as timeline_rules
from .studio.brief import ProductionBrief, normalize_brief
from .studio.platform_specs import get_platform_spec
from .studio.production_records import ProductionError

# ``_render_master`` with everything that is the same for each of a film's masters.
type _Render = Callable[..., Awaitable[dict[str, Any]]]

# The Colorist evens out color drift between shots of one place; set to 0 to turn it off.
COLOR_MATCH_ENV = "STUDIO_COLOR_MATCH"


def color_match_on() -> bool:
    return flags.is_on(COLOR_MATCH_ENV)


def _audio_beds(
    assets: list[dict[str, Any]], cut: edit.Cut
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    real = [a for a in assets if str(a.get("uri") or "").startswith("s3://")]
    music = max(
        (a for a in real if a.get("kind") == "music"),
        key=lambda a: str(a.get("created_at") or ""),
        default=None,
    )
    shots = {i.shot_id for i in cut.items}
    # The newest voice line of each shot in the cut.
    latest: dict[str, dict[str, Any]] = {}
    effects: dict[str, list[dict[str, Any]]] = {}
    for asset in real:
        meta = asset.get("metadata") or {}
        if meta.get("dropped") or meta.get("language"):
            continue  # a line the user's notes removed, or one in another language
        if asset.get("shot_id") not in shots:
            continue
        sid = str(asset["shot_id"])
        if asset.get("kind") == "sfx":
            effects.setdefault(sid, []).append(asset)
        elif asset.get("kind") == "voice":
            current = latest.get(sid)
            if current is None or str(asset.get("created_at")) > str(current.get("created_at")):
                latest[sid] = asset
    by_id = {str(a["asset_id"]): a for a in assets}
    heard = [e for i in cut.items for e in _effects_of(i, effects.get(i.shot_id, []), by_id)]
    return music, [*latest.values(), *heard]


def _effects_of(
    item: edit.CutItem, made: list[dict[str, Any]], by_id: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The effects of one shot: those of its newest spotting, each cue once.

    A timed sound belongs to the clip it was found in, so it goes when another take plays.
    """

    def meta(asset: dict[str, Any]) -> dict[str, Any]:
        return asset.get("metadata") or {}

    made = sorted(made, key=lambda a: str(a.get("created_at") or ""))
    if not made:
        return []
    newest = str(meta(made[-1]).get("spotting") or "")
    clips = spotting.versions(by_id.get(item.asset_id) or {"asset_id": item.asset_id}, by_id)
    cues = {
        sound.cue_key(meta(asset)): asset
        for asset in made
        if str(meta(asset).get("spotting") or "") == newest
        and (meta(asset).get("cue") != spotting.MOMENT or meta(asset).get("clip_asset_id") in clips)
        and edit.is_heard(item, asset)
    }
    return list(cues.values())


async def _render_to_file(
    settings: Any,
    client: render_client.RenderClient,
    spec: dict[str, Any],
    sources: dict[str, str],
    cache: dict[str, str] | None,
    path: str,
) -> dict[str, Any]:
    """Have the worker render ``spec`` and put the master at ``path``."""
    staged = getattr(client, "render_staged", None)
    if staged is not None:
        return cast(
            "dict[str, Any]",
            await staged(spec, sources, functools.partial(studio_media.load_bytes, settings), path),
        )
    cache = cache if cache is not None else {}
    for name, uri in sources.items():
        if name not in cache:
            data = await work_pools.media(studio_media.load_bytes, settings, uri)
            cache[name] = base64.b64encode(data).decode("ascii")
    result = await client.render({"spec": spec, "inputs": {n: cache[n] for n in sources}})
    await work_pools.media(Path(path).write_bytes, base64.b64decode(result["master_b64"]))
    return result


async def _store_manifest(
    settings: Any,
    production_id: str,
    draft: dict[str, Any],
    manifest: dict[str, Any],
    tags: dict[str, Any],
) -> dict[str, Any]:
    """Store the provenance manifest; return what the master's record says about it."""
    body = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
    saved = await work_pools.media(
        studio_media.put, settings, production_id, "provenance", body, "application/json", "json"
    )
    return {
        "manifest_sha256": provenance.manifest_digest(manifest),
        "manifest_uri": saved["uri"],
        "ai_generated": True,
        "disclosure": draft["disclosure"],
        "ingredients": draft["ingredients"],
        "embedded_tags": tags,
        "c2pa_signed": manifest["c2pa_signed"],
        "c2pa": manifest["c2pa"],
    }


async def _store_captions(
    settings: Any, production_id: str, role: str, platform: Any, captions: Any
) -> str | None:
    """Store the captions as a file of their own; return its asset id."""
    if not captions:
        return None
    saved = await work_pools.media(
        studio_media.put,
        settings,
        production_id,
        "caption",
        str(captions).encode("utf-8"),
        "application/x-subrip",
        "srt",
    )
    asset = await asyncio.to_thread(
        functools.partial(
            storage_assets.record_asset,
            settings,
            production_id,
            kind="caption",
            uri=saved["uri"],
            role=role,
            content_digest=saved["digest"],
            mime_type="application/x-subrip",
            metadata={"platform": platform.key, "bytes": saved["bytes"]},
        )
    )
    return str(asset["asset_id"])


async def _render_master(
    settings: Any,
    production: dict[str, Any],
    client: render_client.RenderClient,
    cut: edit.Cut,
    platform: Any,
    *,
    role: str,
    inputs: dict[str, str],
    cache: dict[str, str] | None = None,
    ingredients: list[dict[str, Any]],
    music: dict[str, Any] | None,
    voice: list[dict[str, Any]],
    chapters: list[dict[str, Any]] | None = None,
    extra_metadata: dict[str, Any] | None = None,
    style: edit.CaptionStyle = edit.PLAIN_CAPTIONS,
    drawable: bool = True,
    revision: int = 1,
) -> dict[str, Any]:
    """Render, measure, label and store one master; return its summary."""
    production_id = production["production_id"]
    job_stop.check()
    cues = edit.caption_cues(cut, style)
    level = timeline_rules.music_of((production.get("metadata") or {}).get("timeline"))
    spec = edit.render_spec(
        cut,
        platform,
        cues=cues,
        music=music,
        voice=voice,
        color_match=color_match_on(),
        music_level_db=level.level_db,
        duck=level.duck,
    )
    # Letters the worker's font does not have would show as boxes.
    spec["burn_captions"] = spec["burn_captions"] and drawable
    if chapters:
        spec["chapters"] = chapters
    names = {c["name"] for c in spec["clips"]}
    names |= {v["name"] for v in spec.get("voice") or []}
    if spec.get("music"):
        names.add(spec["music"]["name"])
    draft = provenance.ingredients_manifest(production, platform.key, ingredients)
    tags = provenance.embedded_tags(draft)
    spec["metadata"] = tags
    spec["c2pa"] = provenance.c2pa_block(draft, tags)
    sources = {n: uri for n, uri in inputs.items() if n in names}
    with tempfile.TemporaryDirectory(prefix="studio-master-") as scratch:
        master_path = str(Path(scratch) / "master.mp4")
        # A render costs nothing, so a stop does not wait for it.
        result = await job_stop.unless_stopped(
            _render_to_file(settings, client, spec, sources, cache, master_path)
        )
        stored = await work_pools.media(
            studio_media.put_file,
            settings,
            production_id,
            "master",
            master_path,
            "video/mp4",
            "mp4",
        )
    measurements = dict(result.get("measurements") or {})
    captioned = bool(result.get("captions_burned"))
    issues = edit.technical_check(
        platform, measurements, captioned=captioned or not cues or not drawable
    )
    if chapters and len(measurements.get("chapters") or []) != len(chapters):
        issues.append(f"{platform.label}: chapter markers missing from the master")
    manifest = provenance.final_manifest(
        draft, master_sha256=str(stored["digest"]), embedded=tags, c2pa=result.get("c2pa")
    )
    record = await _store_manifest(settings, production_id, draft, manifest, tags)
    issues += provenance.check_master(
        {"metadata": {"provenance": record, "measurements": measurements}}
    )
    captions_asset_id = await _store_captions(
        settings, production_id, role, platform, result.get("captions_srt")
    )
    asset = await asyncio.to_thread(
        functools.partial(
            storage_assets.record_asset,
            settings,
            production_id,
            kind="master",
            uri=stored["uri"],
            role=role,
            content_digest=stored["digest"],
            mime_type="video/mp4",
            duration_s=measurements.get("duration_s"),
            width=measurements.get("width"),
            height=measurements.get("height"),
            provider="render-worker",
            model="ffmpeg",
            cost_usd=0,
            metadata={
                "platform": platform.key,
                "revision": revision,
                "aspect_ratio": platform.aspect_ratio,
                "measurements": measurements,
                "technical_issues": issues,
                "captions_burned": captioned,
                "captions_too_fast": edit.hard_to_read(cues, style),
                "captions_asset_id": captions_asset_id,
                "shots": [i.shot_id for i in cut.items],
                "shot_seconds": [i.duration_s for i in cut.items],
                "stills": [i.shot_id for i in cut.items if i.still],
                "render_seconds": result.get("render_seconds"),
                "color_matched_shots": int(result.get("color_matched") or 0),
                "bytes": stored["bytes"],
                "provenance": record,
                **({"chapters": chapters} if chapters else {}),
                **(extra_metadata or {}),
            },
        )
    )
    return {
        "asset_id": asset["asset_id"],
        "platform": platform.key,
        "role": role,
        "aspect_ratio": platform.aspect_ratio,
        "duration_s": measurements.get("duration_s"),
        "integrated_lufs": measurements.get("integrated_lufs"),
        "issues": issues,
        "passed": not issues,
    }


def _voice_for(voice: list[dict[str, Any]], shot_ids: Iterable[str]) -> list[dict[str, Any]]:
    shots = set(shot_ids)
    return [v for v in voice if v.get("shot_id") in shots]


async def _render_cutdowns(
    render: _Render,
    plan: list[dict[str, Any]],
    cut: edit.Cut,
    voice: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """The short vertical versions of an episode or feature."""
    vertical = get_platform_spec(episode.CUTDOWN_PLATFORM)
    cutdowns: list[dict[str, Any]] = []
    for planned in episode.plan_cutdowns(plan, cut):
        summary = await render(
            planned.cut,
            vertical,
            role=planned.key,
            voice=_voice_for(voice, (i.shot_id for i in planned.cut.items)),
            extra_metadata={"cutdown": planned.to_dict()},
        )
        cutdowns.append({**summary, "label": planned.label})
    return cutdowns


async def _render_acts(
    render: _Render,
    cut: edit.Cut,
    acts: list[feature.Act],
    chapters: list[episode.Chapter],
    platform: Any,
    voice: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Each act of a feature as its own master, for its own screening."""
    masters: list[dict[str, Any]] = []
    for act in acts:
        inside = feature.act_chapters(chapters, act)
        summary = await render(
            feature.act_cut(cut, act),
            platform,
            role=act.role,
            voice=_voice_for(voice, act.shot_ids),
            chapters=episode.render_markers(inside) if len(inside) > 1 else None,
            extra_metadata={"act": act.to_dict()},
        )
        masters.append({**summary, "act": act.number, "title": act.title})
    return masters


async def _render_trailer(
    render: _Render,
    plan: list[dict[str, Any]],
    cut: edit.Cut,
    acts: list[feature.Act],
    platform: Any,
    voice: list[dict[str, Any]],
) -> dict[str, Any] | None:
    planned = feature.plan_trailer(plan, cut, acts)
    if planned is None:
        return None
    summary = await render(
        planned.cut,
        platform,
        role=feature.TRAILER_ROLE,
        voice=_voice_for(voice, (i.shot_id for i in planned.cut.items)),
        extra_metadata={"trailer": planned.to_dict()},
    )
    return {**summary, **planned.to_dict()}


@dataclass(frozen=True)
class Film:
    """What a production's masters are made of."""

    brief: ProductionBrief
    platforms: list[str]
    plan: list[dict[str, Any]]
    assets: list[dict[str, Any]]
    cut: edit.Cut
    music: dict[str, Any] | None
    voice: list[dict[str, Any]]

    @property
    def sounds_and_pictures(self) -> list[tuple[str, str]]:
        """The asset id and uri of everything the full cut uses."""
        sounds = ([self.music] if self.music else []) + self.voice
        return [(i.asset_id, i.uri) for i in self.cut.items] + [
            (a["asset_id"], a["uri"]) for a in sounds
        ]


@dataclass
class _Made:
    """The masters of one render."""

    chapters: list[episode.Chapter]
    acts: list[feature.Act]
    masters: list[dict[str, Any]]
    cutdowns: list[dict[str, Any]] = field(default_factory=list)
    act_masters: list[dict[str, Any]] = field(default_factory=list)
    trailer: dict[str, Any] | None = None

    @property
    def passed(self) -> bool:
        trailer = [self.trailer] if self.trailer else []
        return all(m["passed"] for m in self.masters + self.cutdowns + self.act_masters + trailer)


async def gather(settings: Any, production: dict[str, Any], *, allow_gaps: bool) -> Film:
    production_id = production["production_id"]
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    selected = await asyncio.to_thread(storage_takes.selected_assets, settings, production_id, plan)
    cut = edit.build_cut(plan, assets, selected_assets=selected)
    saved = (production.get("metadata") or {}).get("timeline")
    cut = timeline_rules.apply(cut, saved, plan, assets)
    if not cut.items:
        raise ProductionError("nothing to render: no shot has a stored clip or frame")
    if cut.gaps and not allow_gaps:
        raise ProductionError(f"shots without footage: {', '.join(cut.gaps)}")
    asked = production.get("brief") or {}
    brief, _ = normalize_brief({"title": production.get("title"), **asked})
    music, voice = _audio_beds(assets, cut)
    return Film(brief, list(asked.get("platforms") or []), plan, assets, cut, music, voice)


def _input_files(sources: list[tuple[str, str]]) -> dict[str, str]:
    """Input name to stored uri. Files are read when a master needs them, one at a time."""
    inputs: dict[str, str] = {}
    for asset_id, uri in sources:
        inputs.setdefault(edit.input_name(asset_id, uri), uri)
    return inputs


def _ingredients(film: Film) -> list[dict[str, Any]]:
    """Every asset behind the film, for its provenance: what is in it, and its references."""
    by_id = {a["asset_id"]: a for a in film.assets}
    used = [by_id[asset_id] for asset_id, _ in film.sounds_and_pictures if asset_id in by_id]
    used += [
        a
        for a in film.assets
        if a.get("role") in shoot_rules.REFERENCE_ROLES and not art.is_replaced(a)
    ]
    return list({a["asset_id"]: a for a in used}.values())


def last_revision(film: Film) -> int:
    """Which render the newest masters are from; 0 before the first."""
    found = [(a.get("metadata") or {}) for a in film.assets if a.get("kind") == "master"]
    return max((int(meta.get("revision") or 0) for meta in found), default=0)


def with_voice(film: Film, cut: edit.Cut, voice: list[dict[str, Any]]) -> Film:
    """The same film with other lines, spoken by ``voice``."""
    known = {a["asset_id"] for a in film.assets}
    assets = film.assets + [a for a in voice if a["asset_id"] not in known]
    return replace(film, cut=cut, voice=voice, assets=assets)


def renderer(
    settings: Any,
    production: dict[str, Any],
    client: render_client.RenderClient,
    film: Film,
    style: edit.CaptionStyle = edit.PLAIN_CAPTIONS,
    drawable: bool = True,
    revision: int = 1,
) -> _Render:
    """Makes any master of one film."""
    return functools.partial(
        _render_master,
        settings,
        production,
        client,
        inputs=_input_files(film.sounds_and_pictures),
        cache={},
        ingredients=_ingredients(film),
        music=film.music,
        style=style,
        drawable=drawable,
        revision=revision,
    )


async def _render_all(render: _Render, film: Film) -> _Made:
    """The masters of every platform first, then what longer films get besides."""
    plan, cut, voice = film.plan, film.cut, film.voice
    chaptered = episode.uses_chapters(film.brief)
    chapters = episode.youtube_chapters(episode.chapters_for_cut(plan, cut)) if chaptered else []
    markers = episode.render_markers(chapters) if len(chapters) > 1 else None
    wanted = edit.masters_for(film.platforms)
    made = _Made(
        chapters,
        feature.acts_for_cut(plan, cut) if feature.uses_acts(film.brief) else [],
        [
            await render(cut, platform, role=platform.key, voice=voice, chapters=markers)
            for platform in wanted
        ],
    )
    if chaptered:
        made.cutdowns = await _render_cutdowns(render, plan, cut, voice)
    if feature.uses_acts(film.brief):
        wide = next((m for m in wanted if m.width >= m.height), wanted[0])
        made.act_masters = await _render_acts(render, cut, made.acts, chapters, wide, voice)
        made.trailer = await _render_trailer(render, plan, cut, made.acts, wide, voice)
    return made


def _report(film: Film, made: _Made) -> dict[str, Any]:
    """What the production keeps about its newest render."""
    report: dict[str, Any] = {
        "status": "in_review" if made.passed else "failed_technical_check",
        "rendered_at": datetime.now(UTC).isoformat(),
        "duration_s": film.cut.duration_s,
        "gaps": film.cut.gaps,
        "stills": [i.shot_id for i in film.cut.items if i.still],
        "masters": made.masters,
    }
    if episode.uses_chapters(film.brief):
        report["chapters"] = [c.to_dict() for c in made.chapters]
        report["chapter_lines"] = episode.chapter_lines(made.chapters)
        report["chapter_issues"] = episode.chapter_issues(made.chapters)
        report["cutdowns"] = made.cutdowns
    if made.acts:
        report["acts"] = [
            {**a.to_dict(), "master": m} for a, m in zip(made.acts, made.act_masters, strict=True)
        ]
        report["trailer"] = made.trailer
    return report


@activity.step(
    "POST_SUPERVISOR",
    "EDITOR",
    "COLORIST",
    "TITLES",
    "RENDER_WRANGLER",
    "TECHNICAL_QC",
    "PACKAGER",
    doing="cutting the film together",
    usual_s=progress.usual_s(progress.RENDER),
)
async def run_render(
    settings: Any,
    production_id: str,
    *,
    client: render_client.RenderClient | None = None,
    allow_gaps: bool = False,
) -> dict[str, Any]:
    """Render every master the brief's platforms need and move the cut to review.

    Episodes and features (build-out PR 12) also get chapter markers in their
    masters and two vertical cutdowns.
    """
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] not in edit.RENDERABLE_STATUSES:
        raise ProductionError(f"a {production['status']} production cannot be rendered")
    client = client or render_client.default_client()
    film = await gather(settings, production, allow_gaps=allow_gaps)
    render = renderer(settings, production, client, film, revision=last_revision(film) + 1)
    made = await _render_all(render, film)
    report = _report(film, made)
    target = "in_review" if made.passed and production["status"] == "in_production" else None
    await asyncio.to_thread(
        lambda: sp.update_production(
            settings, production_id, status=target, metadata={"render": report}
        )
    )
    return report
