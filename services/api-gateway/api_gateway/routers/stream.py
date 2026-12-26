"""The live state stream the console listens to (server-sent events)."""

from __future__ import annotations

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from shared_runtime import api_errors
from shared_runtime.api_error_answers import ApiProblem

from .. import auth, gateway_metrics, settings
from ..stream_helpers import state_stream_sse_generator

try:
    from redis.exceptions import ConnectionError as RedisConnectionError
except ModuleNotFoundError:
    # Optional: the gateway runs without redis in minimal setups.
    RedisConnectionError = type(None)  # type: ignore[assignment,misc]  # never matched

router = APIRouter(tags=["operations"])


@router.get("/v1/stream/state")
async def stream_state_events(
    request: Request,
    mission_id: str | None = Query(default=None, min_length=1),
    include_agent_events: bool = Query(default=True),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> StreamingResponse:
    auth.require_operator_access(
        x_api_key=x_api_key,
        authorization=authorization,
        enforce_oidc_regardless_of_operator_flag=True,
    )

    redis_client = getattr(request.app.state, "redis", None)
    if redis_client is None:
        raise ApiProblem(503, "redis dependency is not installed", code="live_updates_unavailable")
    try:
        request.app.state.redis_ready = bool(await redis_client.ping())
    except (ConnectionError, TimeoutError, OSError, RedisConnectionError) as exc:
        request.app.state.redis_ready = False
        raise ApiProblem(503, f"redis unavailable: {exc}", code="live_updates_unavailable") from exc

    gateway_metrics.LIVE_STREAM_CONNECTIONS.inc()
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    generator = state_stream_sse_generator(
        redis_client,
        mission_id=mission_id,
        include_agent_events=include_agent_events,
        last_event_id=last_event_id,
        request_id=api_errors.request_id_of(request.scope),
        intake_stream=settings.INTAKE_STREAM,
        state_stream=settings.STATE_STREAM,
        live_stream_count=settings.LIVE_STREAM_COUNT,
        live_stream_block_ms=settings.LIVE_STREAM_BLOCK_MS,
        live_stream_keepalive_seconds=settings.LIVE_STREAM_KEEPALIVE_SECONDS,
        live_stream_events=gateway_metrics.LIVE_STREAM_EVENTS,
        live_stream_errors=gateway_metrics.LIVE_STREAM_ERRORS,
    )
    return StreamingResponse(generator, media_type="text/event-stream", headers=headers)
