"""studio_media.py: read and store a production's media files in the object store."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from . import render_client, studio_files
from .studio.production_records import ProductionError


class MissingMedia(ProductionError):
    """A stored file is gone from object storage."""


def load_bytes(settings: Any, uri: str) -> bytes:
    """Read an asset's bytes from object storage."""
    from . import object_store

    key = studio_files.key_of(uri)
    if not key:
        raise ProductionError(f"asset {uri} is not in object storage")
    data = object_store.get_object(settings, key)
    if not data:
        raise MissingMedia(f"asset {uri} is missing from object storage")
    return data


def open_media(settings: Any, uri: str, byte_range: str | None = None) -> Any:
    """Open an asset, or one range of it, to stream to a player."""
    from . import object_store

    key = studio_files.key_of(uri)
    if not key:
        raise ProductionError(f"asset {uri} is not in object storage")
    opened = object_store.open_object(settings, key, object_store.single_range(byte_range))
    if opened is None:
        raise MissingMedia(f"asset {uri} is missing from object storage")
    return opened


def put(
    settings: Any, production_id: str, kind: str, body: bytes, mime: str, ext: str
) -> dict[str, Any]:
    from . import object_store, studio_storage

    try:
        studio_storage.check_size(kind, len(body))
    except studio_storage.rules.AssetTooLarge as exc:
        raise render_client.RenderFailed(str(exc)) from exc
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


def put_file(
    settings: Any, production_id: str, kind: str, path: str, mime: str, ext: str
) -> dict[str, Any]:
    """Store a file from disk without reading a large one into memory."""
    from . import object_store, studio_storage

    size = Path(path).stat().st_size
    if size <= _INLINE_PUT_BYTES:
        return put(settings, production_id, kind, Path(path).read_bytes(), mime, ext)
    try:
        studio_storage.check_size(kind, size)
    except studio_storage.rules.AssetTooLarge as exc:
        raise render_client.RenderFailed(str(exc)) from exc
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
