"""delivery.py: put a message on its Redis streams once, or say why not."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException
from prometheus_client import Counter

from shared_runtime import config
from shared_runtime import protocol as protocol_guard

from . import messages

LOGGER = logging.getLogger(__name__)

MAX_STREAM_LEN = config.integer("MAX_STREAM_LEN")

DLQ_WRITES = Counter(
    "protocol_bus_mcp_dlq_writes_total",
    "Total dead-letter writes by MCP",
    ("protocol",),
)
MESSAGES_DEDUPLICATED = Counter(
    "protocol_bus_mcp_messages_deduplicated_total",
    "Total duplicate messages rejected by MCP",
    ("protocol",),
)
MESSAGES_REPLAYED = Counter(
    "protocol_bus_mcp_messages_replayed_total",
    "Total replayed messages rejected by MCP",
    ("protocol",),
)
# 2026 best practice: backpressure threshold — 503 when queue exceeds limit
BACKPRESSURE_QUEUE_LIMIT = config.integer("MCP_BACKPRESSURE_LIMIT")


def _message_dedup_ttl_seconds() -> int:
    return config.integer(
        "MCP_DEDUP_TTL_SECONDS", default=config.integer("MESSAGE_DEDUP_TTL_SECONDS")
    )


# Message deduplication TTL — correlation_id seen within this window = duplicate.
# MCP_DEDUP_TTL_SECONDS is the canonical name; MESSAGE_DEDUP_TTL_SECONDS remains
# accepted for older compose overlays.
MESSAGE_DEDUP_TTL_SECONDS = _message_dedup_ttl_seconds()
# Replay window is bounded separately (default 300s, capped at dedup TTL) so
# short-window replay rejection (409) and longer-window idempotent dedup (200)
# are both reachable when MESSAGE_DEDUP_TTL_SECONDS > MCP_REPLAY_TTL_SECONDS.
REPLAY_TTL_SECONDS = min(
    MESSAGE_DEDUP_TTL_SECONDS,
    config.integer("MCP_REPLAY_TTL_SECONDS"),
)


def resolve_channels(protocol: str, recipients: list[str]) -> list[str]:
    channels: list[str] = []
    for recipient in recipients:
        if recipient.lower() == "broadcast":
            channels.append(f"protocol:{protocol}:broadcast")
        else:
            channels.append(f"protocol:{protocol}:{recipient}")
    return sorted(set(channels))


async def waiting_messages(redis_client: Any, channel: str) -> int:
    """How many messages the slowest reader of a channel still has to handle.

    The length of the stream says something else: messages stay in it after they are read,
    until MAX_STREAM_LEN trims them.
    """
    try:
        groups = await redis_client.xinfo_groups(channel)
    except Exception as exc:
        if "no such key" in str(exc).lower():
            return 0  # nothing was ever sent to this channel
        raise
    # Redis leaves out the lag when it can't work it out, for example after a trim.
    return max(
        (int(group.get("pending") or 0) + int(group.get("lag") or 0) for group in groups),
        default=0,
    )


async def forget_message(redis_client: Any, correlation_id: str) -> None:
    """Drop the replay and dedup marks of a message that was not published, so it can be resent."""
    try:
        await redis_client.delete(
            f"{protocol_guard.REPLAY_KEY_PREFIX}{correlation_id}", f"mcp:dedup:{correlation_id}"
        )
    except Exception:
        LOGGER.warning(
            "protocol-bus-mcp could not clear the marks of %s", correlation_id, exc_info=True
        )


async def write_dlq(redis_client: Any, protocol: str, payload: dict[str, Any], error: str) -> None:
    if redis_client is None:
        return
    dlq_key = f"dlq:{protocol}"
    await redis_client.xadd(
        dlq_key,
        {
            "error": error,
            "payload": json.dumps(payload),
            "ts": datetime.now(UTC).isoformat(),
        },
        maxlen=MAX_STREAM_LEN,
        approximate=True,
    )
    DLQ_WRITES.labels(protocol=protocol).inc()


async def require_room(redis_client: Any, channels: list[str]) -> None:
    """Refuse while any channel is over its limit, and when Redis can't say (fail closed)."""
    try:
        waiting = await asyncio.gather(
            *(waiting_messages(redis_client, channel) for channel in channels)
        )
        queue_depths = dict(zip(channels, waiting, strict=True))
    except Exception as exc:
        LOGGER.error("protocol-bus-mcp: backpressure check failed: %s", exc)
        raise HTTPException(status_code=503, detail="Backpressure service unavailable") from exc
    for channel, queue_depth in queue_depths.items():
        if queue_depth > BACKPRESSURE_QUEUE_LIMIT:
            LOGGER.warning(
                "protocol-bus-mcp: backpressure triggered channel=%s queue_depth=%d limit=%d",
                channel,
                queue_depth,
                BACKPRESSURE_QUEUE_LIMIT,
            )
            raise HTTPException(
                status_code=503,
                detail="queue backpressure limit exceeded; retry later",
                headers={"Retry-After": "5"},
            )


async def require_new(redis_client: Any, envelope: messages.MessageEnvelope) -> None:
    """Refuse a message that was handled before, and when Redis can't say (fail closed)."""
    try:
        await protocol_guard.check_replay(
            envelope.correlation_id,
            redis_client,
            ttl_seconds=REPLAY_TTL_SECONDS,
        )
    except protocol_guard.ReplayDetectedError as exc:
        MESSAGES_REPLAYED.labels(protocol=envelope.protocol).inc()
        LOGGER.warning(
            "protocol-bus-mcp: replay rejected correlation_id=%s",
            envelope.correlation_id,
        )
        raise HTTPException(
            status_code=409,
            detail=f"replay detected for correlation_id: {envelope.correlation_id}",
        ) from exc
    except Exception as exc:
        # A Redis failure during replay detection must fail closed (503) —
        # silently skipping the guard would let replays through unnoticed.
        LOGGER.error("protocol-bus-mcp: replay check failed: %s", exc)
        raise HTTPException(status_code=503, detail="Replay detection service unavailable") from exc


async def already_queued(redis_client: Any, envelope: messages.MessageEnvelope) -> bool:
    """Whether the same message is already in the queue; marks it as queued if not."""
    try:
        first = await redis_client.set(
            f"mcp:dedup:{envelope.correlation_id}", "1", nx=True, ex=MESSAGE_DEDUP_TTL_SECONDS
        )
    except Exception as exc:
        LOGGER.error("protocol-bus-mcp: dedup check failed: %s", exc)
        raise HTTPException(status_code=503, detail="Dedup service unavailable") from exc
    if first:
        return False
    MESSAGES_DEDUPLICATED.labels(protocol=envelope.protocol).inc()
    LOGGER.info(
        "protocol-bus-mcp: duplicate message rejected correlation_id=%s", envelope.correlation_id
    )
    return True


async def publish(
    redis_client: Any, channels: list[str], envelope: messages.MessageEnvelope
) -> None:
    fields = {
        "envelope": json.dumps(envelope.model_dump(mode="json")),
        "payload": json.dumps(envelope.payload),
        "sender": envelope.sender,
    }
    if len(channels) > 1 and callable(getattr(redis_client, "pipeline", None)):
        async with redis_client.pipeline(transaction=False) as pipe:
            for channel in channels:
                pipe.xadd(channel, fields, maxlen=MAX_STREAM_LEN, approximate=True)
            await pipe.execute()
        return
    for channel in channels:
        await redis_client.xadd(channel, fields, maxlen=MAX_STREAM_LEN, approximate=True)
