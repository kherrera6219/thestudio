"""Productions: the lists, one film from its brief to its masters, and its files."""

from __future__ import annotations

from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import Field

from .common import RightsFlag, RightsReview, RunStarted, StoragePolicy
from .reports import (
    ChangePlan,
    Chapter,
    CostHold,
    EstimateReport,
    FinalReview,
    OutlinePart,
    PipelineReport,
    ProducerQuestion,
    ProductionMetadata,
    QcReport,
    QcReview,
    RenderedTrailer,
    RenderReport,
    ReviewEntry,
    ScriptAct,
    ScriptReview,
    StoryboardFrame,
)


class ProductionBase(TypedDict):
    production_id: str
    title: str
    status: Annotated[
        str,
        Field(
            description="`draft`, `brief_locked`, `in_production`, `in_review`, `delivered` or "
            "`cancelled`."
        ),
    ]
    tier: str
    target_runtime_s: float | None
    cost_actual_usd: float
    cost_cap_usd: float | None
    created_at: str
    updated_at: str


class Production(ProductionBase):
    """A production with its brief and everything the studio stored about it."""

    project_id: str | None
    mission_id: str | None
    brief: Annotated[dict[str, Any], Field(description="The brief as far as it is decided.")]
    brief_locked_at: str | None
    cost_estimate_usd: float | None
    cost_remaining_usd: float | None
    created_by: str
    metadata: ProductionMetadata


class CreatedProduction(Production):
    brief_issues: Annotated[list[str], Field(description="What the brief still needs.")]


class Asked(TypedDict):
    """What a slow step was asked, in the person's words."""

    text: str
    picked: Annotated[bool, Field(description="Put together from the question cards, not typed.")]


class StepProblem(TypedDict):
    """The last slow step did not get to its end, and nothing has run since."""

    kind: str
    how: Literal["failed", "interrupted", "stopped"]
    error: str
    at: str
    asked: Asked
    request_id: Annotated[str, Field(description="Finds the step in the logs.")]


class RunningJob(TypedDict):
    kind: str
    step: Annotated[str | None, Field(description="In words that fit after `while`.")]
    started_at: str
    stop_requested_at: str | None
    stop_now: bool
    waiting_for: Annotated[int, Field(description="While stopping: jobs still at a provider.")]
    asked: Asked


class InterruptedRun(TypedDict):
    """The last run broke off because the studio stopped, and nothing has run since."""

    kind: str
    step: str | None
    at: str
    reason: str | None
    message: str
    request_id: Annotated[str, Field(description="Finds the run in the logs.")]


class StoppedRun(TypedDict):
    """The last run ended because a person pressed Stop, and nothing has run since."""

    kind: str
    step: str | None
    at: str
    by: str | None
    requested_at: str | None
    now: Annotated[bool, Field(description="It did not wait for the jobs that were out.")]
    open_orders: Annotated[int, Field(description="Jobs at a provider when Stop was pressed.")]
    message: str


class ShotRoute(TypedDict, total=False):
    """Which video model films a shot, and why."""

    shot_id: str
    shot_type: str
    provider: str
    alternate: str | None
    reason: str
    specialist_id: str


class ShotMetadata(TypedDict, total=False):
    narration: str
    qc: QcReview
    qc_redos: int
    qc_feedback: str
    left_out: bool
    route: ShotRoute
    revisions: list[Any]


class Shot(TypedDict):
    id: str
    scene_id: str
    ordinal: int
    description: str
    duration_s: float | None
    status: str
    dialogue: str | None
    narration: Annotated[str, Field(description="Spoken by the narrator over this shot.")]
    characters: list[str]
    location: str | None
    camera: str | None
    style: str | None
    vfx: bool
    selected_take_id: str | None
    metadata: ShotMetadata
    created_at: str
    updated_at: str


class Scene(TypedDict):
    id: str
    ordinal: int
    title: str
    summary: str | None
    act: str
    chapter: str
    shots: list[Shot]


class ProductionDetail(Production):
    """A production with its scenes and what is running on it."""

    scenes: list[Scene]
    running_job: RunningJob | None
    interrupted_run: InterruptedRun | None
    stopped_run: StoppedRun | None
    step_problem: Annotated[
        StepProblem | None, Field(description="Why the last slow step did not get to its end.")
    ]


class ProductionEntry(ProductionBase):
    """A production in a list. With ``summary`` it has no brief and no reports."""

    run_status: NotRequired[str | None]
    sample: NotRequired[bool]
    deleted_at: NotRequired[str]
    deleted_by: NotRequired[str | None]
    removed_after: Annotated[
        NotRequired[str | None], Field(description="Only in the trash: when it goes for good.")
    ]
    days_left: NotRequired[int | None]
    project_id: NotRequired[str | None]
    mission_id: NotRequired[str | None]
    brief: NotRequired[dict[str, Any]]
    brief_locked_at: NotRequired[str | None]
    cost_estimate_usd: NotRequired[float | None]
    cost_remaining_usd: NotRequired[float | None]
    created_by: NotRequired[str]
    metadata: NotRequired[ProductionMetadata]


class ProductionPage(TypedDict):
    productions: list[ProductionEntry]
    count: Annotated[int, Field(description="How many are on this page.")]
    total: Annotated[int, Field(description="How many match in all.")]
    status_counts: Annotated[
        dict[str, int], Field(description="Every production by its status, whatever is asked.")
    ]
    next_cursor: str | None
    trash_days: NotRequired[int | None]


class TrashedProduction(TypedDict):
    production_id: str
    title: str
    deleted_at: str
    removed_after: str | None
    days_left: int | None


class DeletedProduction(TypedDict):
    production_id: str
    deleted: bool


class ProducerTurn(TypedDict):
    production_id: str
    reply: str
    questions: list[ProducerQuestion]
    brief: dict[str, Any]
    brief_issues: list[str]
    source: str
    estimate: EstimateReport | None


class RightsVerdict(TypedDict):
    production_id: str
    clear: bool
    checked_by: str
    digest: str
    flags: list[RightsFlag]
    model: str | None
    phrase_flags: list[str]


class ShotPlanStored(TypedDict):
    production_id: str
    scene_count: int
    shot_count: int
    runtime_s: float
    warnings: list[str]


class ScriptOutcome(TypedDict):
    """What the Story department made: a stored shot plan, or why there is none."""

    production_id: str
    status: Annotated[
        str, Field(description="`ready`, `needs_approval`, `needs_revision` or `rights_blocked`.")
    ]
    brief_digest: str
    drafts: int
    source: str
    writer_model: str | None
    review: ScriptReview
    history: list[ScriptReview]
    fact_check: NotRequired[Any]
    outline: NotRequired[list[OutlinePart]]
    outline_source: NotRequired[str]
    acts: NotRequired[list[ScriptAct]]
    draft: NotRequired[list[Any]]
    rights_review: NotRequired[RightsReview]
    storyboard: NotRequired[list[StoryboardFrame]]
    estimate: NotRequired[EstimateReport]
    plan: NotRequired[ShotPlanStored]
    cost_hold: NotRequired[CostHold | None]


class RunState(TypedDict):
    """Where the studio's run stands: the last reports of its steps."""

    production_id: str
    status: str
    running: bool
    notes_waiting: Annotated[
        bool, Field(description="Nobody has agreed yet to what the notes change.")
    ]
    pipeline: PipelineReport
    qc: QcReport
    render: RenderReport


class StopAccepted(TypedDict):
    production_id: str
    status: str
    kind: str
    step: str | None
    started_at: str
    stop_requested_at: str | None
    stop_now: bool
    requested_by: str | None
    waiting_for: int | None


class ChangesStarted(RunStarted):
    agreed_usd: float
    skipped: list[str]


class ChangeBudget(TypedDict):
    cost_cap_usd: float | None
    spent_usd: float
    reserved_usd: float
    left_usd: float | None
    monthly_left_usd: float | None


class ChangeState(TypedDict):
    production_id: str
    status: str
    open_notes: list[ReviewEntry]
    plan: ChangePlan | None
    budget: ChangeBudget
    busy: Annotated[str | None, Field(description="The job that holds the production now.")]
    step_problem: Annotated[
        StepProblem | None, Field(description="Why the notes were not read to the end.")
    ]


class ActScreening(TypedDict):
    act: int
    title: str
    master_asset_id: str
    decision: Literal["pending", "approved", "changes"]
    notes: str
    at: str | None


class ActScreenings(TypedDict):
    production_id: str
    acts: list[ActScreening]
    waiting_on: list[int]
    trailer: RenderedTrailer | None


class ReviewedProduction(Production):
    acts: list[ActScreening]


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


class Disclosure(TypedDict, total=False):
    """How to say on a platform that the film is made with AI."""

    platform: str
    label: str
    how: str


class Ingredient(TypedDict, total=False):
    asset_id: str | None
    kind: str | None
    role: str | None
    shot_id: str | None
    provider: str
    model: str
    terms_url: str
    terms_checked_on: str
    content_digest: str | None


class Provenance(TypedDict, total=False):
    ai_generated: bool
    provider: str
    model: str
    prompt_sha256: str
    generated_at: str
    terms_url: str
    terms_checked_on: str
    manifest_sha256: str
    manifest_uri: str
    disclosure: Disclosure
    embedded_tags: dict[str, str]
    ingredients: list[Ingredient]
    c2pa_signed: bool
    c2pa: dict[str, Any]


class Measurements(TypedDict, total=False):
    duration_s: float | None
    width: int | None
    height: int | None
    fps: float | None
    has_audio: bool
    integrated_lufs: float | None
    true_peak_db: float | None
    chapters: list[Chapter]
    tags: dict[str, Any]


class MasterPart(TypedDict, total=False):
    """Which part of the film a cutdown, an act master or a trailer holds."""

    key: str
    label: str
    role: str
    title: str
    start_s: float
    timestamp: str
    duration_s: float
    shot_ids: list[str]
    acts: list[int]


class ArtReview(TypedDict, total=False):
    verdict: str
    scores: dict[str, float | None]
    issues: list[str]
    fix: str
    model: str | None
    at: str


class ActPart(MasterPart):
    number: int


class AssetMetadata(TypedDict, total=False):
    """What is known about one file: how it was made, or what a master holds."""

    platform: str
    revision: Annotated[int, Field(description="Which render of the film this cut is from.")]
    aspect_ratio: str
    bytes: int
    shots: Annotated[list[str], Field(description="The shots in this cut, in order.")]
    shot_seconds: Annotated[list[float], Field(description="How long each of `shots` runs.")]
    stills: list[str]
    chapters: list[Chapter]
    cutdown: Annotated[MasterPart, Field(description="Set on a vertical cutdown.")]
    act: Annotated[ActPart, Field(description="Set on the master of one act.")]
    trailer: Annotated[MasterPart, Field(description="Set on the trailer.")]
    technical_issues: list[str]
    captions_too_fast: list[str]
    captions_asset_id: str | None
    captions_burned: bool
    color_matched_shots: int
    render_seconds: float | None
    measurements: Measurements
    provenance: Provenance
    art_review: ArtReview
    subject: str
    superseded: bool
    prompt: str
    final_prompt: str
    rewritten: bool
    refusals: list[str]
    rights_reviews: list[RightsReview]
    provider_metadata: dict[str, Any]
    terms_url: str
    take_id: str
    cue: str
    gain_db: float
    source: str


class Asset(TypedDict):
    asset_id: str
    production_id: str
    shot_id: str | None
    kind: str
    role: str
    uri: str
    mime_type: str | None
    provider: str | None
    model: str | None
    cost_usd: float
    duration_s: float | None
    width: int | None
    height: int | None
    content_digest: str | None
    created_at: str
    metadata: AssetMetadata


class AssetPage(TypedDict):
    production_id: str
    assets: list[Asset]
    total: int
    next_cursor: str | None


class Masters(TypedDict):
    """Rendered masters, newest first, and the decisions on them."""

    production_id: str
    status: str
    masters: list[Asset]
    thumbnail: Asset | None
    render: RenderReport
    reviews: list[ReviewEntry]
    final_review: FinalReview | None


class ProvenanceManifest(TypedDict, total=False):
    spec: str
    claim_generator: str
    production_id: str
    title: str
    platform: str
    ai_generated: bool
    contains_real_footage: bool
    sample: bool
    created_at: str
    disclosure: Disclosure
    ingredients: list[Ingredient]
    ingredients_sha256: str
    embedded_tags: dict[str, str]
    master_sha256: str
    c2pa_signed: bool
    c2pa: dict[str, Any]


class MasterProvenance(TypedDict):
    manifest_sha256: str | None
    manifest: ProvenanceManifest


class PurgedFile(TypedDict):
    asset_id: str
    kind: str
    role: str
    shot_id: str | None
    uri: str
    bytes: int
    reason: str
    delete_object: bool


class CleanupError(TypedDict, total=False):
    asset_id: str
    error: str


class CleanupReport(TypedDict):
    production_id: str
    status: str
    dry_run: Annotated[bool, Field(description="A preview: nothing was deleted.")]
    policy: StoragePolicy
    purge: list[PurgedFile]
    purge_count: int
    purge_bytes: int
    kept: int
    waiting: int
    purged: NotRequired[list[str]]
    errors: NotRequired[list[CleanupError]]
    cleaned_at: NotRequired[str]


# ---------------------------------------------------------------------------
# What a production leaves behind
# ---------------------------------------------------------------------------


class BiblePlace(TypedDict):
    name: str
    subject: str
    reference_asset_ids: list[str]
    from_production: str


class BibleCharacter(BiblePlace):
    description: str
    voice: str


class StoryBible(TypedDict):
    production_id: str
    title: str
    series: str
    logline: str
    synopsis: str
    audience: str
    tone: str
    content_type: str
    visual_style: str
    look: str
    characters: list[BibleCharacter]
    locations: list[BiblePlace]
    chapters: list[str]
    content_rules: list[str]
    missing_references: list[str]


class OpenPoint(TypedDict):
    by: str
    note: str


class StatusSheet(TypedDict):
    """What the crew reads before each job."""

    production_id: str
    title: str
    stage: str
    decided: list[str]
    done: list[str]
    open: list[OpenPoint]
    next: list[str]


class CreativeEntry(TypedDict):
    at: str
    what: str
    words: str


class CreativeRecord(TypedDict):
    """What a person decided about this film."""

    production_id: str
    title: str
    text: str
    entries: list[CreativeEntry]
    left_out_shots: list[str]
