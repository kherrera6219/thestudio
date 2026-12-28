"""The real orchestrator for tests that kill it: ``uvicorn live_orchestrator:app``.

Only two things are not real: object storage is a folder (``LIVE_MEDIA_DIR``), which like a
real store outlives the process, and the render worker answers inside this process, unless
``LIVE_RENDER_URL`` names one. With
``LIVE_SLOW_JOB_S`` each generation job takes at least that long, and with ``LIVE_SLOW_MODEL_S``
each answer of a writing model, so a test can stop the process in the middle of one. A clip is
priced at $1, so lost work shows in the spending.
"""

from __future__ import annotations

import asyncio
import importlib
import os
from pathlib import Path
from urllib.parse import quote

import httpx

object_store = importlib.import_module("orchestrator.object_store")
studio_render = importlib.import_module("orchestrator.studio_render")
render_client = importlib.import_module("orchestrator.render_client")
media_providers = importlib.import_module("orchestrator.studio.media_providers")

FOLDER = Path(os.environ["LIVE_MEDIA_DIR"])


def _path(key: str) -> Path:
    return FOLDER / quote(key, safe="")


def _put(_settings, key, body, content_type="", metadata=None):
    _path(key).write_bytes(body)
    return {"bucket": "studio", "key": key, "etag": "e", "url": "u"}


def _get(_settings, key):
    return _path(key).read_bytes() if _path(key).exists() else None


def _open(_settings, key, byte_range=None):
    body = _get(_settings, key)
    return None if body is None else object_store.OpenObject(iter([body]), len(body), None)


object_store.put_object = _put
object_store.get_object = _get
object_store.open_object = _open
# With LIVE_RENDER_URL it is a worker of its own.
if not (RENDER_URL := os.getenv("LIVE_RENDER_URL", "")):
    worker = importlib.import_module("render_worker.main")
render_client.default_client = lambda: render_client.HttpRenderClient(
    RENDER_URL or "http://render",
    api_key="worker-key",
    transport=None if RENDER_URL else httpx.ASGITransport(app=worker.app),
)

_generate = media_providers.SampleProvider.generate


async def _slowly(self, request):
    """The order is out and its answer takes a while, like a real provider's."""
    result = await _generate(self, request)
    await asyncio.sleep(float(os.getenv("LIVE_SLOW_JOB_S", "0")))
    return result


def _priced(_self, request) -> float:
    return 1.0 if request.kind is media_providers.MediaKind.VIDEO else 0.0


media_providers.SampleProvider.generate = _slowly
media_providers.SampleProvider.estimate_cost = _priced

llm = importlib.import_module("orchestrator.llm_delegation")
_answer = llm._call_with_agent_system


async def _thinking(**kwargs):
    await asyncio.sleep(float(os.getenv("LIVE_SLOW_MODEL_S", "0")))
    return await _answer(**kwargs)


llm._call_with_agent_system = _thinking

app = importlib.import_module("orchestrator.main").app
