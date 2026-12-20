"""theStudio domain layer: the AI movie studio built on theFactory's platform.

This package holds the film-production vocabulary that replaces theFactory's
software vocabulary, one module per concern:

- ``roster``          — the studio agent roster (Producer, Director, departments).
- ``personas``        — film-production personas for the roster.
- ``production_tiers`` — Short / Episode / Feature tiers (replaces build tiers).
- ``brief``           — the Producer's production brief (replaces the SOW).
- ``platform_specs``  — delivery specs for TikTok, Shorts, Reels, YouTube, Facebook.
- ``shots``           — scenes and shots planned as dependency-ordered slices.
- ``script``          — the Story department's script, review rules and storyboard.
- ``cost``            — per-production cost estimate and approval gate.
- ``media_providers`` — swappable image / video / voice / music provider adapters.

The modules are pure and side-effect free so the mission pipeline can adopt
them phase by phase. See ``docs/STUDIO_FOUNDATION.md``.
"""

from __future__ import annotations
