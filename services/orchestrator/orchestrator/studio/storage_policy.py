"""The media storage policy (build-out PR 12b): size limits, retention and cleanup.

Episodes multiply what a production stores: every take, every alternate from a
second model, every re-render. The policy caps the size of one stored file per
kind and decides which files can go once they are no longer used:

- takes that lost: clips that are not the shot's selected take, its model
  comparison winner, or its newest clip;
- superseded renders: masters (and their captions) older than the newest one
  for the same platform or cutdown;
- superseded voice lines, music beds, thumbnails and drafts.

References, storyboards and everything the current cut uses are always kept.
Files of a live production stay for ``retention_days`` so an alternate take can
still be picked; a delivered or cancelled production can be cleaned at once.
Two asset rows can point at one stored file (a thumbnail can reuse a storyboard
frame), so a file is deleted only when no kept asset uses it. Pure: deletion is
``studio_storage.py``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from .comic import COMIC_ROLE
from .shoot import REFERENCE_ROLES, STYLE_REF_ROLE

MB: Final[int] = 1024 * 1024
DEFAULT_LIMITS_MB: Final[dict[str, int]] = {
    "image": 25,
    "video": 512,
    "voice": 100,
    "music": 200,
    "sfx": 50,
    "caption": 5,
    "master": 4096,
}
DEFAULT_RETENTION_DAYS: Final[int] = 14
MAX_RETENTION_DAYS: Final[int] = 36_500
POLICY_ENV: Final[str] = "STUDIO_STORAGE_POLICY_JSON"
POLICY_KEYS: Final[tuple[str, ...]] = ("limits_mb", "retention_days")
FINISHED_STATUSES: Final[frozenset[str]] = frozenset({"delivered", "cancelled"})
ALWAYS_KEPT_ROLES: Final[frozenset[str]] = frozenset(
    {*REFERENCE_ROLES, STYLE_REF_ROLE, "storyboard", COMIC_ROLE}
)
# The joined clips of a film that is not finished; only the newest is worth keeping.
DRAFT_ROLE: Final[str] = "draft"
PURGED_PREFIX: Final[str] = "purged://"
DROPPED_TAKE_STATUSES: Final[frozenset[str]] = frozenset({"rejected", "failed"})


class AssetTooLarge(RuntimeError):
    """A generated or rendered file is over the policy's size limit for its kind."""


class PolicyInvalid(RuntimeError):
    """The storage settings have a mistake, so nothing may be deleted under them."""


@dataclass(frozen=True, slots=True)
class StoragePolicy:
    """The limits and retention in force, and what is wrong with the settings, if anything.

    A setting that cannot be used keeps its default here, so size checks and the cleanup
    preview still work; deleting is refused while there are ``problems``.
    """

    limits_bytes: dict[str, int] = field(
        default_factory=lambda: {k: v * MB for k, v in DEFAULT_LIMITS_MB.items()}
    )
    retention_days: int = DEFAULT_RETENTION_DAYS
    problems: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "limits_mb": {k: round(v / MB, 2) for k, v in sorted(self.limits_bytes.items())},
            "retention_days": self.retention_days,
            "problems": list(self.problems),
        }


def _shown(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 80 else f"{text[:77]}..."


def _finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float
        return False


def load_policy(raw: str | None) -> StoragePolicy:
    """The policy, with ``{"limits_mb": {...}, "retention_days": n}`` overrides.

    Every value that cannot be used is named in ``problems``, with what is allowed.
    """
    limits = {k: v * MB for k, v in DEFAULT_LIMITS_MB.items()}
    if not raw or not raw.strip():
        return StoragePolicy(limits_bytes=limits)
    example = '{"limits_mb": {"video": 512}, "retention_days": 14}'
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        problem = f"{POLICY_ENV} is not valid JSON ({exc}); write it like {example}"
        return StoragePolicy(limits_bytes=limits, problems=(problem,))
    if not isinstance(data, dict):
        problem = f"{POLICY_ENV} is {_shown(data)}; it must be an object like {example}"
        return StoragePolicy(limits_bytes=limits, problems=(problem,))

    problems = [
        f"{POLICY_ENV} has an unknown setting {_shown(key)}; allowed: {', '.join(POLICY_KEYS)}"
        for key in data
        if key not in POLICY_KEYS
    ]
    overrides = data.get("limits_mb", {})
    if not isinstance(overrides, dict):
        problems.append(
            f"{POLICY_ENV} limits_mb is {_shown(overrides)}; "
            "it must be an object of sizes in MB per kind"
        )
        overrides = {}
    for kind, value in overrides.items():
        if kind not in limits:
            problems.append(
                f"{POLICY_ENV} limits_mb has an unknown kind {_shown(kind)}; "
                f"allowed: {', '.join(DEFAULT_LIMITS_MB)}"
            )
        elif not _finite(value) or value <= 0 or not _finite(value * MB):
            problems.append(
                f"{POLICY_ENV} limits_mb.{kind} is {_shown(value)}; "
                "it must be a number of MB above 0"
            )
        else:
            limits[kind] = int(value * MB)
    days = data.get("retention_days", DEFAULT_RETENTION_DAYS)
    if not _finite(days) or days != int(days) or not 0 <= days <= MAX_RETENTION_DAYS:
        problems.append(
            f"{POLICY_ENV} retention_days is {_shown(days)}; "
            f"it must be a whole number of days from 0 to {MAX_RETENTION_DAYS}"
        )
        days = DEFAULT_RETENTION_DAYS
    return StoragePolicy(limits_bytes=limits, retention_days=int(days), problems=tuple(problems))


def require_valid(policy: StoragePolicy) -> None:
    """Raise ``PolicyInvalid`` when the settings have a mistake."""
    if policy.problems:
        raise PolicyInvalid(
            "nothing was deleted, because the storage settings have a mistake: "
            + "; ".join(policy.problems)
        )


def check_size(policy: StoragePolicy, kind: str, size: int) -> None:
    """Raise ``AssetTooLarge`` when a file is over its kind's limit."""
    limit = policy.limits_bytes.get(kind)
    if limit is not None and size > limit:
        raise AssetTooLarge(
            f"the {kind} file is {size / MB:.1f} MB, over the {limit / MB:.0f} MB limit"
        )


@dataclass(slots=True)
class CleanupPlan:
    """What a cleanup would delete, and why."""

    purge: list[dict[str, Any]] = field(default_factory=list)
    kept: int = 0
    waiting: int = 0  # unused, but still inside the retention window

    @property
    def bytes(self) -> int:
        return sum(int(p.get("bytes") or 0) for p in self.purge)

    def to_dict(self) -> dict[str, Any]:
        return {
            "purge": list(self.purge),
            "purge_count": len(self.purge),
            "purge_bytes": self.bytes,
            "kept": self.kept,
            "waiting": self.waiting,
        }


def _stored(asset: Mapping[str, Any]) -> bool:
    return str(asset.get("uri") or "").startswith("s3://")


def _created(asset: Mapping[str, Any]) -> datetime | None:
    raw = asset.get("created_at")
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(raw))
    except TypeError, ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _newest(assets: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The most recently created asset; one with an unreadable date counts as oldest."""
    floor = datetime.min.replace(tzinfo=UTC)
    return max(assets, key=lambda a: _created(a) or floor, default=None)


def unused_assets(
    assets: Sequence[Mapping[str, Any]],
    takes: Sequence[Mapping[str, Any]],
    used_clips: Mapping[str, str],
) -> dict[str, str]:
    """Stored assets the production no longer uses, with the reason for each.

    ``used_clips`` maps shot id to the clip the cut uses (selected take or
    comparison winner); the newest clip of every shot is kept as well.
    """
    stored = [a for a in assets if _stored(a)]
    keep: set[str] = set(used_clips.values())
    unused: dict[str, str] = {}
    by_shot: dict[str, list[Mapping[str, Any]]] = {}
    by_role: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for asset in stored:
        kind, role = str(asset.get("kind")), str(asset.get("role") or "")
        if role in ALWAYS_KEPT_ROLES:
            keep.add(str(asset["asset_id"]))
        elif kind == "video" and role == "clip":
            by_shot.setdefault(str(asset.get("shot_id") or ""), []).append(asset)
        elif kind == "voice":
            language = str((asset.get("metadata") or {}).get("language") or "")
            line = f"{asset.get('shot_id') or ''} {language}"
            by_role.setdefault(("voice", line), []).append(asset)
        elif kind in {"master", "caption", "music"} or role in {"thumbnail", DRAFT_ROLE}:
            by_role.setdefault((kind, role), []).append(asset)
        else:
            keep.add(str(asset["asset_id"]))
    for clips in by_shot.values():
        newest = _newest(clips)
        if newest is not None:
            keep.add(str(newest["asset_id"]))
        for clip in clips:
            if str(clip["asset_id"]) not in keep:
                unused[str(clip["asset_id"])] = "take not used in the cut"
    for (kind, _role), group in by_role.items():
        newest = _newest(group)
        for asset in group:
            if newest is not None and asset is not newest:
                unused[str(asset["asset_id"])] = f"superseded {kind}"
            else:
                keep.add(str(asset["asset_id"]))
    for take in takes:
        asset_id = str(take.get("asset_id") or "")
        if (
            take.get("status") in DROPPED_TAKE_STATUSES
            and asset_id
            and asset_id not in used_clips.values()
        ):
            unused[asset_id] = f"{take.get('status')} take"
    return {asset_id: why for asset_id, why in unused.items() if asset_id not in keep}


def plan_cleanup(
    production: Mapping[str, Any],
    assets: Sequence[Mapping[str, Any]],
    takes: Sequence[Mapping[str, Any]],
    used_clips: Mapping[str, str],
    policy: StoragePolicy,
    *,
    now: datetime | None = None,
) -> CleanupPlan:
    """Which stored files can be deleted now under the policy."""
    now = now or datetime.now(UTC)
    finished = production.get("status") in FINISHED_STATUSES
    cutoff = now - timedelta(days=policy.retention_days)
    unused = unused_assets(assets, takes, used_clips)
    by_id = {str(a["asset_id"]): a for a in assets}
    kept_uris = {
        str(a.get("uri")) for a in assets if _stored(a) and str(a["asset_id"]) not in unused
    }
    plan = CleanupPlan(kept=sum(1 for a in assets if _stored(a)) - len(unused))
    for asset_id, reason in sorted(unused.items()):
        asset = by_id.get(asset_id)
        if asset is None or not _stored(asset):
            continue
        created = _created(asset)
        if not finished and (created is None or created > cutoff):
            plan.waiting += 1
            continue
        uri = str(asset.get("uri"))
        plan.purge.append(
            {
                "asset_id": asset_id,
                "kind": asset.get("kind"),
                "role": asset.get("role"),
                "shot_id": asset.get("shot_id"),
                "uri": uri,
                "reason": reason,
                "bytes": int((asset.get("metadata") or {}).get("bytes") or 0),
                # The row goes; the file stays while a kept asset still points at it.
                "delete_object": uri not in kept_uris,
            }
        )
    return plan
