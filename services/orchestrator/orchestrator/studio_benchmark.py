"""studio_benchmark.py — run the fixed test briefs and score them (build-out PR 8).

Every run writes each test brief's script with the live writing roles, has
Legal review it, scores it with ``studio/benchmark.py`` and stores the result,
so a change of model or prompt shows up as a score change against the last
run. No media is generated: a run costs a few text calls per brief.
"""

from __future__ import annotations

import asyncio
from typing import Any

from . import storage_benchmark, storage_spend, studio_writing
from .studio import activity
from .studio import benchmark as bench


async def score_brief(raw: dict[str, Any]) -> dict[str, Any]:
    """Write, review and score one test brief."""
    brief = bench.load_test_brief(raw["key"])
    try:
        result = await studio_writing.write_script(brief.to_dict())
        rights = await studio_writing.review_script_rights(
            result.scenes, content_type=brief.content_type
        )
    except storage_spend.SpendRefused:
        raise
    except Exception as exc:
        return {"key": raw["key"], "score": None, "error": str(exc)[:300]}
    scored = bench.score_script(
        brief,
        result.scenes,
        editor_approved=result.review.approved,
        rights_flags=0 if rights.clear else max(1, len(rights.flags)),
        drafts=result.drafts,
    )
    return {
        "key": raw["key"],
        **scored,
        "source": result.source,
        "writer_model": result.writer_model,
        "editor_model": result.review.model,
        "drafts": result.drafts,
    }


async def run_benchmark(
    settings: Any, *, label: str = "", keys: list[str] | None = None
) -> dict[str, Any]:
    """Score every test brief (or ``keys``), store the run and compare it with the last."""
    briefs = [b for b in bench.TEST_BRIEFS if not keys or b["key"] in keys]
    if not briefs:
        raise LookupError("no test brief matches")
    with activity.studio_work():
        results = [await score_brief(raw) for raw in briefs]
    summary = bench.aggregate(results)
    models = sorted({r.get("writer_model") or "" for r in results} - {""})
    previous = await asyncio.to_thread(storage_benchmark.list_runs, settings, limit=1)
    run = await asyncio.to_thread(
        storage_benchmark.record_run,
        settings,
        label=label,
        average_score=summary["average"],
        results=results,
        models={"writers": models},
    )
    run["aggregate"] = summary
    run["comparison"] = bench.compare(run, previous[0] if previous else None)
    return run
