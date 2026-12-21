"""Operations router: alerts, agents, metrics summary, events, logicnodes, and projects."""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel


class AlertStateUpdate(BaseModel):
    state: str


def build_operations_router() -> APIRouter:
    import sys

    gateway_main = sys.modules["api_gateway.main"]

    router = APIRouter(tags=["operations"])

    @router.get("/v1/operations/summary")
    async def get_operations_summary(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "dict[str, Any]", await gateway_main._proxy_get_internal("/internal/operations/summary")
        )

    @router.get("/v1/operations/agents")
    async def get_operations_agents(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "dict[str, Any]", await gateway_main._proxy_get_internal("/internal/operations/agents")
        )

    @router.get("/v1/operations/events")
    async def get_operations_events(
        limit: int = Query(default=200, ge=1, le=1000),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> list[dict[str, Any]]:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "list[dict[str, Any]]",
            await gateway_main._proxy_get_internal(
                "/internal/operations/events", params={"limit": limit}
            ),
        )

    @router.get("/v1/operations/agent-events")
    async def get_operations_agent_events(
        limit: int = Query(default=200, ge=1, le=1000),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> list[dict[str, Any]]:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "list[dict[str, Any]]",
            await gateway_main._proxy_get_internal(
                "/internal/operations/agent-events", params={"limit": limit}
            ),
        )

    @router.get("/v1/operations/agent-integrations")
    async def get_operations_agent_integrations(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "dict[str, Any]",
            await gateway_main._proxy_get_internal("/internal/operations/agent-integrations"),
        )

    @router.get("/v1/operations/alerts")
    async def get_operations_alerts(
        limit: int = Query(default=50, ge=1, le=200),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> list[dict[str, Any]]:
        gateway_main._require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "list[dict[str, Any]]",
            await gateway_main._proxy_get_internal(
                "/internal/operations/alerts", params={"limit": limit}
            ),
        )

    @router.post("/v1/operations/alerts/{alert_id}/state")
    async def update_operations_alert_state(
        alert_id: str,
        payload: AlertStateUpdate,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        gateway_main._require_mutation_access(x_api_key=x_api_key, authorization=authorization)
        safe_alert_id = gateway_main._validate_path_identifier(alert_id, "alert_id")
        return cast(
            "dict[str, Any]",
            await gateway_main._proxy_post_internal(
                f"/internal/operations/alerts/{safe_alert_id}/state",
                json_body=payload.model_dump(),
            ),
        )

    return router
