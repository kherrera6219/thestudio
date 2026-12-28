"""The studio as a whole: money, providers, references, benchmark and the log of decisions."""

from __future__ import annotations

from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import Field

from .common import StoragePolicy, Terms


class Spend(TypedDict):
    """This month's settled and reserved spending against the monthly cap."""

    period: str
    settled_usd: float
    settled_jobs: int
    reserved_usd: float
    open_jobs: int
    monthly_cap_usd: float | None
    remaining_usd: float | None


class ProviderState(TypedDict, total=False):
    provider: str
    model: str
    key_in_environment: bool
    needs: str
    default: bool
    terms: Terms


class Providers(TypedDict):
    """The media providers with their models, prices and terms."""

    provider: str
    models: dict[str, str]
    model_warnings: Annotated[
        list[str], Field(description="Settings that name a model its provider shut down.")
    ]
    unconfigured_kinds: list[str]
    key_in_environment: bool
    rates: dict[str, float]
    terms: Terms
    compare_takes: str
    sfx_provider: ProviderState | None
    video_providers: list[ProviderState]
    video_routes: dict[str, str]
    video_terms: dict[str, Terms]
    storage_policy: StoragePolicy


class ReferenceHit(TypedDict):
    asset_id: str
    production_id: str
    production_title: str
    series: str
    subject: str | None
    name: str
    description: str
    voice: str
    uri: str
    created_at: str
    score: float | None


class ReferenceResults(TypedDict):
    query: str
    series: str
    results: list[ReferenceHit]


class BenchmarkResult(TypedDict, total=False):
    key: str
    score: float
    checks: dict[str, float | None]
    notes: list[str]
    drafts: int
    shots: int
    runtime_s: float
    source: str
    writer_model: str | None
    editor_model: str | None


class BenchmarkRun(TypedDict):
    run_id: str
    label: str
    created_at: str
    aggregate: dict[str, Any]
    models: dict[str, Any]
    results: list[BenchmarkResult]


class BenchmarkComparison(TypedDict):
    previous_run_id: str | None
    average_delta: float | None
    briefs: dict[str, float]


class BenchmarkOutcome(BenchmarkRun):
    comparison: BenchmarkComparison


class BenchmarkStarted(TypedDict):
    """The benchmark that was started last, also when it was never scored."""

    status: str
    error: str | None
    started_at: str
    finished_at: str | None


class BenchmarkRuns(TypedDict):
    runs: list[BenchmarkRun]
    last_started: BenchmarkStarted | None


class BenchmarkStopping(TypedDict):
    status: str
    stop_requested_at: str | None


class Decision(TypedDict):
    """One line of the activity log."""

    seq: int
    at: str
    actor: str
    key_id: str
    action: str
    production_id: str | None
    detail: dict[str, Any]
    prev_hash: str
    hash: str


class DecisionPage(TypedDict):
    entries: list[Decision]
    next_before: Annotated[int | None, Field(description="Give it back as `before`.")]


class DecisionCheck(TypedDict):
    """Whether the log is whole and unchanged."""

    state: Literal["verified", "not_verified", "empty"]
    checked_at: str
    entries: int
    last_seq: int | None
    last_hash: str | None
    seal_id: Annotated[str, Field(description="The short name of the key that signs exports.")]
    problems: list[str]
    notes: list[str]


class KeyChangeNoted(TypedDict):
    seq: int


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------


class Backup(TypedDict):
    name: str
    kind: Literal["scheduled", "manual", "before_update", "before_restore"]
    created_at: str
    with_media: bool
    productions: int
    media_files: int
    bytes: int
    added_bytes: Annotated[
        int, Field(description="What it took on the disk: media of earlier backups is shared.")
    ]


class MaintenanceJob(TypedDict):
    kind: Literal["backup", "restore", "restore_test"]
    status: Literal["running", "finished", "failed"]
    error: str | None
    result: dict[str, Any] | None
    request_id: Annotated[str, Field(description="Finds it in the logs.")]


class Backups(TypedDict):
    folder: str
    backups: list[Backup]
    job: MaintenanceJob | None


class UpkeepTask(TypedDict):
    task: Literal["backup", "restore_test", "trash", "history", "media_cleanup"]
    running: bool
    last_ok_at: str | None
    error: str | None
    failed_at: str | None
    next_run_at: str | None
    result: dict[str, Any] | None


class MediaCleanupChoice(TypedDict):
    enabled: bool
    days: int


class Upkeep(TypedDict):
    """What the studio does by itself."""

    on: Annotated[bool, Field(description="False when STUDIO_UPKEEP switches all of it off.")]
    waiting: Annotated[bool, Field(description="A film is being worked on: nothing starts now.")]
    tasks: list[UpkeepTask]
    media_cleanup: MediaCleanupChoice


class CleanupFile(TypedDict):
    asset_id: str
    kind: str
    shot_id: str | None
    reason: str
    bytes: int


class CleanupFilm(TypedDict):
    production_id: str
    title: str
    delivered_at: str | None
    files: list[CleanupFile]
    bytes: int


class MediaCleanupPreview(TypedDict):
    days: int
    films: list[CleanupFilm]
    files: int
    bytes: int
    problems: list[str]


class PrunedTable(TypedDict):
    table_name: str
    rows_deleted: int


class PruneResult(TypedDict):
    generated_at: str
    retention_days: int
    total_rows_deleted: int
    tables: list[PrunedTable]


class DiagnosticReport(TypedDict):
    """The studio's state for support, without secrets and without what a person typed."""

    name: str
    created_at: str
    system: str
    python: str
    environment: str
    settings: Annotated[
        dict[str, Any], Field(description="How each is set: on, a number, a choice, or just set.")
    ]
    settings_problems: list[str]
    database: dict[str, Any] | None
    providers: dict[str, Any]
    problems: NotRequired[list[str]]
