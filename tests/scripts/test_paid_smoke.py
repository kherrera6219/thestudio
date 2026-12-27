"""The bounded paid smoke, against a fake gateway: it stops before money, counts all of it."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import paid_smoke

WORKFLOW = ROOT / ".github" / "workflows" / "paid-smoke.yml"
PID = "prod-1"
RATES = {
    "video_per_second": 0.11,
    "image_per_item": 0.04,
    "voice_per_second": 0.001,
    "music_per_item": 0.08,
    "sfx_per_second": 0.009,
}
CLIP = {"asset_id": "a1", "kind": "video", "role": "clip", "shot_id": "s1", "provider": "gemini"}
MASTER = {"asset_id": "m1", "kind": "master", "provider": "render-worker", "duration_s": 15.0}


class Gateway:
    """A studio that answers well, until a test changes one of its answers."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.actual = 0.0
        self.reserved = 0.0
        self.monthly: float | None = 6.0
        self.provider = {"provider": "gemini", "rates": dict(RATES), "key_in_environment": True}
        self.polls = 1  # times the run is still going when it is asked about
        self.answers: dict[str, Any] = {
            "": {"production_id": PID, "metadata": {}, "brief_issues": []},
            "producer": {
                "source": "model",
                "brief_issues": [],
                "brief": {"target_runtime_s": 15},
                "estimate": {"total_usd": 4.66},
            },
            "rights-review": {"clear": True},
            "lock-brief": {"status": "brief_locked"},
            "script": {"status": "ready", "source": "model", "estimate": {"total_usd": 4.9}},
            "produce": {"running": True},
        }
        self.end: dict[str, Any] = {"running": False, "status": "in_review", "pipeline": {}}
        self.master: dict[str, Any] = {**MASTER, "metadata": {"technical_issues": []}}
        self.fail: dict[str, httpx.Response | Exception] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "the-key"
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        for part, answer in self.fail.items():
            if part in f"{request.method} {path}":
                if isinstance(answer, Exception):
                    raise answer
                return answer
        if request.method == "POST":
            step = path.removeprefix("/v1/productions").removeprefix(f"/{PID}").strip("/")
            if step == "lock-brief":
                assert json.loads(request.content)["cost_cap_usd"] == 6.0
            if step == "produce":
                self.actual, self.reserved = 3.5, 0.0
            return httpx.Response(200, json=self.answers[step])
        if path == "/v1/studio/spend":
            body: Any = {
                "settled_usd": self.actual,
                "reserved_usd": self.reserved,
                "monthly_cap_usd": self.monthly,
            }
        elif path == "/v1/studio/providers":
            body = self.provider
        elif path.endswith("/content"):
            return httpx.Response(200, content=b"film")
        elif path.endswith("/masters"):
            body = {"masters": [self.master] if self.master else []}
        elif path.endswith("/assets"):
            clip = {**CLIP, "model": "omni", "cost_usd": 2.75}
            body = {"assets": [clip, MASTER] if self.actual else []}
        elif path.endswith("/produce"):
            self.polls -= 1
            body = {"running": True} if self.polls >= 0 else self.end
        else:
            body = {"status": self.end["status"], "cost_actual_usd": self.actual}
        return httpx.Response(200, json=body)

    @property
    def steps(self) -> list[str]:
        return [call.rsplit("/", 1)[-1] for call in self.calls if call.startswith("POST")]


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> Gateway:
    monkeypatch.setenv("INTERNAL_SERVICE_API_KEY", "the-key")
    return Gateway()


def _run(gateway: Gateway, out: Path, *args: str) -> tuple[int, dict[str, Any]]:
    code = paid_smoke.main(
        ["--output-dir", str(out), "--poll-seconds", "0", *args],
        transport=httpx.MockTransport(gateway),
    )
    return code, json.loads((out / "spend-report.json").read_text())


def test_a_good_run_makes_one_film_and_accounts_for_every_dollar(
    gateway: Gateway, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, report = _run(gateway, tmp_path)
    assert code == 0, report
    assert report["result"] == "passed" and report["final_status"] == "in_review"
    assert gateway.steps == [
        *("productions", "producer", "rights-review", "lock-brief", "script", "produce"),
    ]
    assert report["estimates_usd"] == {
        "before the first call": 4.66,
        "brief": 4.66,
        "shot list": 4.9,
    }
    assert report["actual_usd"] == 3.5
    assert [(i["item"], i["provider"], i["model"], i["usd"]) for i in report["items"]] == [
        ("video: clip", "gemini", "omni", 2.75),
        ("writing, reviews and jobs without a file", "text models", None, 0.75),
    ]
    assert (tmp_path / "master.mp4").read_bytes() == b"film"
    printed = capsys.readouterr().out
    assert "Estimate (before the first call): $4.66. Cap: $6.00." in printed
    assert "**Actual: $3.50**" in (tmp_path / "spend-report.md").read_text()


def test_an_estimate_above_the_cap_stops_before_any_paid_call(
    gateway: Gateway, tmp_path: Path
) -> None:
    gateway.provider["rates"]["video_per_second"] = 0.5
    code, report = _run(gateway, tmp_path)
    assert code == 1 and "above the $6.00 cap" in report["reason"]
    assert gateway.steps == []
    assert report["actual_usd"] == 0


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"monthly": None}, "STUDIO_MONTHLY_CAP_USD=6"),
        ({"monthly": 200.0}, "STUDIO_MONTHLY_CAP_USD=6"),
        ({"provider": {"provider": "sample", "rates": {}}}, "sample mode"),
        ({"provider": {"provider": "dry-run", "rates": {}}}, "not a real one"),
        ({"provider": {"provider": "gemini", "rates": RATES}}, "no Gemini key"),
        ({"provider": {"provider": "gemini", "key_in_environment": True}}, "could not be read"),
    ],
)
def test_a_wrong_stack_is_refused_for_free(
    gateway: Gateway, tmp_path: Path, change: dict[str, Any], said: str
) -> None:
    vars(gateway).update(change)
    code, report = _run(gateway, tmp_path)
    assert code == 1 and said in report["reason"]
    assert gateway.steps == []


@pytest.mark.parametrize(
    ("step", "change", "said"),
    [
        ("", {"brief_issues": ["no title"]}, "not complete"),
        ("", {"metadata": {"sample": True}}, "sample film"),
        ("producer", {"source": "fallback"}, "no language model"),
        ("producer", {"brief_issues": ["length"]}, "left the brief open"),
        ("producer", {"brief": {"target_runtime_s": 60}}, "changed the length"),
        ("producer", {"estimate": {"total_usd": 7}}, "above the $6.00 cap"),
        ("producer", {"estimate": {}}, "estimate is missing"),
        ("rights-review", {"clear": False}, "not clear"),
        ("script", {"status": "needs_approval", "estimate": {"total_usd": 6.5}}, "$6.50"),
        ("script", {"status": "needs_revision", "estimate": None}, "needs_revision"),
        ("script", {"source": "fallback"}, "no language model"),
    ],
)
def test_a_step_that_goes_wrong_never_reaches_the_shoot(
    gateway: Gateway, tmp_path: Path, step: str, change: dict[str, Any], said: str
) -> None:
    gateway.answers[step] = {**gateway.answers[step], **change}
    code, report = _run(gateway, tmp_path)
    assert code == 1 and said in report["reason"]
    assert "produce" not in gateway.steps and "approve-estimate" not in gateway.steps


def test_a_run_that_stops_is_not_started_again(gateway: Gateway, tmp_path: Path) -> None:
    gateway.end = {
        "running": False,
        "status": "in_production",
        "pipeline": {"status": "shoot_stopped_at_cap"},
    }
    code, report = _run(gateway, tmp_path)
    assert code == 1 and "shoot_stopped_at_cap" in report["reason"]
    assert gateway.steps.count("produce") == 1
    assert report["actual_usd"] == 3.5 and report["items"]


def test_a_lost_answer_is_not_asked_for_again(gateway: Gateway, tmp_path: Path) -> None:
    gateway.fail["POST /v1/productions/prod-1/script"] = httpx.ReadTimeout("late")
    code, report = _run(gateway, tmp_path)
    assert code == 1 and "ReadTimeout" in report["reason"]
    assert gateway.steps.count("script") == 1


def test_a_film_that_takes_too_long_counts_what_is_still_reserved(
    gateway: Gateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway.polls = 10
    monkeypatch.setattr(paid_smoke.time, "sleep", lambda _s: setattr(gateway, "reserved", 1.25))
    clock = iter([0.0, 0.0, 99.0])
    monkeypatch.setattr(paid_smoke.time, "monotonic", lambda: next(clock))
    code, report = _run(gateway, tmp_path, "--timeout-seconds", "50")
    assert code == 1 and "not finished" in report["reason"]
    assert report["reserved_usd"] == 1.25 and report["actual_usd"] == 4.75


def test_spending_above_the_cap_fails_a_finished_film(gateway: Gateway, tmp_path: Path) -> None:
    original = gateway.__call__

    def dearer(request: httpx.Request) -> httpx.Response:
        answer = original(request)
        gateway.actual = 6.25 if gateway.actual else 0.0
        return answer

    code = paid_smoke.main(
        ["--output-dir", str(tmp_path), "--poll-seconds", "0"],
        transport=httpx.MockTransport(dearer),
    )
    report = json.loads((tmp_path / "spend-report.json").read_text())
    assert code == 1 and report["result"] == "failed"
    assert report["actual_usd"] == 6.25 and "above the cap" in report["reason"]


@pytest.mark.parametrize(
    ("master", "said"),
    [
        (None, "no master"),
        ({**MASTER, "metadata": {"technical_issues": ["silent"]}}, "silent"),
        ({**MASTER, "duration_s": 3.0}, "3.0 s long"),
    ],
)
def test_a_bad_master_fails(gateway: Gateway, tmp_path: Path, master: Any, said: str) -> None:
    gateway.master = master
    code, report = _run(gateway, tmp_path)
    assert code == 1 and said in report["reason"] and report["actual_usd"] == 3.5


def test_a_spend_that_cannot_be_read_is_said_and_fails(gateway: Gateway, tmp_path: Path) -> None:
    gateway.fail["/assets"] = httpx.Response(502, text="down")
    code, report = _run(gateway, tmp_path)
    assert code == 1 and "check the providers' own pages" in report["reason"]


def test_a_rehearsal_on_a_sample_stack_is_marked(gateway: Gateway, tmp_path: Path) -> None:
    gateway.provider = {"provider": "sample", "rates": {}}
    gateway.answers[""]["metadata"] = {"sample": True}
    gateway.answers["producer"]["estimate"] = {"total_usd": 0}
    gateway.answers["script"]["estimate"] = {"total_usd": 0}
    code, _report = _run(gateway, tmp_path, "--allow-sample")
    assert code == 0
    assert "Sample mode" in (tmp_path / "spend-report.md").read_text()


def test_the_cap_cannot_be_raised_and_the_key_is_needed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for cap in ("6.01", "0", "nan"):
        with pytest.raises(SystemExit):
            paid_smoke.parse_args(["--cap-usd", cap])
    monkeypatch.delenv("INTERNAL_SERVICE_API_KEY", raising=False)
    assert paid_smoke.main(["--output-dir", str(tmp_path)]) == 2


def test_only_a_person_can_start_the_workflow() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    flow = yaml.safe_load(text)
    # YAML reads the key "on" as true.
    assert list(flow[True]) == ["workflow_dispatch"]
    assert flow[True]["workflow_dispatch"]["inputs"]["confirm"]["required"] is True
    jobs = flow["jobs"]
    assert jobs["paid-smoke"]["environment"] == "paid-smoke"
    assert jobs["paid-smoke"]["needs"] == "confirm"
    assert "secrets." not in json.dumps(jobs["confirm"])
    assert "STUDIO_MONTHLY_CAP_USD=6" in text and "--allow-sample" not in text
    for other in WORKFLOW.parent.glob("*.yml"):
        if other != WORKFLOW:
            assert "paid-smoke" not in other.read_text(encoding="utf-8"), other.name
    for used in re.findall(r"uses: (\S+)", text):
        assert re.search(r"@[0-9a-f]{40}$", used), used
