"""Who may call a route."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Depends

from ..auth import AuthContext, require_roles
from ..boot import SETTINGS

# FastAPI's dependency_overrides uses the callable as the key, so tests take these very objects.
MUTATION_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(
    SETTINGS, {"mutate", "admin", "worker"}
)
INTERNAL_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(
    SETTINGS, {"internal", "admin", "worker"}
)
READ_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(
    SETTINGS, {"read", "mutate", "admin", "worker", "internal"}
)
# Backups, restores and diagnostics: the gateway, which asked for an administrator, or one.
MAINTENANCE_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(
    SETTINGS, {"maintenance", "admin"}
)
ADMIN_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(SETTINGS, {"admin"})

MUTATION_AUTH_DEP: Any = Depends(MUTATION_AUTH)
INTERNAL_AUTH_DEP: Any = Depends(INTERNAL_AUTH)
READ_AUTH_DEP: Any = Depends(READ_AUTH)
MAINTENANCE_AUTH_DEP: Any = Depends(MAINTENANCE_AUTH)
ADMIN_AUTH_DEP: Any = Depends(ADMIN_AUTH)
