"""The files of a production, and what it leaves behind: its bible, status and record."""

from __future__ import annotations

from typing import Annotated, Any, NotRequired, TypedDict

from pydantic import Field

from .common import RightsReview, StoragePolicy
from .reports import (
    Chapter,
    FinalReview,
    RenderReport,
    ReviewEntry,
)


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
    language: Annotated[str, Field(description="Set on a dubbed version.")]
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
