"""Productions: the lists, one film from its brief to its masters."""

from __future__ import annotations

from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import Field

from .common import RightsFlag, RightsReview, RunStarted
from .reports import (
    ChangePlan,
    CostHold,
    Draft,
    EstimateReport,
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
from .sound import SoundSpotting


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


class JobProgress(TypedDict):
    """How far a script is. An estimate from the usual length of each AI call."""

    percent: Annotated[int, Field(description="0 to 99, and never less than before.")]
    since: Annotated[str | None, Field(description="When the AI call that runs now began.")]


class CrewWork(TypedDict):
    """One piece of work, by one or more of the AI agents."""

    agents: Annotated[list[str], Field(description="The names on the Crew page.")]
    doing: Annotated[str, Field(description="In words that fit after `while`; can be empty.")]
    started_at: str
    finished_at: Annotated[str | None, Field(description="Null while it is being done.")]
    usual_s: Annotated[
        float | None, Field(description="How long it usually takes, when that is known.")
    ]


class RunningJob(TypedDict):
    kind: str
    step: Annotated[str | None, Field(description="In words that fit after `while`.")]
    started_at: str
    stop_requested_at: str | None
    stop_now: bool
    waiting_for: Annotated[int, Field(description="While stopping: jobs still at a provider.")]
    asked: Asked
    progress: Annotated[
        JobProgress | None, Field(description="While a script is written; else null.")
    ]
    crew: Annotated[
        list[CrewWork], Field(description="Who works on it and what was done, oldest first.")
    ]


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


class RetakeOrder(TypedDict, total=False):
    """Why a shot gets a new take, and what that take has to do."""

    asset_id: Annotated[str, Field(description="The clip it is about.")]
    method: Annotated[str, Field(description="`change` the clip there is, or `refilm` the shot.")]
    why: str
    wrong: list[str]
    keep: str
    fix: str
    leave_out: list[str]
    by: Annotated[str, Field(description="`review` or `client`.")]
    at: str


class ShotFlow(TypedDict, total=False):
    """How a shot joins its neighbors, as the Flow Master planned it."""

    opens: str
    ends: str
    join: Annotated[str, Field(description="`cut`, `fade` or `black`: how the shot comes in.")]


class ShotMetadata(TypedDict, total=False):
    narration: str
    flow: ShotFlow
    qc: QcReview
    qc_redos: int
    qc_feedback: str
    retake: RetakeOrder | None
    client_note: str
    left_out: bool
    route: ShotRoute
    revisions: list[Any]
    sound_spotting: SoundSpotting
    panels: Annotated[list[str], Field(description="The shot as a comic strip, panel by panel.")]
    voice_notes: Annotated[str, Field(description="How those who speak sound in this shot.")]
    clip_notes: Annotated[str, Field(description="What else the clip has to get right.")]
    sound_notes: Annotated[str, Field(description="What is heard in the shot.")]
    music_notes: Annotated[str, Field(description="What the score does there.")]
    setting_notes: Annotated[str, Field(description="What the background and ground show.")]
    setting_matters: Annotated[
        bool, Field(description="Whether the background and ground must be right in this shot.")
    ]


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


class PlannedShot(TypedDict):
    """A shot that carrying on films."""

    shot_id: str
    description: str
    reason: Annotated[
        str,
        Field(description="`review`, `client`, `shape`, `refused`, or `new` for one never filmed."),
    ]
    issues: Annotated[list[str], Field(description="What did not work in the last take.")]
    why: Annotated[str, Field(description="One sentence from the reviewers.")]
    fix: Annotated[str, Field(description="What the new take is told.")]
    keep: Annotated[str, Field(description="What works and stays.")]
    method: Annotated[str, Field(description="`change` the clip there is, or `refilm` the shot.")]
    note: Annotated[str, Field(description="What the client asked for in this shot.")]
    has_clip: bool
    usd: Annotated[float, Field(description="With its sound, rights check and review.")]


class LeftOutShot(TypedDict):
    shot_id: str
    description: str


class FilmNote(TypedDict):
    production_id: str
    text: str
    at: str


class ClipChoice(TypedDict):
    production_id: str
    shot_id: str
    choice: str


class FixPlan(TypedDict):
    production_id: str
    shots: list[PlannedShot]
    reviews_usd: Annotated[float, Field(description="Watching the draft together.")]
    finishing_usd: Annotated[
        float, Field(description="Narration, music and the last reviews, once every clip is good.")
    ]
    total_usd: float
    left_usd: float | None
    monthly_left_usd: float | None
    suggested_cap_usd: Annotated[
        float | None, Field(description="Null when the plan fits under the cap there is.")
    ]
    summary: str
    between_shots: list[str]
    film_notes: list[str]
    compare_problem: Annotated[
        str, Field(description="Why the reviewers could not compare notes; empty when they did.")
    ]
    draft: Draft | None
    client_note: Annotated[str, Field(description="The client's note for every clip.")]
    left_out: list[LeftOutShot]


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
    client_notes: NotRequired[str]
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
