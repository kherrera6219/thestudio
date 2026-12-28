"""studio_own_pictures.py: references a person brings: an upload, or one of an earlier film."""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
from typing import Any

from . import (
    storage_assets,
    storage_audit,
    studio_files,
    studio_intake,
    studio_media,
    studio_references,
    work_pools,
)
from . import storage_productions as sp
from .studio import activity, art, direction, looks, own_pictures
from .studio.own_pictures import OwnPicture, PictureRefused
from .studio.production_records import ProductionError
from .studio.shoot import STYLE_REF_ROLE, ReferenceJob
from .studio.shots import slug

_CLOSED = frozenset({"delivered", "cancelled"})


async def _open(settings: Any, production_id: str) -> dict[str, Any]:
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] in _CLOSED:
        raise ProductionError("this film is finished, so nothing would follow the picture")
    return production


async def _instead_of(settings: Any, production_id: str, asset: dict[str, Any]) -> None:
    """Set the other pictures of the same subject aside: one picture is followed."""
    images = await asyncio.to_thread(
        lambda: storage_assets.list_assets(settings, production_id, kind="image", limit=None)
    )
    subject = asset["metadata"]["subject"]
    for old in images:
        meta = old.get("metadata") or {}
        same = old["role"] == asset["role"] and meta.get("subject") == subject
        if same and old["asset_id"] != asset["asset_id"] and not art.is_replaced(old):
            await _set_aside(settings, production_id, old)


async def _set_aside(settings: Any, production_id: str, old: dict[str, Any]) -> None:
    review = {**((old.get("metadata") or {}).get("art_review") or {}), "verdict": art.REPLACED}
    await asyncio.to_thread(
        storage_assets.merge_asset_metadata,
        settings,
        production_id,
        old["asset_id"],
        {"art_review": review},
    )


@activity.step("LEGAL", doing="looking at your picture")
async def add(settings: Any, production_id: str, picture: OwnPicture) -> dict[str, Any]:
    """Check an uploaded picture and make it the reference of its subject.

    Call it inside ``with_vault``. Nothing is stored when Legal flags the picture, or when no
    model could look at it.
    """
    await _open(settings, production_id)
    mime = own_pictures.check(picture)
    prompt = own_pictures.build_review_prompt(
        picture, mime=mime, b64=base64.b64encode(picture.data).decode("ascii")
    )
    raw, model = await studio_intake._call_json(
        studio_intake.LEGAL_AGENT_ID, prompt, "studio own picture review"
    )
    flags, description = own_pictures.parse_review(raw)
    if flags:
        raise PictureRefused("the rights check refused this picture. " + "; ".join(flags))
    stored = await work_pools.media(
        studio_media.put,
        settings,
        production_id,
        "image",
        picture.data,
        mime,
        own_pictures.extension(mime),
    )
    at = datetime.now(UTC).isoformat()
    asset = await asyncio.to_thread(
        lambda: storage_assets.record_asset(
            settings,
            production_id,
            kind="image",
            uri=stored["uri"],
            role=picture.role,
            content_digest=stored["digest"],
            mime_type=mime,
            provider=own_pictures.PROVIDER,
            cost_usd=0.0,
            metadata={
                "subject": picture.subject,
                "description": description,
                "bytes": stored["bytes"],
                # Whose word it is that the picture may be used.
                "own_picture": {"confirmed_by": storage_audit.acting_as(), "at": at},
                "art_review": {"verdict": art.PASS, "scores": {}, "issues": [], "model": model},
            },
        )
    )
    await _instead_of(settings, production_id, asset)
    if picture.kind == "style":
        look = {"asset_id": asset["asset_id"], "look": description}
        await asyncio.to_thread(
            lambda: sp.update_production(
                settings, production_id, metadata={direction.OWN_LOOK: look}
            )
        )
    return asset


async def pick_look(settings: Any, production_id: str, look_id: str) -> dict[str, Any] | None:
    """Follow one of the ready-made looks, or none. It takes the place of a style sample."""
    await _open(settings, production_id)
    chosen = looks.look_by_id(look_id) if look_id else None
    if look_id and chosen is None:
        raise LookupError("there is no such look")
    images = await asyncio.to_thread(
        lambda: storage_assets.list_assets(settings, production_id, kind="image", limit=None)
    )
    for sample in images:
        if sample["role"] == STYLE_REF_ROLE and not art.is_replaced(sample):
            await _set_aside(settings, production_id, sample)
    own = chosen and {"preset": chosen["id"], "label": chosen["label"], "look": chosen["words"]}
    await asyncio.to_thread(
        lambda: sp.update_production(
            settings, production_id, metadata={direction.OWN_LOOK: own or None}
        )
    )
    return own or None


def _casting(production: dict[str, Any], entry: dict[str, Any], name: str) -> dict[str, Any] | None:
    """The draft brief with the earlier film's character or place in it, if it isn't yet."""
    brief = {"title": production["title"], **(production["brief"] or {})}
    if entry["kind_of"] == "location":
        places = [str(p) for p in brief.get("locations") or []]
        if slug(name) in {slug(p) for p in places}:
            return None
        return {**brief, "locations": [*places, name]}
    cast = [c if isinstance(c, dict) else {"name": str(c)} for c in brief.get("characters") or []]
    new = {"name": name, "description": entry["description"], "voice": entry["voice"]}
    if any(slug(str(c.get("name") or "")) == slug(name) for c in cast):
        # The film's own words about the character give way: it is the one that was picked.
        cast = [new if slug(str(c.get("name") or "")) == slug(name) else c for c in cast]
    else:
        cast.append(new)
    return {**brief, "characters": cast}


async def cast(settings: Any, production_id: str, asset_id: str, name: str = "") -> dict[str, Any]:
    """Use a character or place of an earlier film in this one, with its picture and voice.

    In a draft it joins the brief. Later it only lends its picture to a character or place
    the film already has. The picture is used again, so it costs nothing.
    """
    production = await _open(settings, production_id)
    entry = await asyncio.to_thread(storage_assets.library_entry, settings, asset_id, production_id)
    if entry is None:
        raise LookupError("this character or place is not in the library")
    name = " ".join((name or entry["name"]).split())
    if not name:
        raise ProductionError("give the character or place a name")
    if production["status"] == "draft":
        if brief := _casting(production, entry, name):
            await asyncio.to_thread(
                lambda: sp.update_production(
                    settings,
                    production_id,
                    brief=brief,
                    # The check was of the brief before this.
                    metadata={"rights_review": None},
                )
            )
    elif f"{entry['kind_of']}:{slug(name)}" not in _subjects(production):
        raise ProductionError(f"this film has no {entry['kind_of']} called {name}")
    try:
        reused = await asyncio.to_thread(
            studio_references.record_reuse,
            settings,
            production_id,
            ReferenceJob(entry["kind_of"], name, ""),
            entry,
            {k: v for k, v in (entry.get("metadata") or {}).items() if k != "reused_from"},
        )
    except studio_files.FileGone as exc:
        raise ProductionError("the film this picture came from was deleted") from exc
    await _instead_of(settings, production_id, reused)
    return reused


def _subjects(production: dict[str, Any]) -> set[str]:
    brief = production["brief"] or {}
    cast = [c.get("name") if isinstance(c, dict) else c for c in brief.get("characters") or []]
    return {f"character:{slug(str(n or ''))}" for n in cast} | {
        f"location:{slug(str(p))}" for p in brief.get("locations") or []
    }
