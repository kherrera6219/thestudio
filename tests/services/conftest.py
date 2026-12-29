"""What every service test starts from."""

from __future__ import annotations

import sys

import pytest


@pytest.fixture(autouse=True)
def _legal_remembers_nothing():
    """What Legal cleared in one test is new again in the next."""
    memory = sys.modules.get("orchestrator.studio.rights_memory")
    if memory is not None:
        memory.forget()
    yield
