"""The support report behind Settings, Maintenance: what is running and how, without secrets."""

from __future__ import annotations

import os
import platform
import re
from datetime import UTC, datetime
from typing import Any

from . import storage
from .llm_delegation import get_provider_health_summary

# Name-based denylist substrings for env vars excluded outright from the
# report. This used to only check _KEY/_SECRET/_PASSWORD, which
# missed real vars like VAULT_TOKEN/VAULT_ROLE_ID (no matching substring) --
# every credential-shaped suffix actually used in this repo's .env.example
# is covered here.
_SENSITIVE_ENV_NAME_MARKERS = (
    "_KEY",
    "_SECRET",
    "_PASSWORD",
    "_TOKEN",
    "_CREDENTIAL",
    "_ROLE_ID",
)
# Connection strings (POSTGRES_URL, REDIS_URL, etc.) embed a plaintext
# password in the URL's userinfo segment even though the var name itself
# carries no _KEY/_SECRET/_PASSWORD/_TOKEN marker. Redact that segment
# regardless of which env var it came from.
_URL_USERINFO_PATTERN = re.compile(r"(://[^:/@\s]*:)[^@/\s]+(@)")


def _sanitize_env_value(value: str) -> str:
    return _URL_USERINFO_PATTERN.sub(r"\1***\2", value)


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
        "settings": {
            name: _sanitize_env_value(value)
            for name, value in sorted(os.environ.items())
            if not any(marker in name.upper() for marker in _SENSITIVE_ENV_NAME_MARKERS)
        },
    }
