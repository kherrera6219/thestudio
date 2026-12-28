"""sample_mode.py: the free sample mode, and the rules that keep its films apart.

``STUDIO_MEDIA_PROVIDER=sample`` runs the whole studio without a key and without spending:
scripted answers stand in for every text model (``studio/sample_script.py``), test-pattern
clips and tones for every media model (``media_providers.SampleProvider``). The result is a
real, finished file, so nothing may let it pass for a real film: the production is marked
(``metadata.sample``), a marked one never touches a real provider and an unmarked one never
gets sample work, and a sample film is not delivered.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from shared_runtime import config

from .studio import production_records as pr

PROVIDER_ENV: Final[str] = "STUDIO_MEDIA_PROVIDER"
SAMPLE: Final[str] = "sample"
# Lets a sample film be approved. For tests and CI only.
APPROVAL_ENV: Final[str] = "STUDIO_ALLOW_SAMPLE_APPROVAL"


class MixedModes(pr.ProductionError):
    """Sample work was asked for on a real production, or real work on a sample one."""


class SampleScriptMissing(RuntimeError):
    """Sample mode has no scripted answer for this role and job, so the run must stop."""


def active() -> bool:
    """Whether the studio runs in sample mode."""
    return config.choice(PROVIDER_ENV) == SAMPLE


def is_sample(metadata: Mapping[str, Any] | None) -> bool:
    """Whether a production is marked as a sample film."""
    return (metadata or {}).get(SAMPLE) is True


def check_same_mode(sample_production: bool) -> None:
    """Refuse to work on a production with the other kind of provider."""
    if sample_production == active():
        return
    if sample_production:
        raise MixedModes(
            "this is a sample film, and the studio now uses real providers; start a new "
            f"production, or set {PROVIDER_ENV}=sample to go on with this one"
        )
    raise MixedModes(
        "the studio is in sample mode, and this production was not started as a sample film; "
        f"start a new one, or set {PROVIDER_ENV} back to go on with this one"
    )


def check_asset(sample_production: bool, provider: str | None) -> None:
    """Refuse a file made by the other kind of provider.

    The studio's own renders and a person's own pictures fit both.
    """
    if (
        provider in {None, "", "render-worker", "own-picture"}
        or (provider == SAMPLE) == sample_production
    ):
        return
    raise MixedModes(
        f"a sample film cannot use a file made by {provider}"
        if sample_production
        else "a sample file cannot be used in a real production"
    )


def check_delivery(metadata: Mapping[str, Any] | None) -> None:
    """Refuse to deliver a sample film, outside tests."""
    if not is_sample(metadata):
        return
    if config.flag(APPROVAL_ENV):
        return
    raise pr.ProductionError(
        "this is a sample film made of test patterns, so it cannot be approved or delivered; "
        "start a new production with a real provider to make the film"
    )
