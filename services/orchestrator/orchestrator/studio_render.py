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
import hashlib
import json
import logging
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, cast

from shared_runtime import config, flags

from . import job_stop, own_calls, sample_mode, storage_audit, studio_files, work_pools
from . import storage_productions as sp
from .http_outcomes import asked_wait_seconds
from .studio import activity, art, edit, episode, feature, provenance, routing
from .studio import shoot as shoot_rules
from .studio.brief import normalize_brief
from .studio.platform_specs import get_platform_spec
from .studio.production_records import ProductionError

LOGGER = logging.getLogger(__name__)

RENDER_URL_ENV = "STUDIO_RENDER_URL"
RENDER_KEY_ENV = "RENDER_WORKER_API_KEY"
# The Colorist evens out color drift between shots of one place; set to 0 to turn it off.
COLOR_MATCH_ENV = "STUDIO_COLOR_MATCH"


# How long a film waits while others are rendered. A long film takes up to half an hour.
MAX_TURN_WAIT_S = 4 * 3600.0
# The worker kills FFmpeg and clears the files within five seconds.
DELETE_TIMEOUT_S = 10.0


class RenderUnavailable(RuntimeError):
    """No render worker is configured, or it could not be reached."""

    api_code = "render_worker_unavailable"


class RenderFailed(RuntimeError):
    """The render worker refused or failed the job."""

    api_code = "render_failed"


class UnreadableMedia(RenderFailed):
    """The worker could not read a file it was given, so trying again won't help."""


class MissingMedia(ProductionError):
    """A stored file is gone from object storage."""


class RenderClient(Protocol):
    async def render(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    async def keyframes(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class HttpRenderClient:
    """Posts jobs to the render worker over HTTP."""

    def __init__(
        self, base_url: str, *, api_key: str = "", timeout_s: float = 1900.0, transport: Any = None
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.transport = transport

    @asynccontextmanager
    async def _calling(self, what: str) -> AsyncIterator[tuple[Any, dict[str, str]]]:
        """A client for the worker, and the headers of each request to it."""
        import httpx

        key = {"x-api-key": self.api_key} if self.api_key else {}
        with own_calls.calling("render-worker", what, key) as headers:
            async with httpx.AsyncClient(
                timeout=self.timeout_s, transport=self.transport
            ) as client:
                yield client, headers

    async def version(self, timeout_s: float) -> str:
        """The version of a worker that is ready; ``RenderUnavailable`` when it is not."""
        import httpx

        try:
            async with self._calling("/readyz") as (client, headers):
                answer = await client.get(
                    f"{self.base_url}/readyz", headers=headers, timeout=timeout_s
                )
        except httpx.HTTPError as exc:
            raise RenderUnavailable(f"render worker unreachable: {exc}") from exc
        if answer.status_code != 200:
            raise RenderUnavailable(f"render worker answered {answer.status_code}")
        return str(answer.json().get("version") or "")

    async def render(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/render", payload)

    async def keyframes(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Sample keyframes and sound measurements from one clip (Creative QC)."""
        return await self._post("/keyframes", payload)

    async def sample_clip(self, clip: dict[str, Any]) -> bytes:
        """One labelled test-pattern clip (sample mode only)."""
        made = await self._post("/sample-clip", clip)
        return base64.b64decode(made["clip_b64"])

    async def render_staged(
        self,
        spec: dict[str, Any],
        sources: dict[str, str],
        load: Callable[[str], bytes],
        out_path: str,
    ) -> dict[str, Any]:
        """Render through a staged job: upload each input on its own, render, download.

        Neither side holds the whole film: inputs go one file at a time (``load``
        reads one asset), and the master streams to ``out_path``. The job is
        removed afterwards, whatever happened. While another film has the worker, this
        one asks again.
        """
        import httpx

        try:
            async with self._calling("a staged render") as (client, headers):
                opened = await client.post(f"{self.base_url}/jobs", headers=headers)
                _raise_for(opened)
                job = f"{self.base_url}/jobs/{opened.json()['job_id']}"
                try:
                    for name, uri in sources.items():
                        data = await work_pools.media(load, uri)
                        sent = await client.put(
                            f"{job}/inputs/{name}", content=data, headers=headers
                        )
                        _raise_for(sent)
                    answer_s = float(opened.json().get("render_answer_s") or self.timeout_s)
                    result = await _in_turn(
                        lambda: client.post(
                            f"{job}/render", json={"spec": spec}, headers=headers, timeout=answer_s
                        )
                    )
                    digest = hashlib.sha256()
                    async with client.stream("GET", f"{job}/master", headers=headers) as response:
                        if response.status_code >= 400:
                            await response.aread()
                            _raise_for(response)
                        with open(out_path, "wb") as out:  # noqa: ASYNC230 - local temp file
                            async for chunk in response.aiter_bytes(1024 * 1024):
                                out.write(chunk)
                                digest.update(chunk)
                    if result.get("sha256") and result["sha256"] != digest.hexdigest():
                        raise RenderFailed("the downloaded master does not match the rendered one")
                    return result
                finally:
                    # Cancelled (a stop, a shutdown), this also ends the worker's FFmpeg.
                    try:
                        await client.delete(job, headers=headers, timeout=DELETE_TIMEOUT_S)
                    except httpx.HTTPError:  # pragma: no cover - the worker sweeps old jobs
                        LOGGER.warning("could not remove render job %s", job)
        except httpx.HTTPError as exc:
            raise RenderUnavailable(f"render worker unreachable: {exc}") from exc

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        import httpx

        try:
            async with self._calling(path) as (client, headers):
                response = await client.post(
                    f"{self.base_url}{path}", json=payload, headers=headers
                )
        except httpx.HTTPError as exc:
            raise RenderUnavailable(f"render worker unreachable: {exc}") from exc
        _raise_for(response)
        return cast("dict[str, Any]", response.json())


async def _in_turn(ask: Callable[[], Awaitable[Any]]) -> dict[str, Any]:
    """Ask for a render until it is this one's turn."""
    until = time.monotonic() + MAX_TURN_WAIT_S
    while True:
        answer = await ask()
        wait = asked_wait_seconds(answer) if answer.status_code == 503 else None
        if wait is None or time.monotonic() + wait > until:
            _raise_for(answer)
            return cast("dict[str, Any]", answer.json())
        await asyncio.sleep(wait)


def _raise_for(response: Any) -> None:
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text[:300]
        message = f"render worker answered {response.status_code}: {detail}"
        raise (UnreadableMedia if response.status_code == 422 else RenderFailed)(message)


def default_client() -> HttpRenderClient:
    """The configured render worker, or RenderUnavailable."""
    url = config.text(RENDER_URL_ENV)
    if not url:
        raise RenderUnavailable(f"{RENDER_URL_ENV} is not set; start the render-worker service")
    return HttpRenderClient(url, api_key=config.text(RENDER_KEY_ENV))


def color_match_on() -> bool:
    return flags.is_on(COLOR_MATCH_ENV)


_key_of = studio_files.key_of


def load_bytes(settings: Any, uri: str) -> bytes:
    """Read an asset's bytes from object storage."""
    from . import object_store

    key = _key_of(uri)
    if not key:
        raise ProductionError(f"asset {uri} is not in object storage")
    data = object_store.get_object(settings, key)
    if not data:
        raise MissingMedia(f"asset {uri} is missing from object storage")
    return data


def open_media(settings: Any, uri: str, byte_range: str | None = None) -> Any:
    """Open an asset, or one range of it, to stream to a player."""
    from . import object_store

    key = _key_of(uri)
    if not key:
        raise ProductionError(f"asset {uri} is not in object storage")
    opened = object_store.open_object(settings, key, object_store.single_range(byte_range))
    if opened is None:
        raise MissingMedia(f"asset {uri} is missing from object storage")
    return opened


def _put(
    settings: Any, production_id: str, kind: str, body: bytes, mime: str, ext: str
) -> dict[str, Any]:
    from . import object_store, studio_storage

    try:
        studio_storage.check_size(kind, len(body))
    except studio_storage.rules.AssetTooLarge as exc:
        raise RenderFailed(str(exc)) from exc
    digest = hashlib.sha256(body).hexdigest()
    key = f"productions/{production_id}/{kind}/{digest[:24]}.{ext}"
    stored = object_store.put_object(
        settings, key, body, content_type=mime, metadata={"production": production_id}
    )
    return {
        "uri": f"s3://{stored['bucket']}/{stored['key']}",
        "digest": f"sha256:{digest}",
        "bytes": len(body),
    }


# Files up to this size are uploaded in one request; larger masters go multipart.
_INLINE_PUT_BYTES = 256 * 1024 * 1024


def _put_file(
    settings: Any, production_id: str, kind: str, path: str, mime: str, ext: str
) -> dict[str, Any]:
    """Store a file from disk without reading a large one into memory."""
    from . import object_store, studio_storage

    size = Path(path).stat().st_size
    if size <= _INLINE_PUT_BYTES:
        return _put(settings, production_id, kind, Path(path).read_bytes(), mime, ext)
    try:
        studio_storage.check_size(kind, size)
    except studio_storage.rules.AssetTooLarge as exc:
        raise RenderFailed(str(exc)) from exc
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    key = f"productions/{production_id}/{kind}/{digest.hexdigest()[:24]}.{ext}"
    stored = object_store.put_file(
        settings, key, path, content_type=mime, metadata={"production": production_id}
    )
    return {
        "uri": f"s3://{stored['bucket']}/{stored['key']}",
        "digest": f"sha256:{digest.hexdigest()}",
        "bytes": size,
    }


def _selected_assets(
    settings: Any, production_id: str, plan: list[dict[str, Any]]
) -> dict[str, str]:
    """The clip each shot uses: your selected take, else its model comparison's winner."""
    chosen: dict[str, str] = routing.comparison_winners(plan)
    for scene in plan:
        for shot in scene.get("shots") or []:
            take_id = shot.get("selected_take_id")
            if not take_id:
                continue
            for take in sp.list_takes(settings, production_id, shot["id"]):
                if take["take_id"] == take_id and take.get("asset_id"):
                    chosen[shot["id"]] = take["asset_id"]
    return chosen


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
    # The newest voice line and the newest sound effect of each shot in the cut.
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for asset in real:
        if (asset.get("metadata") or {}).get("dropped"):
            continue  # a line the user's notes removed
        if asset.get("kind") in {"voice", "sfx"} and asset.get("shot_id") in shots:
            slot = (str(asset["kind"]), str(asset["shot_id"]))
            current = latest.get(slot)
            if current is None or str(asset.get("created_at")) > str(current.get("created_at")):
                latest[slot] = asset
    return music, list(latest.values())


async def _render_to_file(
    settings: Any,
    client: RenderClient,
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
            await staged(spec, sources, functools.partial(load_bytes, settings), path),
        )
    cache = cache if cache is not None else {}
    for name, uri in sources.items():
        if name not in cache:
            data = await work_pools.media(load_bytes, settings, uri)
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
        _put, settings, production_id, "provenance", body, "application/json", "json"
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
        _put,
        settings,
        production_id,
        "caption",
        str(captions).encode("utf-8"),
        "application/x-subrip",
        "srt",
    )
    asset = await asyncio.to_thread(
        functools.partial(
            sp.record_asset,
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
    client: RenderClient,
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
) -> dict[str, Any]:
    """Render, measure, label and store one master; return its summary."""
    production_id = production["production_id"]
    job_stop.check()
    cues = edit.caption_cues(cut)
    spec = edit.render_spec(
        cut, platform, cues=cues, music=music, voice=voice, color_match=color_match_on()
    )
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
            _put_file, settings, production_id, "master", master_path, "video/mp4", "mp4"
        )
    measurements = dict(result.get("measurements") or {})
    captioned = bool(result.get("captions_burned"))
    issues = edit.technical_check(platform, measurements, captioned=captioned or not cues)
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
            sp.record_asset,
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
                "aspect_ratio": platform.aspect_ratio,
                "measurements": measurements,
                "technical_issues": issues,
                "captions_burned": captioned,
                "captions_too_fast": edit.hard_to_read(cues),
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
    render: Callable[..., Awaitable[dict[str, Any]]],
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
    render: Callable[..., Awaitable[dict[str, Any]]],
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
    render: Callable[..., Awaitable[dict[str, Any]]],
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


@activity.step(
    "POST_SUPERVISOR",
    "EDITOR",
    "COLORIST",
    "TITLES",
    "RENDER_WRANGLER",
    "TECHNICAL_QC",
    "PACKAGER",
    doing="cutting the film together",
)
async def run_render(
    settings: Any,
    production_id: str,
    *,
    client: RenderClient | None = None,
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
    client = client or default_client()
    plan = await asyncio.to_thread(sp.get_shot_plan, settings, production_id)
    assets = await asyncio.to_thread(sp.list_assets, settings, production_id, limit=None)
    selected = await asyncio.to_thread(_selected_assets, settings, production_id, plan)
    cut = edit.build_cut(plan, assets, selected_assets=selected)
    if not cut.items:
        raise ProductionError("nothing to render: no shot has a stored clip or frame")
    if cut.gaps and not allow_gaps:
        raise ProductionError(f"shots without footage: {', '.join(cut.gaps)}")
    brief = normalize_brief({"title": production.get("title"), **(production.get("brief") or {})})[
        0
    ]
    chaptered = episode.uses_chapters(brief)
    music, voice = _audio_beds(assets, cut)
    # Input name -> stored uri. Files are read when a master needs them, one at a time.
    inputs: dict[str, str] = {}
    sources = [(i.asset_id, i.uri) for i in cut.items]
    sources += [(a["asset_id"], a["uri"]) for a in ([music] if music else []) + voice]
    for asset_id, uri in sources:
        inputs.setdefault(edit.input_name(asset_id, uri), uri)
    platforms = list((production.get("brief") or {}).get("platforms") or [])
    by_id = {a["asset_id"]: a for a in assets}
    used = [by_id[asset_id] for asset_id, _ in sources if asset_id in by_id]
    used += [
        a for a in assets if a.get("role") in shoot_rules.REFERENCE_ROLES and not art.is_replaced(a)
    ]
    ingredients = list({a["asset_id"]: a for a in used}.values())
    common: dict[str, Any] = {
        "inputs": inputs,
        "cache": {},
        "ingredients": ingredients,
        "music": music,
    }
    chapters: list[episode.Chapter] = []
    if chaptered:
        chapters = episode.youtube_chapters(episode.chapters_for_cut(plan, cut))
    markers = episode.render_markers(chapters) if len(chapters) > 1 else None
    render: Callable[..., Awaitable[dict[str, Any]]] = functools.partial(
        _render_master, settings, production, client, **common
    )
    masters = [
        await render(cut, platform, role=platform.key, voice=voice, chapters=markers)
        for platform in edit.masters_for(platforms)
    ]
    cutdowns = await _render_cutdowns(render, plan, cut, voice) if chaptered else []
    acts: list[feature.Act] = []
    act_masters: list[dict[str, Any]] = []
    trailer: dict[str, Any] | None = None
    if feature.uses_acts(brief):
        acts = feature.acts_for_cut(plan, cut)
        wide = edit.masters_for(platforms)
        wide_spec = next((m for m in wide if m.width >= m.height), wide[0])
        act_masters = await _render_acts(render, cut, acts, chapters, wide_spec, voice)
        trailer = await _render_trailer(render, plan, cut, acts, wide_spec, voice)
    passed = all(
        m["passed"] for m in masters + cutdowns + act_masters + ([trailer] if trailer else [])
    )
    report: dict[str, Any] = {
        "status": "in_review" if passed else "failed_technical_check",
        "rendered_at": datetime.now(UTC).isoformat(),
        "duration_s": cut.duration_s,
        "gaps": cut.gaps,
        "stills": [i.shot_id for i in cut.items if i.still],
        "masters": masters,
    }
    if chaptered:
        report["chapters"] = [c.to_dict() for c in chapters]
        report["chapter_lines"] = episode.chapter_lines(chapters)
        report["chapter_issues"] = episode.chapter_issues(chapters)
        report["cutdowns"] = cutdowns
    if acts:
        report["acts"] = [
            {**a.to_dict(), "master": m} for a, m in zip(acts, act_masters, strict=True)
        ]
        report["trailer"] = trailer
    target = "in_review" if passed and production["status"] == "in_production" else None
    await asyncio.to_thread(
        lambda: sp.update_production(
            settings, production_id, status=target, metadata={"render": report}
        )
    )
    return report


def _require_publishable(settings: Any, production_id: str) -> dict[str, Any]:
    """Approval needs the newest master of every platform to carry its provenance and AI label.

    Gives the fingerprint of each one, for the activity log.
    """
    newest: dict[str, dict[str, Any]] = {}
    for master in sp.list_assets(settings, production_id, kind="master", limit=None):
        current = newest.get(master.get("role") or "")
        if current is None or str(master.get("created_at")) > str(current.get("created_at")):
            newest[master.get("role") or ""] = master
    if not newest:
        raise ProductionError("there is no master to approve")
    for role, master in newest.items():
        problems = provenance.check_master(master)
        if problems:
            raise ProductionError(
                f"the {role} master is not ready to publish: {'; '.join(problems)}"
            )
    return {role: master.get("content_digest") for role, master in newest.items()}


def record_review(
    settings: Any,
    production_id: str,
    *,
    decision: str,
    notes: str = "",
    master_asset_id: str | None = None,
) -> dict[str, Any]:
    """Approve the cut (delivered) or send it back with notes (in_production)."""
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    try:
        target = edit.review_decision(production["status"], decision)
    except ValueError as exc:
        raise ProductionError(str(exc)) from exc
    masters: dict[str, Any] = {}
    if decision == "approve":
        sample_mode.check_delivery(production.get("metadata"))
        masters = _require_publishable(settings, production_id)
        _require_acts_approved(settings, production)
    clean_notes = str(notes or "").strip()[:4000]
    if decision == "changes" and not clean_notes:
        raise ProductionError("notes are required to send a cut back")
    entry = {
        "decision": decision,
        "notes": clean_notes,
        "reviewer": storage_audit.acting_as(),
        "master_asset_id": master_asset_id,
        "at": datetime.now(UTC).isoformat(),
    }
    history = list((production.get("metadata") or {}).get("reviews") or [])
    history.append(entry)
    approved = decision == "approve"
    spent, cap = production.get("cost_actual_usd"), production.get("cost_cap_usd")
    said = (
        {"spent_usd": spent, "cap_usd": cap, "masters": masters}
        if approved
        else {"notes": clean_notes}
    )
    return sp.update_production(
        settings,
        production_id,
        status=target,
        metadata={"reviews": history[-50:]},
        decision=sp.Decision(
            sp.FILM_APPROVED if approved else "changes_requested",
            production["status"],
            {**said, "master_asset_id": master_asset_id},
        ),
    )


# ---------------------------------------------------------------------------
# Per-act screenings (build-out PR 13)
# ---------------------------------------------------------------------------


def act_screenings(settings: Any, production: dict[str, Any]) -> list[dict[str, Any]]:
    """Each act's newest master and the decision on it."""
    masters = sp.list_assets(settings, production["production_id"], kind="master", limit=None)
    reviews = list((production.get("metadata") or {}).get("act_reviews") or [])
    return feature.screening_state(masters, reviews)


def _require_acts_approved(settings: Any, production: dict[str, Any]) -> None:
    """A feature is approved only once every act's newest master has been approved."""
    state = act_screenings(settings, production)
    waiting = feature.unapproved_acts(state)
    if waiting:
        raise ProductionError(
            "screen and approve every act first; waiting on act " + ", ".join(map(str, waiting))
        )


def record_act_review(
    settings: Any,
    production_id: str,
    act: int,
    *,
    decision: str,
    notes: str = "",
) -> dict[str, Any]:
    """Screen one act: approve its newest master, or send the film back with notes on it.

    Approving an act keeps the production in review; notes on an act send the
    production back to the shoot, as notes on the whole cut do.
    """
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] != "in_review":
        raise ProductionError("acts are screened while the cut is in review")
    state = {s["act"]: s for s in act_screenings(settings, production)}
    if act not in state:
        raise LookupError(f"act {act} has no master")
    clean_notes = str(notes or "").strip()[:4000]
    if decision == "changes" and not clean_notes:
        raise ProductionError("notes are required to send an act back")
    try:
        target = edit.review_decision(production["status"], decision)
    except ValueError as exc:
        raise ProductionError(str(exc)) from exc
    entry = {
        "act": act,
        "decision": decision,
        "notes": clean_notes,
        "reviewer": storage_audit.acting_as(),
        "master_asset_id": state[act]["master_asset_id"],
        "at": datetime.now(UTC).isoformat(),
    }
    history = list((production.get("metadata") or {}).get("act_reviews") or [])
    history.append(entry)
    updated = sp.update_production(
        settings,
        production_id,
        status=target if decision == "changes" else None,
        metadata={"act_reviews": history[-200:]},
        decision=sp.Decision(
            "act_changes_requested" if decision == "changes" else "act_approved",
            production["status"],
            {k: entry[k] for k in ("act", "notes", "master_asset_id")},
        ),
    )
    return {**updated, "acts": act_screenings(settings, updated)}
