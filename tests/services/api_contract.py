"""The shape of an API answer: how it is read, stored and compared (``test_api_contract.py``).

A shape keeps field names and types and no values:

- ``"string"``, ``"number"``, ``"boolean"``, ``"null"``; ``"null|string"`` when both were
  seen. JSON has one kind of number, so 1 and 1.0 are the same.
- an object is ``{"field": shape}``. ``"field?"`` was missing from some items of a list.
- a list is ``[shape]``, one shape for all its items, or ``[]`` when it was empty.
- ``{"$each": shape}`` is an object whose field names are data, such as shot ids.
- ``{"$any": [shape, ...]}`` holds a list or an object together with another type.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

EACH = "$each"
ANY = "$any"
# The case every production route needs: its answer for an id nobody has.
MISSING = "no such production"

# Objects whose field names are ids, names or settings: the end of the path to them.
MAPS = (
    "comparison.briefs",
    "entries[].detail",
    "embedded_tags",
    "lane_activity.lanes",
    "llm_model_counts",
    "llm_provider_counts",
    "look_changes",
    "pod_counts",
    "providers.providers",
    "providers.providers.*.models",
    "redos",
    "settings",
    "shot_costs",
    "state_counts",
    "style_guide.characters",
    "style_guide.locations",
    "takes_by_provider",
    "tier_counts",
)


# ---------------------------------------------------------------------------
# From a value to its shape
# ---------------------------------------------------------------------------


def shape_of(value: Any, path: str = "") -> Any:
    """The shape of one JSON value."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return [merge(shape_of(item, f"{path}[]") for item in value)] if value else []
    if f".{path}".endswith(tuple(f".{name}" for name in MAPS)):
        return {EACH: merge(shape_of(v, f"{path}.*") for v in value.values())} if value else {}
    return {k: shape_of(v, f"{path}.{k}" if path else k) for k, v in sorted(value.items())}


def _parts(shape: Any) -> dict[str, Any]:
    """A shape split by JSON type: ``{"null": None, "object": {...}}``."""
    if isinstance(shape, str):
        return dict.fromkeys(shape.split("|"))
    if isinstance(shape, list):
        return {"array": shape}
    if ANY in shape:
        return {kind: body for part in shape[ANY] for kind, body in _parts(part).items()}
    return {"object": shape}


def merge(shapes: Iterable[Any]) -> Any:
    """One shape that covers all of them."""
    parts = [_parts(shape) for shape in shapes]
    simple = sorted({kind for part in parts for kind, body in part.items() if body is None})
    merged: list[Any] = ["|".join(simple)] if simple else []
    objects = [part["object"] for part in parts if "object" in part]
    arrays = [part["array"][0] for part in parts if part.get("array")]
    if objects:
        merged.append(_merge_objects(objects))
    if any("array" in part for part in parts):
        merged.append([merge(arrays)] if arrays else [])
    return merged[0] if len(merged) == 1 else {ANY: merged}


def _merge_objects(objects: list[dict[str, Any]]) -> dict[str, Any]:
    if any(EACH in obj for obj in objects):
        return {EACH: merge(obj[EACH] for obj in objects if EACH in obj)}
    merged: dict[str, Any] = {}
    for name in sorted({key.rstrip("?") for obj in objects for key in obj}):
        found = [obj[k] for obj in objects for k in (name, f"{name}?") if k in obj]
        always = all(name in obj for obj in objects)
        merged[name if always else f"{name}?"] = merge(found)
    return merged


# ---------------------------------------------------------------------------
# Comparing with the stored shape
# ---------------------------------------------------------------------------


def breaks(stored: Any, current: Any, path: str = "") -> list[str]:
    """What a caller that relies on ``stored`` would miss in ``current``.

    New fields are fine, and so is a value that is no longer null. A field that went away,
    is now sometimes missing, lost a type or gained one (null included) is a break.
    """
    where = path or "the answer"
    was, now = _parts(stored), _parts(current)
    # "null" may go away when the field also had values; alone, it was all there was.
    needed = [kind for kind in was if kind != "null" or len(was) == 1]
    problems = [f"{where}: {k} is gone, it is now {_name(now)}" for k in needed if k not in now]
    if not problems:
        new = [kind for kind in now if kind not in was]
        problems = [f"{where}: can now be {kind}, it was {_name(was)}" for kind in new]
    if "object" in was and "object" in now:
        problems += _object_breaks(was["object"], now["object"], path)
    if was.get("array") and "array" in now:
        if now["array"]:
            problems += breaks(was["array"][0], now["array"][0], f"{path}[]")
        else:
            problems.append(f"{where}: the list is empty, it had items")
    return problems


def _object_breaks(stored: dict[str, Any], current: dict[str, Any], path: str) -> list[str]:
    if EACH in stored:
        if EACH not in current:
            return [f"{path or 'the answer'}: is empty, it had entries"]
        return breaks(stored[EACH], current[EACH], f"{path}.*")
    problems: list[str] = []
    for key, shape in stored.items():
        name = key.rstrip("?")
        where = f"{path}.{name}" if path else name
        if name in current:
            problems += breaks(shape, current[name], where)
        elif f"{name}?" in current:
            if not key.endswith("?"):
                problems.append(f"{where}: is now sometimes missing")
            problems += breaks(shape, current[f"{name}?"], where)
        else:
            problems.append(f"{where}: is gone")
    return problems


def _name(parts: Mapping[str, Any]) -> str:
    return " or ".join(sorted(parts))


def sample_breaks(stored: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """Compare every case of one operation: status, content type, headers and body."""
    problems: list[str] = []
    for case, was in stored.items():
        now = current.get(case)
        if now is None:
            problems.append(f"{case}: is stored, but the test no longer asks for it")
            continue
        for part in ("status", "content_type"):
            if was[part] != now[part]:
                problems.append(f"{case}: {part} is {now[part]}, it was {was[part]}")
        gone = set(was.get("headers", [])) - set(now.get("headers", []))
        problems += [f"{case}: header {name} is gone" for name in sorted(gone)]
        problems += [f"{case}: {line}" for line in breaks(was["body"], now["body"])]
    problems += [f"{case}: has no stored sample" for case in current if case not in stored]
    return problems


# ---------------------------------------------------------------------------
# Which operations are covered
# ---------------------------------------------------------------------------


def operations(schema: Mapping[str, Any]) -> set[str]:
    """Every operation of an OpenAPI description, as ``GET /v1/productions``."""
    return {
        f"{method.upper()} {path}"
        for path, methods in schema["paths"].items()
        for method in methods
        if method in {"get", "post", "put", "patch", "delete"}
    }


def file_name(operation: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", operation.lower()).strip("_") + ".json"


def coverage_gaps(
    schema: Mapping[str, Any], samples: Mapping[str, dict[str, Any]], exempt: Mapping[str, str]
) -> list[str]:
    """Operations without the samples they need, and samples without an operation."""
    known = operations(schema)
    problems = [f"{op}: is not in the OpenAPI description" for op in {*samples, *exempt} - known]
    for op in known - set(exempt):
        statuses = {case["status"] for case in samples.get(op, {}).values()}
        needed = {"a success": any(200 <= s < 300 for s in statuses)}
        if op.split(" ")[1].startswith("/v1/"):
            needed["a 401"] = 401 in statuses
            needed["a 403"] = 403 in statuses
        if "{production_id}" in op:
            needed["a production that does not exist"] = MISSING in samples.get(op, {})
        problems += [f"{op}: has no sample of {what}" for what, ok in needed.items() if not ok]
    return sorted(problems)
