"""studio_export.py: one production as a zip file, made while it is sent.

The finished cuts with their captions and provenance, the script and shot plan, the creative
record, the costs and the activity log, and a list with a checksum for each file. Nothing is
kept in memory or on disk as a whole: a two-hour film goes from the object store to the
browser in small pieces. Media is stored as it is, so what the zip holds is byte for byte
what the studio made.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import re
import zipfile
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

from shared_runtime.version import VERSION

from . import (
    object_store,
    sample_mode,
    storage_assets,
    storage_audit,
    storage_shots,
    storage_spend,
    studio_files,
)
from . import storage_productions as sp
from .settings import Settings
from .studio import creative_record

LOGGER = logging.getLogger(__name__)

_CHUNK: Final[int] = 1024 * 1024
# How often a file that broke off is taken up again where it stopped.
_RETRIES: Final[int] = 4
_EXTENSIONS: Final[dict[str, str]] = {
    "video/mp4": "mp4",
    "video/quicktime": "mov",
    "video/webm": "webm",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}


@dataclass(slots=True)
class Media:
    """One stored file, and its name in the zip."""

    name: str
    uri: str
    about: str


@dataclass(slots=True)
class Export:
    """Everything the zip holds: texts that are ready, and media that is read while sending."""

    folder: str
    texts: list[tuple[str, str, str]] = field(default_factory=list)  # name, text, about
    media: list[Media] = field(default_factory=list)
    made_at: str = ""
    title: str = ""
    summary: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _Written:
    name: str
    about: str
    bytes: int
    sha256: str


def safe_name(text: str, fallback: str = "production") -> str:
    """A file name that Windows, macOS and Linux accept."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned)[:100].strip(". ")
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", cleaned, re.IGNORECASE):
        cleaned = f"_{cleaned}"
    return cleaned or fallback


# ---------------------------------------------------------------------------
# What goes in
# ---------------------------------------------------------------------------


def _newest_per_role(assets: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The newest stored file of each shape, act, cutdown or trailer. ``assets`` is newest first."""
    found: dict[str, dict[str, Any]] = {}
    for asset in assets:
        if studio_files.key_of(str(asset.get("uri") or "")):
            found.setdefault(str(asset.get("role") or ""), asset)
    return list(found.values())


def _plain(text: Any) -> str:
    return str(text or "").replace("_", " ").replace("-", " ").strip()


def _media(settings: Settings, production_id: str) -> list[Media]:
    files: list[Media] = []
    masters = storage_assets.list_assets(settings, production_id, kind="master", limit=None)
    for master in _newest_per_role(masters):
        role = safe_name(_plain(master["role"]), "film")
        extension = _EXTENSIONS.get(str(master.get("mime_type")), "mp4")
        files.append(Media(f"Film/{role}.{extension}", str(master["uri"]), "finished cut"))
        record = (master.get("metadata") or {}).get("provenance") or {}
        if uri := str(record.get("manifest_uri") or ""):
            files.append(Media(f"Provenance/{role}.json", uri, "how the cut was made"))
    captions = storage_assets.list_assets(settings, production_id, kind="caption", limit=None)
    for caption in _newest_per_role(captions):
        role = safe_name(_plain(caption["role"]), "film")
        files.append(Media(f"Captions/{role}.srt", str(caption["uri"]), "captions"))
    images = storage_assets.list_assets(settings, production_id, kind="image", limit=None)
    for thumbnail in _newest_per_role(a for a in images if a.get("role") == "thumbnail"):
        extension = _EXTENSIONS.get(str(thumbnail.get("mime_type")), "png")
        files.append(Media(f"Thumbnail.{extension}", str(thumbnail["uri"]), "thumbnail"))
    return files


def _script_text(production: Mapping[str, Any], scenes: list[dict[str, Any]]) -> str:
    lines = [f"{production['title']}: script and shots", ""]
    for scene in scenes:
        lines += [f"SCENE {scene['ordinal']}: {scene['title']}", str(scene.get("summary") or "")]
        for shot in scene["shots"]:
            meta = shot.get("metadata") or {}
            mark = " (left out of the film)" if meta.get("left_out") is True else ""
            lines.append(f"  Shot {shot['id']}, {shot['duration_s']:g} s{mark}")
            lines.append(f"    {shot['description']}")
            parts = (
                ("Place", shot.get("location")),
                ("Characters", ", ".join(str(name) for name in shot.get("characters") or [])),
                ("Camera", shot.get("camera")),
                ("Dialogue", shot.get("dialogue")),
                ("Narration", shot.get("narration")),
            )
            lines += [f"    {label}: {text}" for label, text in parts if text]
        lines.append("")
    if not scenes:
        lines.append("There is no script yet.")
    return "\n".join(lines) + "\n"


def _costs_csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(["date", "for", "provider", "state", "reserved_usd", "charged_usd"])
    for row in rows:
        # A leading "=" and the like would be a formula in a spreadsheet.
        purpose = f"'{row['purpose']}" if row["purpose"][:1] in "=+-@" else row["purpose"]
        writer.writerow(
            [row["at"], purpose, row["provider"], row["status"], row["reserved"], row["charged"]]
        )
    return out.getvalue()


def _activity(settings: Settings, production_id: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    before: int | None = None
    while True:
        page = storage_audit.list_entries(
            settings, production_id=production_id, before=before, limit=200
        )
        entries += page["entries"]
        before = page["next_before"]
        if before is None:
            return entries[::-1]


def prepare(settings: Settings, production_id: str) -> Export:
    """Read everything but the media. Raises ``LookupError`` when there is no production."""
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    scenes = storage_shots.get_shot_plan(settings, production_id)
    costs = storage_spend.production_costs(settings, production_id)
    charged = sum(row["charged"] for row in costs)
    cap = production["cost_cap_usd"]
    made = Export(
        folder=safe_name(production["title"]),
        media=_media(settings, production_id),
        made_at=datetime.now(UTC).isoformat(timespec="seconds"),
        title=production["title"],
        summary=[
            f"Production: {production_id}",
            f"State: {_plain(production['status'])}",
            f"Shots: {sum(len(scene['shots']) for scene in scenes)}",
            f"Spent: ${production['cost_actual_usd']:,.2f}"
            + (f" of a ${cap:,.2f} cap" if cap is not None else ""),
            f"Charges in Costs.csv: ${charged:,.2f}",
            *(
                ["This is a sample film of test patterns, not for publishing."]
                if sample_mode.is_sample(production["metadata"])
                else []
            ),
        ],
    )

    def as_json(value: Any) -> str:
        return json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n"

    record = creative_record.build_record(production, scenes)
    made.texts = [
        ("Brief.json", as_json(production["brief"]), "the locked brief, or the draft"),
        ("Script and shots.txt", _script_text(production, scenes), "to read"),
        ("Script and shots.json", as_json(scenes), "the same, for other programs"),
        ("Creative record.txt", record["text"], "what a person decided"),
        ("Costs.csv", _costs_csv(costs), "every charge, for a spreadsheet"),
        (
            "Activity log.json",
            as_json(_activity(settings, production_id)),
            "who approved what; the console's Activity log exports the signed one",
        ),
    ]
    return made


# ---------------------------------------------------------------------------
# Writing the zip
# ---------------------------------------------------------------------------


class _Sink(io.RawIOBase):
    """What ``zipfile`` has written and nobody has taken yet."""

    def __init__(self) -> None:
        self._waiting: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        self._waiting.append(bytes(data))
        return len(self._waiting[-1])

    def take(self) -> bytes:
        data = b"".join(self._waiting)
        self._waiting.clear()
        return data


def _read(settings: Settings, first: object_store.OpenObject, key: str) -> Iterator[bytes]:
    """A stored file in pieces; after a broken connection it goes on where it stopped."""
    opened, at, tries = first, 0, 0
    while True:
        try:
            for block in opened.chunks:
                at += len(block)
                yield block
        except Exception:
            if tries >= _RETRIES:
                raise
            LOGGER.warning("reading %s broke off at byte %d; going on", key, at)
        if first.length is None or at >= first.length:
            return
        tries += 1
        if tries > _RETRIES:
            raise RuntimeError("a file could not be read to its end")
        again = object_store.open_object(settings, key, f"bytes={at}-", chunk_bytes=_CHUNK)
        if again is None:
            raise RuntimeError("a file was deleted while it was exported")
        opened = again


def _readme(made: Export, files: list[_Written], missing: list[Media]) -> str:
    signed = any(f.name.startswith("Provenance/") for f in files)
    lines = [
        made.title,
        "=" * min(80, len(made.title)),
        "",
        f"Exported from theStudio {VERSION} on {made.made_at}.",
        "Everything in the film was made by AI models. Use the AI label of the site you publish",
        "on" + (", and keep the Provenance files with the film." if signed else "."),
        "",
        *made.summary,
        "",
        "FILES",
    ]
    lines += [f"  {f.name}  ({f.bytes:,} bytes): {f.about}" for f in files]
    if missing:
        lines += ["", "NOT IN THIS EXPORT, because the studio no longer has the file"]
        lines += [f"  {item.name}: {item.about}" for item in missing]
    lines += [
        "",
        "CHECKSUMS (SHA-256)",
        "Checksums.sha256 holds them for programs: sha256sum -c Checksums.sha256",
        *(f"  {f.sha256}  {f.name}" for f in files),
    ]
    return "\r\n".join(lines) + "\r\n"


def write_zip(settings: Settings, made: Export) -> Iterator[bytes]:
    """The zip in pieces. Raises when a file can't be read, so that no half one looks whole."""
    sink = _Sink()
    files: list[_Written] = []
    missing: list[Media] = []
    now = datetime.now(UTC).timetuple()[:6]

    def info(name: str, method: int) -> zipfile.ZipInfo:
        entry = zipfile.ZipInfo(f"{made.folder}/{name}", date_time=now)
        entry.compress_type = method
        entry.external_attr = 0o644 << 16
        return entry

    with zipfile.ZipFile(sink, "w", allowZip64=True) as archive:
        for item in made.media:
            key = studio_files.key_of(item.uri)
            opened = object_store.open_object(settings, key, chunk_bytes=_CHUNK) if key else None
            if opened is None:
                missing.append(item)
                continue
            digest, size = hashlib.sha256(), 0
            with archive.open(info(item.name, zipfile.ZIP_STORED), "w", force_zip64=True) as entry:
                for block in _read(settings, opened, key):
                    entry.write(block)
                    digest.update(block)
                    size += len(block)
                    yield sink.take()
            files.append(_Written(item.name, item.about, size, digest.hexdigest()))
        for name, text, about in made.texts:
            data = text.encode("utf-8")
            archive.writestr(info(name, zipfile.ZIP_DEFLATED), data)
            files.append(_Written(name, about, len(data), hashlib.sha256(data).hexdigest()))
            yield sink.take()
        sums = "".join(f"{f.sha256}  {f.name}\n" for f in files)
        archive.writestr(info("Checksums.sha256", zipfile.ZIP_DEFLATED), sums)
        archive.writestr(info("Read me.txt", zipfile.ZIP_DEFLATED), _readme(made, files, missing))
    yield sink.take()
