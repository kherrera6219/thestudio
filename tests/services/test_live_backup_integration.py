"""Backup and restore against the running stack: real PostgreSQL, SeaweedFS and output folder."""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

from test_live_production_flow_integration import (
    GATEWAY_BASE_URL,
    _request_json,
    _require_live_stack,
)

ADMIN_KEY = os.getenv("LIVE_ADMIN_API_KEY", "")


def _admin(path: str) -> Any:
    headers = {"x-api-key": ADMIN_KEY} if ADMIN_KEY else None
    status, body = _request_json("GET", f"{GATEWAY_BASE_URL}/v1/maintenance{path}", headers=headers)
    assert status == 200
    return body


def _start(path: str, payload: dict[str, Any] | None = None) -> None:
    """Start a job; the studio's own upkeep may have the turn just now."""
    headers = {"x-api-key": ADMIN_KEY} if ADMIN_KEY else None
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        status, body = _request_json(
            "POST", f"{GATEWAY_BASE_URL}/v1/maintenance{path}", payload=payload, headers=headers
        )
        if status == 202:
            return
        assert status == 409, body
        time.sleep(1)
    raise AssertionError("the studio stayed busy")


def _wait_for_job() -> dict[str, Any]:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        state = _admin("/backups")
        if state["job"]["status"] != "running":
            assert state["job"]["status"] == "finished", state["job"]["error"]
            return state
        time.sleep(1)
    raise AssertionError("the job did not finish in time")


def _titles() -> set[str]:
    _status, body = _request_json("GET", f"{GATEWAY_BASE_URL}/v1/productions")
    return {production["title"] for production in body["productions"]}


def _create(title: str) -> None:
    status, _body = _request_json(
        "POST", f"{GATEWAY_BASE_URL}/v1/productions", payload={"title": title}
    )
    assert status == 201


def test_live_backup_and_restore() -> None:
    _require_live_stack()
    kept, later = (f"Backup test {uuid.uuid4().hex[:8]}" for _ in range(2))
    _create(kept)
    _start("/backup")
    newest = _wait_for_job()["backups"][0]
    assert newest["with_media"] and newest["productions"] >= 1

    _create(later)
    _start("/restore", {"name": newest["name"]})
    _wait_for_job()
    titles = _titles()
    assert kept in titles and later not in titles
    _create(later)  # the restored database still takes new rows
