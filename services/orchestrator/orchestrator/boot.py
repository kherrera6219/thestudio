"""What comes before everything else in the orchestrator: its log, then its settings, checked."""

from __future__ import annotations

from shared_runtime import config
from shared_runtime.logging_config import configure_logging

from .settings import load_settings

configure_logging("orchestrator")
config.check_at_start("orchestrator")

SETTINGS = load_settings()
