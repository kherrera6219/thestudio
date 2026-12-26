from __future__ import annotations

import importlib
import logging
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple
from urllib.parse import quote

from .data_plane_metrics import (
    observe_optional_adapter_operation,
    set_object_lock_enabled,
    set_optional_adapter_enabled,
    set_optional_adapter_ready,
)
from .settings import Settings

LOGGER = logging.getLogger(__name__)

_BUCKET_CACHE: set[str] = set()
# Object Lock status per bucket, populated by ensure_bucket(). Cached because it
# is a property of the bucket that cannot change after creation, so re-checking
# it on every write would be a pointless round-trip.
_OBJECT_LOCK_STATE: dict[str, bool] = {}
_ADAPTER = "object_storage"


def _cache_key(settings: Settings) -> str:
    return (
        f"{settings.object_storage_endpoint.rstrip('/')}:"
        f"{settings.object_storage_bucket}:"
        f"{settings.object_storage_region}:"
        f"{settings.object_storage_access_key}"
    )


def _object_url(settings: Settings, key: str) -> str:
    endpoint = settings.object_storage_endpoint.rstrip("/")
    return (
        f"{endpoint}/{quote(settings.object_storage_bucket, safe='')}/"
        f"{quote(key.lstrip('/'), safe='/')}"
    )


# boto3 comes without types and is loaded when it is needed.
type _S3Client = Any


def _s3_client(settings: Settings) -> _S3Client:
    if not settings.object_storage_enabled:
        raise RuntimeError("object storage is disabled")
    if not settings.object_storage_access_key or not settings.object_storage_secret_key:
        raise RuntimeError(
            "object storage credentials are required when OBJECT_STORAGE_ENABLED=true"
        )
    if settings.object_storage_require_tls and not settings.object_storage_endpoint.startswith(
        "https://"
    ):
        raise RuntimeError(
            "OBJECT_STORAGE_REQUIRE_TLS=true requires an https OBJECT_STORAGE_ENDPOINT"
        )

    try:
        boto3 = importlib.import_module("boto3")
        botocore_config = importlib.import_module("botocore.config")
    except Exception as exc:
        raise RuntimeError("boto3/botocore is required for object-storage support") from exc

    config = botocore_config.Config(
        connect_timeout=settings.object_storage_timeout_seconds,
        read_timeout=settings.object_storage_timeout_seconds,
        retries={"max_attempts": 2, "mode": "standard"},
        signature_version="s3v4",
        s3={"addressing_style": "path" if settings.object_storage_force_path_style else "virtual"},
    )
    return boto3.client(
        "s3",
        endpoint_url=settings.object_storage_endpoint,
        aws_access_key_id=settings.object_storage_access_key,
        aws_secret_access_key=settings.object_storage_secret_key,
        region_name=settings.object_storage_region,
        use_ssl=settings.object_storage_endpoint.lower().startswith("https://"),
        config=config,
    )


# Error codes that positively mean "this bucket cannot hold a legal hold",
# as opposed to "we could not find out". Anything else (auth failure, network
# error, throttling) is genuinely unknown and must not be reported as a
# missing lock -- that would raise a loud compliance alarm for a credentials
# typo, and train operators to ignore it.
_NO_OBJECT_LOCK_ERROR_CODES = frozenset(
    {
        "ObjectLockConfigurationNotFoundError",
        "ObjectLockConfigurationNotFound",
        "NoSuchObjectLockConfiguration",
        "InvalidRequest",
        "NotImplemented",
        "MethodNotAllowed",
    }
)


def _bucket_has_object_lock(client: _S3Client, bucket: str) -> bool | None:
    """Report whether ``bucket`` was created with Object Lock enabled.

    Returns ``True``/``False`` when the answer is known, and ``None`` when it
    could not be determined. A backend that does not implement the API at all
    counts as ``False`` -- it can never hold a legal hold either.
    """
    try:
        response = client.get_object_lock_configuration(Bucket=bucket)
    except Exception as exc:
        code = ""
        response_payload = getattr(exc, "response", None)
        if isinstance(response_payload, dict):
            code = str((response_payload.get("Error") or {}).get("Code", ""))
        if code:
            return False if code in _NO_OBJECT_LOCK_ERROR_CODES else None
        # Backends and fakes that raise a plain exception carry no error code.
        # Treat the well-known "not found" wording as definitive and anything
        # else as unknown.
        message = str(exc)
        if any(token in message for token in ("ObjectLock", "NoSuchObjectLock", "NotImplemented")):
            return False
        return None
    configuration = response.get("ObjectLockConfiguration") or {}
    return str(configuration.get("ObjectLockEnabled", "")).strip().lower() == "enabled"


def _create_bucket(client: _S3Client, settings: Settings) -> None:
    """Create the artifact bucket, with Object Lock when legal holds are required.

    Object Lock can only be turned on *at creation time* in S3, MinIO and SeaweedFS;
    there is no API that retrofits it onto an existing bucket. A bucket created
    without it can therefore never accept a legal hold, so getting this
    right here is the only chance we have.
    """
    create_args: dict[str, Any] = {"Bucket": settings.object_storage_bucket}
    if settings.object_storage_region != "us-east-1":
        create_args["CreateBucketConfiguration"] = {
            "LocationConstraint": settings.object_storage_region
        }

    if not settings.object_storage_legal_hold_on_fail:
        # No legal holds will ever be requested, so don't impose Object Lock
        # (it forces versioning on permanently and cannot be turned back off).
        client.create_bucket(**create_args)
        return

    try:
        client.create_bucket(**create_args, ObjectLockEnabledForBucket=True)
    except Exception as exc:
        # Some S3-compatible backends reject the parameter outright. Falling
        # back to an unlocked bucket keeps retention-only writes working rather
        # than failing storage entirely; _record_object_lock_state then reports
        # the degradation loudly, so this fallback hides nothing.
        LOGGER.warning(
            "Could not create bucket %s with Object Lock enabled (%s); creating it "
            "without Object Lock.",
            settings.object_storage_bucket,
            exc,
        )
        client.create_bucket(**create_args)


def _record_object_lock_state(client: _S3Client, settings: Settings) -> bool | None:
    """Cache the bucket's Object Lock status and complain loudly if it is missing."""
    enabled = _bucket_has_object_lock(client, settings.object_storage_bucket)
    cache_key = _cache_key(settings)
    if enabled is None:
        # Unknown: leave any previously established answer in place rather than
        # overwriting it with a guess.
        _OBJECT_LOCK_STATE.pop(cache_key, None)
        LOGGER.warning(
            "Could not determine the Object Lock status of bucket %s.",
            settings.object_storage_bucket,
        )
        return None

    _OBJECT_LOCK_STATE[cache_key] = enabled
    set_object_lock_enabled(_ADAPTER, enabled=enabled)

    if settings.object_storage_legal_hold_on_fail and not enabled:
        LOGGER.error(
            "Bucket %s has no Object Lock, so a legal hold can't be put on its files. "
            "Object Lock can only be turned on when a bucket is made. If nobody needs it, "
            "set OBJECT_STORAGE_LEGAL_HOLD_ON_FAIL=false.",
            settings.object_storage_bucket,
        )
    return enabled


def object_lock_ready(settings: Settings) -> bool | None:
    """Object Lock status for the configured bucket.

    ``None`` means "not established yet" -- object storage is disabled, or
    :func:`ensure_bucket` has not successfully inspected the bucket. Callers
    should treat that as unknown rather than as a failure.
    """
    if not settings.object_storage_enabled:
        return None
    return _OBJECT_LOCK_STATE.get(_cache_key(settings))


def ensure_bucket(settings: Settings) -> None:
    set_optional_adapter_enabled(_ADAPTER, enabled=settings.object_storage_enabled)
    if not settings.object_storage_enabled:
        return

    cache_key = _cache_key(settings)
    if cache_key in _BUCKET_CACHE:
        return

    started = time.perf_counter()
    success = False
    try:
        client = _s3_client(settings)
        bucket = settings.object_storage_bucket
        try:
            client.head_bucket(Bucket=bucket)
        except Exception:
            _create_bucket(client, settings)

        # Checked on every fresh bucket: one that was made before Object Lock was asked
        # for has none, and only this shows it.
        _record_object_lock_state(client, settings)

        _BUCKET_CACHE.add(cache_key)
        success = True
    finally:
        observe_optional_adapter_operation(
            adapter=_ADAPTER,
            operation="ensure_bucket",
            duration_seconds=time.perf_counter() - started,
            success=success,
        )


def object_storage_ready(settings: Settings) -> bool:
    set_optional_adapter_enabled(_ADAPTER, enabled=settings.object_storage_enabled)
    if not settings.object_storage_enabled:
        set_optional_adapter_ready(_ADAPTER, ready=False)
        return False
    started = time.perf_counter()
    ready = False
    try:
        ensure_bucket(settings)
        ready = True
    except Exception:
        set_optional_adapter_ready(_ADAPTER, ready=False)
        observe_optional_adapter_operation(
            adapter=_ADAPTER,
            operation="ready_check",
            duration_seconds=time.perf_counter() - started,
            success=False,
        )
        return False
    set_optional_adapter_ready(_ADAPTER, ready=True)
    observe_optional_adapter_operation(
        adapter=_ADAPTER,
        operation="ready_check",
        duration_seconds=time.perf_counter() - started,
        success=ready,
    )
    return ready


def put_object(
    settings: Settings,
    key: str,
    body: bytes,
    content_type: str = "application/octet-stream",
    metadata: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Upload raw bytes to object storage under ``key``.

    Returns ``{"bucket": ..., "key": ..., "etag": ..., "url": ...}``.
    Raises RuntimeError when object storage is disabled or credentials are missing.
    """
    started = time.perf_counter()
    success = False
    try:
        ensure_bucket(settings)
        client = _s3_client(settings)
        args: dict[str, Any] = {
            "Bucket": settings.object_storage_bucket,
            "Key": key,
            "Body": body,
            "ContentType": content_type,
        }
        if metadata:
            args["Metadata"] = {str(k): str(v) for k, v in metadata.items()}
        response = client.put_object(**args)
        etag = str(response.get("ETag", "")).strip('"') if isinstance(response, dict) else ""
        success = True
        return {
            "bucket": settings.object_storage_bucket,
            "key": key,
            "etag": etag,
            "url": _object_url(settings, key),
        }
    finally:
        observe_optional_adapter_operation(
            adapter=_ADAPTER,
            operation="put_object",
            duration_seconds=time.perf_counter() - started,
            success=success,
        )


def put_file(
    settings: Settings,
    key: str,
    path: str,
    content_type: str = "application/octet-stream",
    metadata: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Upload a file from disk under ``key``, multipart for large files (long-film masters).

    Returns the same shape as ``put_object``.
    """
    started = time.perf_counter()
    success = False
    try:
        ensure_bucket(settings)
        client = _s3_client(settings)
        extra: dict[str, Any] = {"ContentType": content_type}
        if metadata:
            extra["Metadata"] = {str(k): str(v) for k, v in metadata.items()}
        client.upload_file(path, settings.object_storage_bucket, key, ExtraArgs=extra)
        success = True
        return {
            "bucket": settings.object_storage_bucket,
            "key": key,
            "etag": "",
            "url": _object_url(settings, key),
        }
    finally:
        observe_optional_adapter_operation(
            adapter=_ADAPTER,
            operation="put_file",
            duration_seconds=time.perf_counter() - started,
            success=success,
        )


def get_object(settings: Settings, key: str) -> bytes | None:
    """Download raw bytes from object storage at ``key``.

    Returns the object body, or ``None`` when object storage is disabled or the
    object does not exist. Other errors (auth, network) propagate so callers can
    distinguish "not stored" from "storage unavailable".
    """
    if not settings.object_storage_enabled:
        return None
    started = time.perf_counter()
    success = False
    try:
        client = _s3_client(settings)
        try:
            response = client.get_object(
                Bucket=settings.object_storage_bucket,
                Key=key,
            )
        except Exception as exc:
            if type(exc).__name__ in ("NoSuchKey", "ClientError") and _is_not_found(exc):
                success = True  # a clean "not found" is not an adapter failure
                return None
            raise
        body = response.get("Body") if isinstance(response, dict) else None
        data = body.read() if body is not None else b""
        success = True
        return data
    finally:
        observe_optional_adapter_operation(
            adapter=_ADAPTER,
            operation="get_object",
            duration_seconds=time.perf_counter() - started,
            success=success,
        )


class RangeNotSatisfiable(ValueError):
    """A requested range starts past the end of the object."""

    def __init__(self, size: int) -> None:
        super().__init__("range starts past the end")
        self.size = size


@dataclass(slots=True)
class OpenObject:
    """An object, or one range of it, that is read in pieces as it is sent on."""

    chunks: Iterator[bytes]
    length: int | None
    content_range: str | None  # set when only a part is sent
    content_type: str = "application/octet-stream"


def single_range(header: str | None) -> str | None:
    """The ``Range`` header when it names one range, or None to send the whole file.

    Players need ranges to seek. A header that is malformed or names several is
    ignored, as RFC 9110 allows.
    """
    text = (header or "").strip()
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", text, re.ASCII)
    if not match or match[1] == match[2] == "":
        return None
    if match[1] and match[2] and int(match[2]) < int(match[1]):
        return None
    return text


def open_object(
    settings: Settings, key: str, byte_range: str | None = None, *, chunk_bytes: int = 1024 * 1024
) -> OpenObject | None:
    """Open an object for streaming, so a long film is never held in memory.

    ``None`` and errors mean the same as in ``get_object``.
    """
    if not settings.object_storage_enabled:
        return None
    started = time.perf_counter()
    success = False
    bucket = settings.object_storage_bucket
    try:
        client = _s3_client(settings)
        wanted = {"Range": byte_range} if byte_range else {}
        try:
            response = client.get_object(Bucket=bucket, Key=key, **wanted)
        except Exception as exc:
            if _is_not_found(exc):
                success = True
                return None
            if _error_code(exc) in {"InvalidRange", "416"}:
                success = True
                size = int(client.head_object(Bucket=bucket, Key=key)["ContentLength"])
                raise RangeNotSatisfiable(size) from exc
            raise
        success = True
        body = response["Body"]

        def chunks() -> Iterator[bytes]:
            try:
                yield from body.iter_chunks(chunk_bytes)
            finally:
                body.close()

        length = response.get("ContentLength")
        return OpenObject(
            chunks(),
            int(length) if length is not None else None,
            response.get("ContentRange"),
            str(response.get("ContentType") or "application/octet-stream"),
        )
    finally:
        observe_optional_adapter_operation(
            adapter=_ADAPTER,
            operation="open_object",
            duration_seconds=time.perf_counter() - started,
            success=success,
        )


class Stored(NamedTuple):
    """One stored object. ``etag`` changes when its contents do; it is empty if unknown."""

    key: str
    size: int
    etag: str


def list_stored(settings: Settings) -> list[Stored]:
    """Every stored object."""
    ensure_bucket(settings)
    pages = _s3_client(settings).get_paginator("list_objects_v2")
    return [
        Stored(str(item["Key"]), int(item["Size"]), str(item.get("ETag") or "").strip('"'))
        for page in pages.paginate(Bucket=settings.object_storage_bucket)
        for item in page.get("Contents") or []
    ]


def list_prefix(settings: Settings, prefix: str) -> list[tuple[str, int]]:
    """The key and size of every object whose key starts with ``prefix``."""
    ensure_bucket(settings)
    pages = _s3_client(settings).get_paginator("list_objects_v2")
    return [
        (str(item["Key"]), int(item["Size"]))
        for page in pages.paginate(Bucket=settings.object_storage_bucket, Prefix=prefix)
        for item in page.get("Contents") or []
    ]


def list_objects(settings: Settings) -> list[tuple[str, int]]:
    """The key and size of every stored object."""
    return [(item.key, item.size) for item in list_stored(settings)]


def delete_object(settings: Settings, key: str) -> bool:
    """Delete one object and every stored version of it, so the space is freed.

    The bucket is versioned when Object Lock is on (audit legal holds), and a
    plain delete there only adds a delete marker. Studio media carries no
    retention, so each version can go. True when it was deleted or was already
    gone. Raises RuntimeError when object storage is disabled; other errors
    (auth, network, a retention lock) propagate so the caller keeps the asset row.
    """
    if not settings.object_storage_enabled:
        raise RuntimeError("object storage is disabled")
    started = time.perf_counter()
    success = False
    bucket = settings.object_storage_bucket
    try:
        client = _s3_client(settings)
        try:
            listed = client.list_object_versions(Bucket=bucket, Prefix=key)
            versions = [
                v
                for group in ("Versions", "DeleteMarkers")
                for v in (listed.get(group) or [] if isinstance(listed, dict) else [])
                if v.get("Key") == key and v.get("VersionId") not in (None, "", "null")
            ]
            for version in versions:
                client.delete_object(Bucket=bucket, Key=key, VersionId=version["VersionId"])
            if not versions:
                client.delete_object(Bucket=bucket, Key=key)
        except Exception as exc:
            if type(exc).__name__ in ("NoSuchKey", "ClientError") and _is_not_found(exc):
                success = True
                return True
            raise
        success = True
        return True
    finally:
        observe_optional_adapter_operation(
            adapter=_ADAPTER,
            operation="delete_object",
            duration_seconds=time.perf_counter() - started,
            success=success,
        )


def _error_code(exc: Exception) -> str:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return str(response.get("Error", {}).get("Code", ""))
    return ""


def _is_not_found(exc: Exception) -> bool:
    return _error_code(exc) in ("NoSuchKey", "404", "NotFound")
