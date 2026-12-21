"""Dependency-ordered scheduling for production slices.

Kahn's topological sort with deterministic tie-breaking, then grouping into
parallel waves whose slices never share a target "file" (a reference image, a
shot, a master). Moved here from the software factory's slice scheduler in
theStudio build-out PR 10.
"""

from __future__ import annotations

import heapq
import logging
from typing import Any

LOGGER = logging.getLogger(__name__)


def _normalized_slice_files(slice_spec: dict[str, Any]) -> set[str]:
    files = slice_spec.get("files") or []
    result: set[str] = set()
    for item in files:
        cleaned = str(item or "").strip().replace("\\", "/").lstrip("/").lower()
        if cleaned:
            result.add(cleaned)
    return result


def topological_sort_slices(slices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort slices topologically by ``depends_on`` with deterministic tie-breaking.

    Unknown dependency IDs are ignored, and any cyclic remainder falls back to its
    original relative order instead of raising.
    """
    normalized: list[dict[str, Any]] = []
    id_to_index: dict[str, int] = {}
    for idx, item in enumerate(slices):
        if not isinstance(item, dict):
            continue
        copy_item = dict(item)
        slice_id = str(copy_item.get("id") or f"slice-{idx + 1}").strip()
        copy_item["id"] = slice_id
        normalized.append(copy_item)
        id_to_index.setdefault(slice_id, len(normalized) - 1)

    n = len(normalized)
    if n <= 1:
        return normalized

    in_degree = [0] * n
    dependents: list[list[int]] = [[] for _ in range(n)]
    for idx, item in enumerate(normalized):
        deps = item.get("depends_on") or []
        if not isinstance(deps, list):
            continue
        seen_deps: set[int] = set()
        for raw_dep in deps:
            dep_id = str(raw_dep or "").strip()
            dep_idx = id_to_index.get(dep_id)
            if dep_idx is None or dep_idx == idx or dep_idx in seen_deps:
                continue
            seen_deps.add(dep_idx)
            dependents[dep_idx].append(idx)
            in_degree[idx] += 1

    ready: list[int] = [i for i in range(n) if in_degree[i] == 0]
    heapq.heapify(ready)
    ordered_indices: list[int] = []
    visited = [False] * n

    while ready:
        current = heapq.heappop(ready)
        visited[current] = True
        ordered_indices.append(current)
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                heapq.heappush(ready, nxt)

    if len(ordered_indices) < n:
        LOGGER.warning("Cycle detected in slice dependencies; preserving remaining input order.")
        for idx in range(n):
            if not visited[idx]:
                ordered_indices.append(idx)

    return [normalized[idx] for idx in ordered_indices]


def group_slices_into_waves(ordered_slices: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group topologically ordered slices into dependency-safe parallel waves.

    Two slices share a wave only when:
    1. Every ``depends_on`` ID completed in a strictly earlier wave.
    2. Their normalized target ``files`` sets are strictly disjoint.
    Slices declaring zero target files serialize alone so parallel workers can
    never race on an undeclared file.
    """
    pending = list(ordered_slices)
    known_ids = {str(s.get("id") or "") for s in pending if s.get("id")}
    completed_ids: set[str] = set()
    waves: list[list[dict[str, Any]]] = []

    while pending:
        wave: list[dict[str, Any]] = []
        claimed_files: set[str] = set()
        remaining: list[dict[str, Any]] = []

        for spec in pending:
            deps = [
                str(d).strip()
                for d in (spec.get("depends_on") or [])
                if str(d).strip() in known_ids
            ]
            deps_ready = all(dep in completed_ids for dep in deps)
            if not deps_ready:
                remaining.append(spec)
                continue

            slice_files = _normalized_slice_files(spec)
            if not slice_files:
                if not wave:
                    wave.append(spec)
                else:
                    remaining.append(spec)
                continue

            if wave and not _normalized_slice_files(wave[0]):
                remaining.append(spec)
                continue

            if slice_files.isdisjoint(claimed_files):
                wave.append(spec)
                claimed_files.update(slice_files)
            else:
                remaining.append(spec)

        if not wave:
            wave.append(remaining.pop(0))

        waves.append(wave)
        for spec in wave:
            sid = str(spec.get("id") or "")
            if sid:
                completed_ids.add(sid)
        pending = remaining

    return waves
