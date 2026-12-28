"""theStudio's own words and rules, one module per concern.

- ``roster``          — the studio agent roster (Producer, Director, departments).
- ``personas``        — film-production personas for the roster.
- ``production_tiers`` — Short / Episode / Feature tiers.
- ``brief``           — the Producer's production brief.
- ``platform_specs``  — delivery specs for TikTok, Shorts, Reels, YouTube, Facebook.
- ``shots``           — scenes and shots.
- ``script``          — the Story department's script, review rules and storyboard.
- ``cost``            — per-production cost estimate and approval gate.
- ``media_providers`` — swappable image / video / voice / music provider adapters.

The modules are pure: no database, no network of their own. See ``docs/STUDIO_FOUNDATION.md``.
"""

from __future__ import annotations
