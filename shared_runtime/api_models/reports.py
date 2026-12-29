"""The reports a production keeps in its ``metadata``.

An older version of the studio wrote some of them, so every field may be missing.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import Field

from .common import RightsFlag, RightsReview


class EstimateReport(TypedDict, total=False):
    """What a film is expected to cost, from its length or from its shot list."""

    basis: str
    total_usd: float
    lines: dict[str, float]
    planned_shots: int
    shots: int
    runtime_s: float


class ProducerQuestion(TypedDict):
    """A decision the Producer asks for."""

    id: str
    question: str
    options: NotRequired[list[str]]
    recommended_default: NotRequired[str | None]
    impact: NotRequired[str]


class ChatLine(TypedDict):
    role: Literal["user", "producer"]
    content: str
    at: NotRequired[str]


class ProducerConversation(TypedDict, total=False):
    chat: list[ChatLine]
    questions: list[ProducerQuestion]
    issues: list[str]
    reply: str
    source: Annotated[str, Field(description="`fallback` when no language model answered.")]
    estimate: EstimateReport | None


class PlanBeat(TypedDict):
    title: str
    purpose: str
    share: NotRequired[float]


class CreativePlan(TypedDict):
    vision: NotRequired[str]
    beats: list[PlanBeat]
    pacing: NotRequired[str]


class StyleGuide(TypedDict, total=False):
    palette: str
    lighting: str
    camera: str
    texture: str
    characters: dict[str, str]
    locations: dict[str, str]
    avoid: list[str]


class AudienceAdvice(TypedDict, total=False):
    hook: str
    pacing: str
    notes: list[str]


class ResearchFact(TypedDict):
    fact: str
    source: NotRequired[str]


class Research(TypedDict):
    facts: list[ResearchFact]
    cautions: NotRequired[list[str]]
    sources: NotRequired[list[Any]]
    searched: NotRequired[bool]


class Direction(TypedDict, total=False):
    """The plan made before the script."""

    plan: CreativePlan | None
    style_guide: StyleGuide | None
    audience: AudienceAdvice | None
    research: Research | None
    rights_review: RightsReview | None
    models: dict[str, str | None]
    brief_digest: str
    set_aside: Annotated[str, Field(description="Why the script follows the brief alone.")]


class ScriptReview(TypedDict, total=False):
    approved: bool
    notes: list[str]
    checked_by: str
    model: str | None
    draft: int
    source: str


class OutlinePart(TypedDict, total=False):
    title: str
    summary: str
    runtime_s: float
    act: str
    act_number: int


class ScriptAct(TypedDict, total=False):
    title: str
    summary: str
    runtime_s: float
    sequences: list[OutlinePart]


class ComicPage(TypedDict, total=False):
    asset_id: Annotated[str, Field(description="Its picture; missing until it is drawn.")]
    panels: list[str]


class ComicStrip(TypedDict, total=False):
    """One shot as comic panels, a few on each page, as they read when they were drawn."""

    status: str
    pages: list[ComicPage]
    error: Any


class StoryboardFrame(TypedDict, total=False):
    scene_id: str
    shot_id: str
    prompt: str
    status: str
    asset_id: str
    error: Any
    comic: ComicStrip


class CostHold(TypedDict, total=False):
    """The shot list costs more than the cap: a person has to agree first."""

    estimate_usd: float
    cost_cap_usd: float | None


class ScriptReport(TypedDict, total=False):
    status: Annotated[
        str, Field(description="`ready`, `needs_approval`, `needs_revision` or `rights_blocked`.")
    ]
    brief_digest: str
    drafts: int
    client_notes: Annotated[str, Field(description="What the last rewrite was asked to change.")]
    source: str
    writer_model: str | None
    review: ScriptReview
    history: list[ScriptReview]
    rights_review: RightsReview
    fact_check: Any
    outline: list[OutlinePart]
    outline_source: str
    acts: list[ScriptAct]
    draft: Annotated[
        list[Any], Field(description="The scenes that were not taken over, when it is not ready.")
    ]
    storyboard: list[StoryboardFrame]
    estimate: EstimateReport


class EarlierPicture(TypedDict):
    asset_id: str
    issues: list[str]


class ShootDecision(TypedDict, total=False):
    """Something that waits for a person: a rejected or missing picture, or a refused shot."""

    reference: str
    shot_id: str
    asset_id: str | None
    art_review: bool
    missing: bool
    remake: Annotated[bool, Field(description="The stored picture is gone.")]
    reason: str
    issues: list[str]
    earlier: Annotated[
        EarlierPicture | None,
        Field(description="The first version, which `use_pictures` can still pick."),
    ]


class ShootReport(TypedDict, total=False):
    status: str
    references_made: int
    references_existing: int
    references_reused: int
    references_redone: int
    shots_generated: int
    shots_skipped: int
    shots_compared: int
    takes: int
    takes_by_provider: dict[str, int]
    spent_usd: float
    failures: list[Any]
    decisions: list[ShootDecision] | None
    stop_reason: str | None
    refusal: str | None
    error: str
    request_id: str
    finished_at: str


class QcReview(TypedDict, total=False):
    shot_id: str
    verdict: str
    overall: float | None
    scores: dict[str, float | None]
    issues: list[str]
    safety_issues: list[str]
    minor: Annotated[list[str], Field(description="Small faults that need no new take.")]
    why: str
    keep: str
    fix: str
    method: str
    leave_out: list[str]
    accepted: Annotated[bool, Field(description="The client kept a clip that failed review.")]
    model: str | None
    asset_id: str | None
    has_audio: bool | None
    at: str


class QcReport(TypedDict, total=False):
    status: str
    reviewed_at: str
    shots: int
    counts: dict[str, int] | None
    averages: dict[str, float | None] | None
    redos: dict[str, int] | None
    redo_shoots: list[Any]
    decisions: list[ShootDecision] | None
    reviews: list[QcReview]
    model_comparisons: list[Any]
    model_wins: dict[str, Any]
    error: str
    request_id: str


class Draft(TypedDict, total=False):
    """The clips there are, joined into one video to watch. Not a finished cut."""

    asset_id: str
    at: str
    duration_s: float
    parts: list[str]
    joins: Annotated[list[Any], Field(description="Start, length and join of each part.")]
    rejected: Annotated[list[str], Field(description="Shots in it whose clip failed review.")]
    stills: Annotated[list[str], Field(description="Shots shown as their storyboard picture.")]
    missing: Annotated[list[str], Field(description="Shots with nothing to show yet.")]


class ClientNote(TypedDict):
    """What the client asked for in every clip."""

    text: str
    at: str


class DailiesReport(TypedDict, total=False):
    """What the reviewers agreed on when they watched the draft together."""

    draft_asset_id: str
    at: str
    status: Annotated[str, Field(description="`compared` or `not_compared`.")]
    reason: str
    model: str
    summary: str
    between_shots: list[str]
    film_notes: list[str]


class CutCheck(TypedDict):
    """What the Flow Master saw where two clips meet."""

    before: Annotated[str, Field(description="The shot that ends at the cut.")]
    after: Annotated[str, Field(description="The shot that starts there.")]
    before_asset: str
    after_asset: str
    verdict: Annotated[
        str, Field(description="`flows`, `trim`, `soften` or `retake`. Only a retake costs money.")
    ]
    why: Annotated[str, Field(description="One sentence for the client.")]
    end_earlier_s: Annotated[float, Field(description="Taken off the end of the first clip.")]
    start_later_s: Annotated[float, Field(description="Taken off the start of the second.")]
    join: Annotated[str, Field(description="`fade` or `black` when the change is softened.")]
    shot: Annotated[str, Field(description="The shot to make again; empty when none is.")]
    fix: str


class FlowReport(TypedDict, total=False):
    """How the clips run together. It holds only for the clips it names."""

    at: str
    status: Annotated[str, Field(description="`checked` or `not_checked`.")]
    reason: str
    model: str
    cuts: list[CutCheck]


class NarrationReport(TypedDict, total=False):
    status: str
    lines_planned: int
    lines_made: int | None
    lines_existing: int | None
    voice: str | None
    problems: list[Any] | None
    long_lines: list[Any] | None
    spent_usd: float


class SoundReport(TypedDict, total=False):
    effects_made: int | None
    effects_existing: int | None
    score: str | None
    skipped: list[str] | None
    problems: list[Any] | None
    spent_usd: float


class RenderedMaster(TypedDict, total=False):
    """A finished cut as the render reports it."""

    asset_id: str
    role: str
    platform: str
    aspect_ratio: str
    duration_s: float
    integrated_lufs: float | None
    issues: list[str]
    passed: bool
    label: str
    title: str
    act: int


class Chapter(TypedDict):
    title: str
    start_s: float
    duration_s: NotRequired[float]
    timestamp: NotRequired[str]
    shot_ids: NotRequired[list[str]]


class RenderedAct(Chapter, total=False):
    number: int
    role: str
    master: RenderedMaster | None


class RenderedTrailer(RenderedMaster, total=False):
    key: str
    shot_ids: list[str]
    acts: list[int]


class RenderReport(TypedDict, total=False):
    status: str
    rendered_at: str
    duration_s: float
    masters: list[RenderedMaster]
    gaps: list[str]
    stills: list[str]
    chapters: list[Chapter]
    chapter_lines: str
    chapter_issues: list[str]
    cutdowns: list[RenderedMaster]
    acts: list[RenderedAct]
    trailer: RenderedTrailer | None
    error: str
    request_id: str


class MixReview(TypedDict):
    scores: dict[str, float | None]
    notes: list[str]
    heard: NotRequired[bool]
    model: NotRequired[str | None]


class DirectorVerdict(TypedDict):
    verdict: str
    summary: str
    notes: list[str]
    model: NotRequired[str | None]


class LegalLook(TypedDict):
    clear: bool
    flags: list[RightsFlag]
    model: NotRequired[str | None]


class FinalReview(TypedDict, total=False):
    """What the Mix Reviewer, the Director and Legal made of the newest cut. Advice only."""

    master_asset_id: str
    status: Literal["reviewed", "not_reviewed"] | None
    at: str
    reason: str | None
    mix: MixReview | None
    director: DirectorVerdict | None
    legal: Annotated[
        LegalLook | None,
        Field(description="Logos, real people and known characters seen in the cut."),
    ]


class PipelineReport(TypedDict, total=False):
    """Where the last production run ended, with the outcome of each step."""

    status: str
    finished_at: str
    error: str
    request_id: str
    shoot: ShootReport
    qc: QcReport
    narration: NarrationReport
    sound: SoundReport
    thumbnail: Any
    render: RenderReport
    final_review: FinalReview


class ReviewEntry(TypedDict):
    """One decision at a screening."""

    decision: Literal["approve", "changes"]
    notes: str
    reviewer: NotRequired[str]
    at: Annotated[NotRequired[str], Field(description="Early versions did not note it.")]
    master_asset_id: NotRequired[str | None]
    act: NotRequired[int]


class ChangeItem(TypedDict):
    id: str
    kind: Literal["film", "retime", "narration", "leave_out", "bring_back", "look", "music"]
    shot_id: str | None
    shots: Annotated[list[str], Field(description="The shots this change films or touches.")]
    change: str
    fields: dict[str, str | float]
    name: NotRequired[str]
    subject: NotRequired[str]
    other_usd: Annotated[float, Field(description="What it costs besides filming shots.")]
    never_filmed: NotRequired[
        Annotated[bool, Field(description="It comes back to the cut without a clip.")]
    ]


class NotPossible(TypedDict):
    note: str
    reason: str


class ChangePlan(TypedDict):
    """Screening notes as priced changes."""

    id: str
    status: NotRequired[str]
    at: NotRequired[str]
    read_by: NotRequired[str]
    notes_through: NotRequired[str]
    items: list[ChangeItem]
    not_done: list[NotPossible]
    waiting: Annotated[list[str], Field(description="Shots that need a clip whatever is chosen.")]
    shot_costs: dict[str, float]
    total_usd: float
    agreed_usd: NotRequired[float]
    applied_at: NotRequired[str]
    skipped: NotRequired[list[str]]


class OwnLook(TypedDict, total=False):
    """The look a person picked, or the sample of it they brought."""

    look: Annotated[str, Field(description="The look in words.")]
    preset: Annotated[str, Field(description="The ready-made look it is, if it is one.")]
    label: str
    asset_id: Annotated[str, Field(description="The person's own sample, if it is one.")]


class TranslatedLine(TypedDict):
    source: str
    text: str


class LanguageReport(TypedDict):
    """The film in one more language."""

    language: str
    name: str
    at: str
    lines: Annotated[dict[str, TranslatedLine], Field(description="By shot.")]
    subtitles_asset_id: str
    masters: Annotated[list[RenderedMaster], Field(description="With the narrator dubbed.")]
    problems: list[Any]
    long_lines: Annotated[list[str], Field(description="Shots whose line runs into the next.")]
    in_the_clips: Annotated[int, Field(description="Lines that stay as they were filmed.")]


class TitleIdea(TypedDict):
    title: str
    why: str


class PostIdea(TypedDict):
    """What to post on one platform, within what it takes."""

    platform: str
    name: str
    description: str
    hashtags: Annotated[list[str], Field(description="Each with its `#`.")]


class WebPage(TypedDict):
    title: str
    uri: str


class LegalFinding(TypedDict):
    name: str
    reason: str


class LegalReading(TypedDict):
    read: Annotated[bool, Field(description="False: no model could look, only the word list.")]
    found: list[LegalFinding]


class PublishingReport(TypedDict):
    """Suggestions to publish the film with. Nothing is posted."""

    at: str
    model: str
    wish: Annotated[str, Field(description="What the person asked for, if anything.")]
    audience: Annotated[str, Field(description="Who would watch and follow, and why.")]
    titles: Annotated[list[TitleIdea], Field(description="The best first.")]
    posts: list[PostIdea]
    searches: Annotated[list[str], Field(description="What people type to find such a video.")]
    sources: Annotated[list[WebPage], Field(description="Pages found by the web search.")]
    legal: LegalReading


class ProductionMetadata(TypedDict, total=False):
    """What the steps of a production stored about it. More may be here than is described."""

    sample: bool
    producer: ProducerConversation
    rights_review: RightsReview
    rights_override: dict[str, Any]
    brief_locked_by: str
    estimate_at_lock: EstimateReport
    estimate_approval: dict[str, Any]
    cost_hold: CostHold | None
    direction: Direction
    script: ScriptReport
    shoot: ShootReport
    qc: QcReport
    narration: NarrationReport
    sound: SoundReport
    render: RenderReport
    final_review: FinalReview
    pipeline: PipelineReport
    draft: Draft
    own_look: OwnLook | None
    languages: Annotated[dict[str, LanguageReport], Field(description="By its code.")]
    publishing: PublishingReport
    dailies: DailiesReport
    flow: FlowReport
    client_note: ClientNote
    reviews: list[ReviewEntry]
    act_reviews: list[ReviewEntry]
    changes: ChangePlan
    agreed_changes: list[Any]
    notes_handled_through: str
    look_changes: dict[str, Any]
