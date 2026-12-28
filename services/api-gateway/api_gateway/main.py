"""theStudio's public entry point: puts the gateway together."""

import functools
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared_runtime import config, http_pool
from shared_runtime.body_limit import BodyLimitMiddleware
from shared_runtime.cut_off import CutOffMiddleware
from shared_runtime.logging_config import configure_logging
from shared_runtime.reference import ReferenceMiddleware
from shared_runtime.version import VERSION

from . import auth, caller, health, http_middleware, openapi_schema, settings
from .routers import audit, casting, dailies, editing, maintenance, operations, productions, stream
from .routers.system import build_system_router
from .tracing import configure_tracing

try:
    import redis.asyncio as redis
    from redis.exceptions import ConnectionError as RedisConnectionError
except ModuleNotFoundError:
    # Optional imports: the gateway runs without redis in minimal setups.
    redis = None  # type: ignore[assignment]
    RedisConnectionError = type(None)  # type: ignore[assignment,misc]  # never matched

configure_logging("api-gateway")
config.check_at_start("api-gateway")
LOGGER = logging.getLogger(__name__)
LOGGER.info(
    "api-gateway auth mode active: %s (environment=%s)", settings.AUTH_MODE, settings.ENVIRONMENT
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    auth.validate_startup_auth_config()

    app.state.redis = None
    app.state.redis_ready = False

    if redis is not None:
        app.state.redis = redis.from_url(settings.REDIS_URL, decode_responses=True)
        try:
            await app.state.redis.ping()
            app.state.redis_ready = True
        except (ConnectionError, TimeoutError, OSError, RedisConnectionError) as exc:
            LOGGER.warning("redis startup ping failed, marking not ready: %s", exc)
            app.state.redis_ready = False

    yield

    await http_pool.close()
    if app.state.redis is not None:
        aclose = getattr(app.state.redis, "aclose", None)
        if callable(aclose):
            await aclose()
        else:
            await app.state.redis.close()


app = FastAPI(
    title="theStudio API Gateway",
    version=VERSION,
    lifespan=lifespan,
    description=(
        "Public ingress for theStudio. Production, operations and maintenance routes require "
        "an `X-API-Key` header; system health/metrics routes are public."
    ),
    openapi_tags=openapi_schema.TAGS,
)
configure_tracing(app, service_name="api-gateway")
# First, so it runs last: a refusal is counted, logged and gets the headers like any answer.
app.add_middleware(
    BodyLimitMiddleware,
    # One picture of 4 MB in base64, and the fields around it.
    larger=((r"/v1/productions/[^/]+/own-picture", 6_000_000),),
)
app.add_middleware(CutOffMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.configured_cors_origins(),
    allow_credentials=False,
    allow_methods=settings.CORS_ALLOW_METHODS,
    allow_headers=settings.CORS_ALLOW_HEADERS,
    expose_headers=settings.CORS_EXPOSE_HEADERS,
)
app.openapi = functools.partial(  # type: ignore[method-assign]  # FastAPI's documented override
    openapi_schema.build_schema, app
)
http_middleware.install(app)
app.add_middleware(CutOffMiddleware)  # and once more around the others
app.add_middleware(ReferenceMiddleware)  # around everything: every line has the number
app.include_router(
    build_system_router(
        dependency_status_fn=lambda: health.dependency_status(app),
        health_payload_fn=health.health_payload,
    )
)
app.include_router(stream.router)
for router in (
    operations.router,
    productions.router,
    editing.router,
    casting.router,
    dailies.router,
    maintenance.router,
    audit.router,
):
    app.include_router(router, dependencies=[Depends(caller.answer_like)])
