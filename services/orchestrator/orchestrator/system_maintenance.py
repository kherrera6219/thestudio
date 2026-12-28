"""The report behind Settings, Support file: what is running and how, without private data.

It is for someone else's eyes. So it is built from what is known to be harmless: a setting's
value only when the studio itself defines the possible values, and of a problem never the
text that a person typed.
"""

from __future__ import annotations

import platform
from datetime import UTC, datetime
from typing import Any

from shared_runtime import config, environments

from . import storage
from .llm_delegation import get_provider_health_summary


def _providers() -> dict[str, Any]:
    """Without the names of the models: a person can type any name in the settings."""
    summary = get_provider_health_summary()
    providers = {
        name: {key: value for key, value in state.items() if key != "models"}
        for name, state in summary["providers"].items()
    }
    return summary | {"providers": providers}


def diagnostic_report(settings: Any) -> dict[str, Any]:
    """The settings in use, the state of the database and of the model providers."""
    now = datetime.now(UTC)
    return {
        "name": f"studio-diagnostics-{now:%Y%m%d-%H%M%S}",
        "created_at": now.isoformat(),
        "python": platform.python_version(),
        "system": platform.platform(),
        "database": storage.get_database_diagnostics(settings),
        "providers": _providers(),
        "environment": environments.current(),
        "settings": config.for_support(),
        "settings_problems": config.problems_for_support("orchestrator"),
    }
