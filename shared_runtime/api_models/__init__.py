"""What every operation of the public API answers, by operation.

The answers are JSON objects, so they are described as typed dictionaries: a field that may be
missing is told apart from one that may be null, and a field that is not described is allowed.
``api_answers`` puts them into the API descriptions and compares real answers with them.

A new gateway route needs an entry here. The orchestrator's route behind it answers the same,
because the gateway passes answers on as they are (``internal_operation``).
"""

from __future__ import annotations

from typing import Any, Final

from ..settings_report import SettingsReport
from . import casting, editing, files, studio
from . import operations as ops
from . import productions as prod
from .common import ErrorAnswer, ErrorInfo, RunStarted, StepStarted

__all__ = [
    "ANSWERS",
    "FILES",
    "PUBLIC",
    "STARTED",
    "ErrorAnswer",
    "ErrorInfo",
    "StepStarted",
    "internal_operation",
]

_ONE: Final = "/v1/productions/{production_id}"

# Operation -> what a successful answer is.
ANSWERS: Final[dict[str, Any]] = {
    "GET /": ops.ServiceName,
    "GET /health": ops.GatewayHealth,
    "GET /readyz": ops.GatewayReady,
    # Productions
    "GET /v1/productions": prod.ProductionPage,
    "POST /v1/productions": prod.CreatedProduction,
    f"GET {_ONE}": prod.ProductionDetail,
    f"DELETE {_ONE}": prod.TrashedProduction,
    f"POST {_ONE}/restore": prod.Production,
    f"POST {_ONE}/delete-for-good": prod.DeletedProduction,
    f"POST {_ONE}/producer": prod.ProducerTurn,
    f"POST {_ONE}/rights-review": prod.RightsVerdict,
    f"POST {_ONE}/lock-brief": prod.Production,
    f"POST {_ONE}/script": prod.ScriptOutcome,
    f"POST {_ONE}/approve-estimate": prod.Production,
    f"POST {_ONE}/edit-shot": editing.ShotEdited,
    f"POST {_ONE}/storyboard/generate": editing.StoryboardDrawn,
    f"GET {_ONE}/timeline": editing.Timeline,
    f"POST {_ONE}/repair-shot": editing.ShotRepaired,
    f"POST {_ONE}/language": editing.LanguageMade,
    f"POST {_ONE}/publishing": editing.PublishingSuggested,
    f"POST {_ONE}/own-picture": casting.PictureFollowed,
    f"POST {_ONE}/cast": casting.PictureFollowed,
    f"POST {_ONE}/series": casting.SeriesSet,
    f"POST {_ONE}/look": casting.LookSet,
    f"POST {_ONE}/timeline": RunStarted,
    f"POST {_ONE}/produce": RunStarted,
    f"GET {_ONE}/produce": prod.RunState,
    f"POST {_ONE}/stop": prod.StopAccepted,
    f"POST {_ONE}/draft": prod.Draft,
    f"POST {_ONE}/fix-plan": prod.FixPlan,
    f"POST {_ONE}/film-note": prod.FilmNote,
    f"POST {_ONE}/shots/{{shot_id}}/choice": prod.ClipChoice,
    f"GET {_ONE}/masters": files.Masters,
    f"GET {_ONE}/masters/{{asset_id}}/provenance": files.MasterProvenance,
    f"POST {_ONE}/review": prod.Production,
    f"GET {_ONE}/acts": prod.ActScreenings,
    f"POST {_ONE}/acts/{{act}}/review": prod.ReviewedProduction,
    f"GET {_ONE}/changes": prod.ChangeState,
    f"POST {_ONE}/changes": prod.ChangeState,
    f"POST {_ONE}/apply-changes": prod.ChangesStarted,
    f"GET {_ONE}/assets": files.AssetPage,
    f"POST {_ONE}/cleanup": files.CleanupReport,
    f"GET {_ONE}/bible": files.StoryBible,
    f"GET {_ONE}/status-sheet": files.StatusSheet,
    f"GET {_ONE}/creative-record": files.CreativeRecord,
    # The studio
    "GET /v1/studio/spend": studio.Spend,
    "GET /v1/studio/providers": studio.Providers,
    "GET /v1/studio/references": studio.ReferenceResults,
    "GET /v1/studio/looks": casting.Looks,
    "GET /v1/studio/benchmark": studio.BenchmarkRuns,
    "POST /v1/studio/benchmark": studio.BenchmarkOutcome,
    "POST /v1/studio/benchmark/stop": studio.BenchmarkStopping,
    # The activity log
    "GET /v1/audit": studio.DecisionPage,
    "GET /v1/audit/verify": studio.DecisionCheck,
    "POST /v1/audit/key-changes": studio.KeyChangeNoted,
    # Operations
    "GET /v1/operations/summary": ops.OperationsSummary,
    "GET /v1/operations/agents": ops.Crew,
    "GET /v1/operations/agent-integrations": ops.CrewIntegrations,
    "GET /v1/operations/events": list[ops.ActivityEvent],
    "GET /v1/operations/agent-events": list[ops.CrewEvent],
    "GET /v1/operations/settings": SettingsReport,
    "GET /v1/operations/health": ops.StudioHealth,
    "GET /v1/operations/alerts": list[ops.Alert],
    "POST /v1/operations/alerts/{alert_id}/state": ops.AlertState,
    # Maintenance
    "POST /v1/maintenance/diagnostics": studio.DiagnosticReport,
    "GET /v1/maintenance/backups": studio.Backups,
    "POST /v1/maintenance/backup": studio.MaintenanceJob,
    "POST /v1/maintenance/restore": studio.MaintenanceJob,
    "POST /v1/maintenance/restore-test": studio.MaintenanceJob,
    "GET /v1/maintenance/upkeep": studio.Upkeep,
    "GET /v1/maintenance/media-cleanup": studio.MediaCleanupPreview,
    "POST /v1/maintenance/media-cleanup": studio.MediaCleanupChoice,
    "POST /v1/maintenance/prune-audit": studio.PruneResult,
}

# Slow steps: with ``Prefer: respond-async`` these answer 202 and ``StepStarted`` instead.
STARTED: Final[frozenset[str]] = frozenset(
    {
        f"POST {_ONE}/producer",
        f"POST {_ONE}/rights-review",
        f"POST {_ONE}/script",
        f"POST {_ONE}/edit-shot",
        f"POST {_ONE}/own-picture",
        f"POST {_ONE}/repair-shot",
        f"POST {_ONE}/language",
        f"POST {_ONE}/publishing",
        f"POST {_ONE}/storyboard/generate",
        f"POST {_ONE}/changes",
        f"POST {_ONE}/draft",
        "POST /v1/studio/benchmark",
    }
)

# Operation -> status and media type of an answer that is not JSON.
FILES: Final[dict[str, dict[int, str]]] = {
    "GET /metrics": {200: "text/plain"},
    "GET /v1/audit/export": {200: "application/x-ndjson"},
    f"GET {_ONE}/export": {200: "application/zip"},
    f"GET {_ONE}/export/editors": {200: "application/zip"},
    # The type of the file itself, such as video/mp4 or image/png.
    f"GET {_ONE}/assets/{{asset_id}}/content": {200: "*/*", 206: "*/*"},
    "GET /v1/stream/state": {200: "text/event-stream"},
}

# Not an answer of its own, but part of the public API.
ALSO: Final[dict[str, Any]] = {"StreamEvent": ops.StreamEvent}

# These describe the gateway itself; nothing behind it answers the same.
PUBLIC: Final[frozenset[str]] = frozenset(
    {"GET /", "GET /health", "GET /readyz", "GET /metrics", "GET /v1/stream/state"}
)
_ELSEWHERE: Final[dict[str, str]] = {
    f"DELETE {_ONE}": "POST /internal/productions/{production_id}/trash"
}


def internal_operation(operation: str) -> str | None:
    """The orchestrator's operation behind one of the gateway, or None for the gateway's own."""
    if operation in PUBLIC:
        return None
    return _ELSEWHERE.get(operation) or operation.replace(" /v1/", " /internal/", 1)
