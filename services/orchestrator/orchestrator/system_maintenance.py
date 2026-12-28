"""The support report behind Settings, Maintenance: what is running and how, without secrets."""

from __future__ import annotations

import platform
from datetime import UTC, datetime
from typing import Any

from shared_runtime import config, environments

from . import storage
from .llm_delegation import get_provider_health_summary


def diagnostic_report(settings: Any) -> dict[str, Any]:
    """Settings without secrets, the state of the database and of the model providers."""
    now = datetime.now(UTC)
    return {
        "name": f"studio-diagnostics-{now:%Y%m%d-%H%M%S}",
        "created_at": now.isoformat(),
        "python": platform.python_version(),
        "system": platform.platform(),
        "database": storage.get_database_diagnostics(settings),
        "providers": get_provider_health_summary(),
        "environment": environments.current(),
        "settings": config.without_secrets(),
        "settings_problems": [str(problem) for problem in config.problems("orchestrator")],
    }
