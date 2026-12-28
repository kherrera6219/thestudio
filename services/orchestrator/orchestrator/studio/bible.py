"""The story and style bible, and reference search (build-out PR 12b).

The bible is what every department works from once the brief locks: who the
characters are and how they look and sound, the places, the look of the
picture, the tone and the content rules, each character and place tied to its
approved reference images. Episodes of one series share it, so a recurring
character is drawn from the same reference sheet in every episode instead of a
new one each time.

Reference search finds earlier reference images by name and description. It is
a text search over what each reference was made from (its subject and prompt),
not a visual similarity search. Pure: storage queries live in
``storage_productions.py`` and the routes in ``routes/productions/``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Final

from .brief import ProductionBrief
from .script import style_bible
from .shots import slug

STOP_WORDS: Final[frozenset[str]] = frozenset(
    {
        "a",
        "an",
        "and",
        "the",
        "of",
        "in",
        "on",
        "with",
        "to",
        "for",
        "at",
        "by",
        "from",
        "is",
        "it",
        "its",
        "this",
        "that",
        "as",
        "or",
        "style",
        "look",
        "views",
        "view",
        "front",
        "side",
        "three",
        "quarter",
        "plain",
        "background",
        "consistent",
        "face",
        "costume",
        "original",
        "character",
        "reference",
        "sheet",
        "plate",
        "location",
    }
)
# Two references of a series are the same subject when their names match, or
# when their descriptions overlap at least this much.
SAME_SUBJECT_SCORE: Final[float] = 0.5
MAX_RESULTS: Final[int] = 50


def tokens(text: Any) -> set[str]:
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    return {w for w in words if len(w) > 1 and w not in STOP_WORDS}


def _subject(asset: Mapping[str, Any]) -> tuple[str, str]:
    """(kind, name slug) from a reference's ``subject`` (``character:pip``)."""
    subject = str((asset.get("metadata") or {}).get("subject") or "")
    kind, _, name = subject.partition(":")
    return kind, name


def _text(asset: Mapping[str, Any]) -> str:
    meta = asset.get("metadata") or {}
    return " ".join(str(meta.get(k) or "") for k in ("subject", "description", "prompt"))


def score(query: str, asset: Mapping[str, Any]) -> float:
    """How well a reference matches a text query, from 0 to 1."""
    wanted = tokens(query)
    if not wanted:
        return 0.0
    have = tokens(_text(asset)) | tokens(_subject(asset)[1].replace("-", " "))
    return round(len(wanted & have) / len(wanted), 3)


def search_references(
    query: str,
    candidates: Sequence[Mapping[str, Any]],
    *,
    kind: str = "",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """References ranked by how well they match ``query``; ties keep the newest first."""
    found = []
    for position, asset in enumerate(candidates):
        if kind and _subject(asset)[0] != kind:
            continue
        value = score(query, asset)
        if value > 0:
            found.append((value, position, asset))
    found.sort(key=lambda item: (-item[0], item[1]))
    top = found[: max(1, min(limit, MAX_RESULTS))]
    return [as_result(asset, value) for value, _position, asset in top]


def as_result(asset: Mapping[str, Any], value: float | None = None) -> dict[str, Any]:
    """One character or place of the library, as the search answers it."""
    return {
        "asset_id": asset.get("asset_id"),
        "production_id": asset.get("production_id"),
        "production_title": asset.get("production_title"),
        "series": asset.get("series") or "",
        "subject": (asset.get("metadata") or {}).get("subject"),
        **{key: asset.get(key) or "" for key in ("name", "description", "voice")},
        "uri": asset.get("uri"),
        "created_at": asset.get("created_at"),
        "score": value,
    }


def newest_of_each(assets: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Each picture once: a series uses one again in every episode. Newest first."""
    seen: set[tuple[str, str]] = set()
    kept = []
    for asset in assets:
        subject = (asset.get("metadata") or {}).get("subject")
        picture = (str(asset.get("uri") or ""), str(subject or ""))
        if picture not in seen:
            seen.add(picture)
            kept.append(asset)
    return kept


def recurring_match(
    subject: str, description: str, candidates: Sequence[Mapping[str, Any]]
) -> Mapping[str, Any] | None:
    """An earlier reference of the same series for ``subject`` (``character:pip``), if any.

    The same name wins; otherwise a reference of the same kind whose
    description overlaps enough. Candidates come newest first.
    """
    kind, name = subject.partition(":")[::2]
    for asset in candidates:
        if _subject(asset) == (kind, name):
            return asset
    wanted = tokens(description)
    if not wanted:
        return None
    best, best_score = None, 0.0
    for asset in candidates:
        if _subject(asset)[0] != kind:
            continue
        have = tokens(_text(asset))
        overlap = len(wanted & have) / len(wanted | have) if have else 0.0
        if overlap > best_score:
            best, best_score = asset, overlap
    return best if best_score >= SAME_SUBJECT_SCORE else None


def build_bible(
    brief: ProductionBrief,
    references: Sequence[Mapping[str, Any]],
    *,
    plan: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """The production's story and style bible, with each subject's reference images."""
    by_subject: dict[str, list[str]] = {}
    reused: dict[str, str] = {}
    for asset in references:
        subject = str((asset.get("metadata") or {}).get("subject") or "")
        if subject and str(asset.get("uri") or "").startswith("s3://"):
            by_subject.setdefault(subject, []).append(str(asset.get("asset_id")))
            origin = (asset.get("metadata") or {}).get("reused_from")
            if origin:
                reused[subject] = str(origin.get("production_id") or "")
    characters = [
        {
            "name": c.name,
            "description": c.description,
            "voice": c.voice,
            "subject": f"character:{slug(c.name)}",
            "reference_asset_ids": by_subject.get(f"character:{slug(c.name)}", []),
            "from_production": reused.get(f"character:{slug(c.name)}", ""),
        }
        for c in brief.characters
        if c.name
    ]
    locations = [
        {
            "name": name,
            "subject": f"location:{slug(name)}",
            "reference_asset_ids": by_subject.get(f"location:{slug(name)}", []),
            "from_production": reused.get(f"location:{slug(name)}", ""),
        }
        for name in brief.locations
        if name
    ]
    chapters = []
    for scene in plan:
        chapter = str(scene.get("chapter") or "")
        if chapter and chapter not in chapters:
            chapters.append(chapter)
    return {
        "title": brief.title,
        "series": brief.series,
        "logline": brief.logline,
        "synopsis": brief.synopsis,
        "content_type": brief.content_type,
        "tone": brief.tone,
        "audience": brief.audience,
        "look": style_bible(brief),
        "visual_style": brief.visual_style,
        "characters": characters,
        "locations": locations,
        "chapters": chapters,
        "content_rules": list(brief.content_rules),
        "missing_references": [
            entry["subject"] for entry in characters + locations if not entry["reference_asset_ids"]
        ],
    }
