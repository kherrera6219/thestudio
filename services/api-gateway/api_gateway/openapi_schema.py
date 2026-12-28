"""The published API description: groups, the key that is needed, and its errors."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from shared_runtime import api_answers
from shared_runtime.api_models import STARTED

TAGS = [
    {
        "name": "system",
        "description": "Liveness, readiness, and Prometheus metrics. Public, unauthenticated.",
    },
    {
        "name": "productions",
        "description": "Productions from brief to master: script, shots, takes, review and spend.",
    },
    {
        "name": "operations",
        "description": "Operator/console aggregate views across all agents, and the live stream.",
    },
    {
        "name": "audit",
        "description": "The activity log: decisions by key, verification and a signed export.",
    },
    {"name": "maintenance", "description": "Operator maintenance actions (diagnostics, backups)."},
]

# Paths that are intentionally public (no X-API-Key required). Everything else
# is gated by an api_key dependency in the route body and is documented as such.
_PUBLIC_PATHS = {"/", "/health", "/readyz", "/metrics"}


IDEMPOTENCY_KEY = {
    "name": "Idempotency-Key",
    "in": "header",
    "required": False,
    "schema": {"type": "string", "maxLength": 200},
    "description": (
        "One value per action. Sent again within 24 hours with the same body, it gives the "
        "first answer (`Idempotency-Replayed: true`) and does nothing twice."
    ),
}
# Steps that can take minutes, because a model does them.
SLOW_STEPS = {operation.partition(" ")[2] for operation in STARTED}
PREFER = {
    "name": "Prefer",
    "in": "header",
    "required": False,
    "schema": {"type": "string"},
    "description": (
        "`respond-async`: do not wait. The step runs on in the studio, and the production "
        "(`running_job`, then `step_problem` or the result) says how it goes."
    ),
}


def _openapi_tag_for_path(path: str) -> str:
    if path in _PUBLIC_PATHS:
        return "system"
    if path.startswith(("/v1/operations", "/v1/stream")):
        return "operations"
    if path.startswith("/v1/audit"):
        return "audit"
    if path.startswith("/v1/maintenance"):
        return "maintenance"
    return "productions"


def build_schema(app: FastAPI) -> dict[str, Any]:
    """Enrich the generated schema with security, tags, and auth error responses.

    Authentication is enforced inside route bodies via the ``X-API-Key`` header
    dependency rather than FastAPI ``Security`` objects, so the generated schema
    would otherwise show no security requirement and omit 401/403. This hook
    declares the ``api_key`` scheme, applies it to every non-public operation,
    groups operations by tag, and documents the auth failure responses.
    """
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        tags=TAGS,
    )
    schema.setdefault("components", {}).setdefault("securitySchemes", {})["api_key"] = {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": "Gateway API key. Role (read/mutate/admin) is derived from the key.",
    }
    auth_responses = {
        "401": {"description": "Missing or invalid X-API-Key header."},
        "403": {"description": "API key lacks the required role for this operation."},
    }
    for path, operations in schema.get("paths", {}).items():
        tag = _openapi_tag_for_path(path)
        is_public = path in _PUBLIC_PATHS
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "delete", "patch"}:
                continue
            operation["tags"] = [tag]
            if method != "get":
                operation.setdefault("parameters", []).append(IDEMPOTENCY_KEY)
            if method == "post" and path in SLOW_STEPS:
                operation["parameters"].append(PREFER)
            if not is_public:
                operation["security"] = [{"api_key": []}]
                operation.setdefault("responses", {})
                for code, body in auth_responses.items():
                    operation["responses"].setdefault(code, body)
    api_answers.describe(schema)
    app.openapi_schema = schema
    return schema
