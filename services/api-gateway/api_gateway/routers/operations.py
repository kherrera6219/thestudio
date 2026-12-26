"""Operations router: alerts, agents, metrics summary, events, logicnodes, and projects."""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel

from shared_runtime.api_answers import CheckedRoute
from shared_runtime.settings_report import SettingsReport, add_problems, report

from .. import auth, proxy, studio_health


class AlertStateUpdate(BaseModel):
    state: str


def build_operations_router() -> APIRouter:
    router = APIRouter(tags=["operations"], route_class=CheckedRoute)

    @router.get("/v1/operations/summary")
    async def get_operations_summary(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast("dict[str, Any]", await proxy.get_internal("/internal/operations/summary"))

    @router.get("/v1/operations/agents")
    async def get_operations_agents(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast("dict[str, Any]", await proxy.get_internal("/internal/operations/agents"))

    @router.get("/v1/operations/events")
    async def get_operations_events(
        limit: int = Query(default=200, ge=1, le=1000),
        cursor: str | None = Query(default=None, max_length=400),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> list[dict[str, Any]]:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "list[dict[str, Any]]",
            await proxy.get_internal(
                "/internal/operations/events",
                params={"limit": limit, **({"cursor": cursor} if cursor else {})},
            ),
        )

    @router.get("/v1/operations/agent-events")
    async def get_operations_agent_events(
        limit: int = Query(default=200, ge=1, le=1000),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> list[dict[str, Any]]:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "list[dict[str, Any]]",
            await proxy.get_internal("/internal/operations/agent-events", params={"limit": limit}),
        )

    @router.get("/v1/operations/agent-integrations")
    async def get_operations_agent_integrations(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "dict[str, Any]",
            await proxy.get_internal("/internal/operations/agent-integrations"),
        )

    @router.get("/v1/operations/settings")
    async def get_operations_settings(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> SettingsReport:
        """The environment, settings that can't be used, and the temporary switches."""
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        studio = SettingsReport.model_validate(
            await proxy.get_internal("/internal/operations/settings")
        )
        return add_problems(studio, report("api-gateway"))

    @router.get("/v1/operations/health")
    async def get_operations_health(
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        """Services, disk, backups, work, spending and errors, each with what to do about it.

        Answers while the studio service is away too: then it says so.
        """
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return await studio_health.snapshot()

    @router.get("/v1/operations/alerts")
    async def get_operations_alerts(
        limit: int = Query(default=50, ge=1, le=200),
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> list[dict[str, Any]]:
        auth.require_operator_access(x_api_key=x_api_key, authorization=authorization)
        return cast(
            "list[dict[str, Any]]",
            await proxy.get_internal("/internal/operations/alerts", params={"limit": limit}),
        )

    @router.post("/v1/operations/alerts/{alert_id}/state")
    async def update_operations_alert_state(
        alert_id: str,
        payload: AlertStateUpdate,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth.require_mutation_access(x_api_key=x_api_key, authorization=authorization)
        safe_alert_id = proxy.validate_path_identifier(alert_id, "alert_id")
        return cast(
            "dict[str, Any]",
            await proxy.post_internal(
                f"/internal/operations/alerts/{safe_alert_id}/state",
                json_body=payload.model_dump(),
            ),
        )

    return router
