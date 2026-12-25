"""Production API: theStudio productions, one module for each stage of the work.

Internal routes (orchestrator-to-console, like the project decision routes).
Reads need ``INTERNAL_AUTH``; writes need ``MUTATION_AUTH``. Rule violations
answer 400 or 409, missing records 404.
"""

from __future__ import annotations

from fastapi import APIRouter

from . import briefing, filming, generation, library, records, screening, writing

router = APIRouter()
for stage in (records, briefing, writing, generation, filming, screening, library):
    router.include_router(stage.router)
