"""A whole film on the running stack, for free, through the public gateway only.

Opt-in: needs the full stack in sample mode (``STUDIO_MEDIA_PROVIDER=sample``,
``RENDER_SAMPLE_CLIPS=1``, ``STUDIO_ALLOW_SAMPLE_APPROVAL=1``) and ``LIVE_SAMPLE_FILM=1``.
``live-stack-gate.yml`` runs it every night. On a stack that is not in sample mode the
tests stop right after the free create call, so they can't spend money.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pytest
from live_stack_auth import (
    http_timeout_seconds,
    probe_timeout_seconds,
    resolve_internal_service_api_key,
    skip_or_fail,
)

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = os.getenv("LIVE_GATEWAY_URL", "http://127.0.0.1:8200").rstrip("/")
ENABLED = os.getenv("LIVE_SAMPLE_FILM", "").strip().lower() in {"1", "true", "yes", "on"}
API_KEY = resolve_internal_service_api_key()
FILM_TIMEOUT_S = float(os.getenv("LIVE_FILM_TIMEOUT_SECONDS", "600"))
# Without a grace period the service is killed in the middle of its work, as in a crash.
RESTART_COMMAND = shlex.split(
    os.getenv("LIVE_ORCHESTRATOR_RESTART_COMMAND", "")
    or "docker compose -f deploy/docker-compose.yaml restart -t 0 orchestrator"
)
# Where the finished masters are kept for a person to look at; empty means nowhere.
KEEP_DIR = os.getenv("LIVE_FILM_OUTPUT_DIR", "").strip()

pytestmark = pytest.mark.timeout(2 * FILM_TIMEOUT_S + 300)


def _open(method: str, path: str, body: dict[str, Any] | None = None, timeout: float = 0) -> bytes:
    headers = {"x-api-key": API_KEY, "Content-Type": "application/json"}
    data = None if body is None else json.dumps(body).encode()
    request = Request(f"{GATEWAY}{path}", data=data, method=method, headers=headers)
    try:
        with urlopen(request, timeout=timeout or http_timeout_seconds()) as answer:
            return answer.read()
    except HTTPError as exc:
        exc.add_note(f"{method} {path}: {exc.read(2000).decode(errors='replace')}")
        raise


def _wait(what: str, check: Callable[[], Any], seconds: float, every: float) -> Any:
    """Ask until ``check`` gives something true. A gateway that is away is asked again."""
    until = time.monotonic() + seconds
    last: object = "no answer yet"
    while time.monotonic() < until:
        try:
            last = check()
            if last:
                return last
        except HTTPError as exc:
            if exc.code < 500:
                raise
            last = f"HTTP {exc.code}"
        except (URLError, TimeoutError, OSError) as exc:
            last = repr(exc)
        time.sleep(every)
    pytest.fail(f"{what} did not happen within {seconds:.0f} s (last: {last})", pytrace=False)


class Film:
    """One production, moved on with the calls the console makes."""

    def __init__(self, title: str) -> None:
        name = f"{title} {uuid.uuid4().hex[:6]}"
        made = json.loads(_open("POST", "/v1/productions", {"title": name, "brief": {}}))
        self.pid = made["production_id"]
        if made["metadata"].get("sample") is not True:
            pytest.fail(
                "the stack is not in sample mode, so a film could cost money; start it with "
                "STUDIO_MEDIA_PROVIDER=sample",
                pytrace=False,
            )

    def get(self, what: str = "") -> Any:
        return json.loads(_open("GET", f"/v1/productions/{self.pid}{'/' if what else ''}{what}"))

    def post(self, step: str, **body: Any) -> Any:
        return json.loads(_open("POST", f"/v1/productions/{self.pid}/{step}", body, timeout=300))

    def content(self, asset_id: str) -> bytes:
        return _open("GET", f"/v1/productions/{self.pid}/assets/{asset_id}/content", timeout=300)

    def assets(self, kind: str) -> list[dict[str, Any]]:
        return self.get(f"assets?kind={kind}")["assets"]

    def write(self, idea: str) -> int:
        """From the idea to a script that is ready to film; gives the number of shots."""
        turn = self.post("producer", message=idea)
        assert not turn["brief_issues"], turn
        assert turn["estimate"]["total_usd"] == 0
        assert self.post("rights-review")["clear"]
        self.post("lock-brief", cost_cap_usd=0)
        script = self.post("script")
        assert script["status"] == "ready", script
        return sum(len(scene["shots"]) for scene in self.get()["scenes"])

    def running(self) -> bool:
        return bool(self.get("produce")["running"])

    def carry_on(self) -> None:
        """Press Carry on, unless the studio already went on by itself."""
        if self.running() or self.get()["status"] == "in_review":
            return
        try:
            self.post("produce")
        except HTTPError as exc:
            if exc.code != 409 or not (self.running() or self.get()["status"] == "in_review"):
                raise

    def finish(self) -> dict[str, Any]:
        """Wait for the cut and give the master."""

        def stopped() -> dict[str, Any] | None:
            state = self.get("produce")
            return None if state["running"] else state

        state = _wait("the end of the run", stopped, FILM_TIMEOUT_S, 1.0)
        assert state["status"] == "in_review", state
        masters = self.get("masters")["masters"]
        assert len(masters) == 1
        return masters[0]

    def deliver(self) -> None:
        assert self.post("review", decision="approve")["status"] == "delivered"
        assert self.get()["status"] == "delivered"


def _spend() -> dict[str, Any]:
    return json.loads(_open("GET", "/v1/studio/spend"))


def _check_master(film: Film, master: dict[str, Any], seconds: float, tmp_path: Path) -> None:
    """The file itself, as a user would download it."""
    path = tmp_path / f"{film.pid}.mp4"
    path.write_bytes(film.content(master["asset_id"]))
    if KEEP_DIR:
        Path(KEEP_DIR).mkdir(parents=True, exist_ok=True)
        shutil.copy(path, KEEP_DIR)
    report = subprocess.run(
        ["ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_format", str(path)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    probe = json.loads(report.stdout)
    assert sorted(stream["codec_type"] for stream in probe["streams"]) == ["audio", "video"]
    for stream in probe["streams"]:
        assert float(stream["duration"]) == pytest.approx(seconds, abs=0.5)
    tags = probe["format"]["tags"]
    assert tags["sample"] == "true" and tags["ai_generated"] == "true"
    assert master["metadata"]["technical_issues"] == []


def _check_captions(film: Film) -> None:
    captions = film.assets("caption")
    assert captions
    text = film.content(captions[0]["asset_id"]).decode()
    assert "-->" in text and "sample film" in text


@pytest.fixture(scope="module", autouse=True)
def _stack_in_sample_mode() -> None:
    if not ENABLED:
        pytest.skip("Live sample film is opt-in; set LIVE_SAMPLE_FILM=1 to make one.")
    if not API_KEY:
        skip_or_fail("No gateway credential resolved. Set INTERNAL_SERVICE_API_KEY.")
    if not shutil.which("ffprobe"):
        skip_or_fail("ffprobe is needed to check the finished film.")
    try:
        ready = json.loads(_open("GET", "/readyz", timeout=probe_timeout_seconds()))
    except (URLError, TimeoutError, OSError) as exc:
        skip_or_fail(f"Live stack not reachable ({type(exc).__name__}).")
    if not ready.get("ready"):
        skip_or_fail("Gateway is not ready.")


def test_a_film_from_idea_to_delivery(tmp_path: Path) -> None:
    before = _spend()
    film = Film("Nightly film")
    assert film.write("A small robot finds a lost kite and brings it home. 15 seconds.") == 3
    film.post("produce")
    master = film.finish()
    _check_master(film, master, 15.0, tmp_path)
    _check_captions(film)
    film.deliver()

    production = film.get()
    assert production["cost_actual_usd"] == 0 and production["cost_estimate_usd"] == 0
    after = _spend()
    assert after["settled_usd"] == before["settled_usd"]
    assert after["reserved_usd"] == before["reserved_usd"] == 0


def test_a_restart_in_the_middle_of_the_shoot_loses_nothing(tmp_path: Path) -> None:
    before = _spend()
    film = Film("Nightly restart")
    # Longer than the first film, so the restart lands before the last shot is filmed.
    shots = film.write("A paper boat crosses a flooded square at dawn. 60 seconds.")
    film.post("produce")
    made = _wait("the first clip", lambda: film.assets("video"), FILM_TIMEOUT_S, 0.3)
    made += film.assets("image")
    subprocess.run(RESTART_COMMAND, cwd=ROOT, check=True, timeout=180)
    _wait("the studio's return", film.get, 180, 1.0)
    half_done = film.assets("video")
    assert 0 < len(half_done) < shots, "the restart did not land in the middle of the shoot"

    film.carry_on()
    master = film.finish()
    _check_master(film, master, 60.0, tmp_path)
    _check_captions(film)

    # Every file from before the restart is still there and was not made a second time.
    clips = film.assets("video")
    assert len(clips) == len({clip["shot_id"] for clip in clips}) == shots
    now = {asset["asset_id"]: asset for asset in [*clips, *film.assets("image")]}
    for asset in [*made, *half_done]:
        kept = now.get(asset["asset_id"])
        assert kept is not None, f"{asset['kind']} {asset['asset_id']} is gone"
        assert kept["content_digest"] == asset["content_digest"]
        assert film.content(asset["asset_id"])
    subjects = [
        a["metadata"]["subject"] for a in now.values() if a["metadata"].get("subject") is not None
    ]
    assert subjects and len(subjects) == len(set(subjects)), "a reference picture was made twice"
    film.deliver()
    assert film.get()["cost_actual_usd"] == 0
    after = _spend()
    assert after["settled_usd"] == before["settled_usd"] and after["reserved_usd"] == 0


def test_stop_keeps_what_is_finished_and_carry_on_makes_the_rest() -> None:
    film = Film("Nightly stop")
    shots = film.write("A paper boat crosses a flooded square at dawn. 45 seconds.")
    film.post("produce")
    _wait("the first picture", lambda: film.assets("image"), FILM_TIMEOUT_S, 0.05)
    job = film.post("stop")
    assert job["stop_requested_at"] and not job["stop_now"]
    _wait("the stop", lambda: not film.running(), 120, 0.2)
    production = film.get()
    assert production["running_job"] is None and production["interrupted_run"] is None
    assert production["stopped_run"]["now"] is False
    kept = {a["asset_id"] for kind in ("image", "video") for a in film.assets(kind)}
    assert len(film.assets("video")) < shots, "the stop did not land before the last shot"

    film.post("produce")
    film.finish()
    assert film.get()["stopped_run"] is None
    clips = film.assets("video")
    assert len(clips) == len({clip["shot_id"] for clip in clips}) == shots
    assert kept <= {a["asset_id"] for a in [*clips, *film.assets("image")]}
