"""Production API: theStudio productions, one module for each stage of the work.

Internal routes (orchestrator-to-console, like the project decision routes).
Reads need ``INTERNAL_AUTH``; writes need ``MUTATION_AUTH``. Rule violations
answer 400 or 409, missing records 404.
"""

from __future__ import annotations

from fastapi import APIRouter

from . import (
    boards,
    briefing,
    casting,
    cutting,
    dailies,
    filming,
    generation,
    languages,
    library,
    publishing,
    records,
    screening,
    writing,
)
from .trash import DELETED_DEP, export
from .trash import router as trash_router

router = APIRouter()
router.include_router(trash_router)
for stage in (
    records,
    briefing,
    writing,
    boards,
    casting,
    generation,
    filming,
    dailies,
    screening,
    cutting,
    languages,
    library,
    publishing,
):
    router.include_router(stage.router, dependencies=[DELETED_DEP])
router.include_router(export, dependencies=[DELETED_DEP])
