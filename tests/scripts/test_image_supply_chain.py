"""The images the studio runs are pinned, and a scan with a finding stops a build and a release."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
DIGEST = "@sha256:" + "a" * 64
OWN = {
    "orchestrator",
    "api-gateway",
    "protocol-bus-mcp",
    "dashboard",
    "render-worker",
    "mission-control",
}


def _script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pins = _script("check_image_pins")
zap = _script("prepare_zap_scan")
zap_findings = _script("show_zap_findings")


def _workflow(name: str) -> dict[str, Any]:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def test_every_image_in_the_repository_is_pinned() -> None:
    found = list(pins.images(ROOT))
    assert len(found) > 25
    assert [f"{where}: {why}" for where, image in found if (why := pins.problem(image))] == []


@pytest.mark.parametrize(
    "image",
    [
        "redis",
        "redis:latest" + DIGEST,
        "redis:8" + DIGEST,
        "redis:8.12.2-alpine",
        "postgres:17.2" + DIGEST,
        "docker.io/library/postgres:17.2" + DIGEST,
    ],
)
def test_an_unpinned_image_or_another_postgres_is_rejected(image) -> None:
    assert pins.problem(image)


def test_a_pinned_image_is_accepted() -> None:
    assert not pins.problem("redis:8.12.2-alpine" + DIGEST)
    assert not pins.problem("postgres:16.16" + DIGEST)


def test_dependabot_can_raise_the_pins_but_not_postgres_to_a_new_major() -> None:
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    compose = [u for u in config["updates"] if u["package-ecosystem"] == "docker-compose"]
    assert compose, "nothing updates the pinned images"
    ignored = [rule for update in compose for rule in update.get("ignore", [])]
    assert any(
        "postgres" in rule["dependency-name"]
        and "version-update:semver-major" in rule["update-types"]
        for rule in ignored
    )


def _blocking_scans(job: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        step["with"]
        for step in job["steps"]
        if "trivy-action" in step.get("uses", "")
        and str(step["with"].get("exit-code")) == "1"
        and not step.get("continue-on-error")
    ]


@pytest.mark.parametrize(
    ("workflow", "job"), [("ci.yml", "docker-build"), ("release.yml", "images")]
)
def test_a_serious_finding_stops_the_build_and_the_release(workflow, job) -> None:
    config = _workflow(workflow)["jobs"][job]
    assert {entry["service"] for entry in config["strategy"]["matrix"]["include"]} == OWN
    assert not config.get("continue-on-error")
    [scan] = _blocking_scans(config)
    assert {"HIGH", "CRITICAL"} <= set(scan["severity"].replace(" ", "").split(","))
    assert str(scan["ignore-unfixed"]).lower() == "true"
    assert scan["trivyignores"] == ".trivyignore"


def test_a_release_scans_before_it_pushes() -> None:
    steps = _workflow("release.yml")["jobs"]["images"]["steps"]
    pushes = [
        n
        for n, step in enumerate(steps)
        if str((step.get("with") or {}).get("push")).lower() == "true"
        or "push=true" in str((step.get("with") or {}).get("outputs"))
        or "docker push" in step.get("run", "")
    ]
    [scan] = [n for n, s in enumerate(steps) if (s.get("with") or {}).get("exit-code")]
    assert pushes
    assert scan < min(pushes)


def _bad_ignores(text: str, today: dt.date) -> list[str]:
    wrong, before = [], ""
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            entry = re.fullmatch(r"((?:CVE|GHSA)-\S+) exp:(\d{4}-\d\d-\d\d)", line)
            until = dt.date.fromisoformat(entry[2]) if entry else None
            if until is None or not today <= until <= today + dt.timedelta(days=90):
                wrong.append(line)
            elif not re.match(r"# \d{4}-\d\d-\d\d \S+.*: .*: .+", before):
                wrong.append(f"{line} (no reason above it)")
        before = line
    return wrong


def test_ignored_findings_have_a_reason_and_an_end_date() -> None:
    today = dt.datetime.now(tz=dt.UTC).date()
    assert _bad_ignores((ROOT / ".trivyignore").read_text(encoding="utf-8"), today) == []

    day = dt.date(2026, 12, 26)
    reason = "# 2026-12-26 someone: redis, openssl: not reachable\n"
    assert _bad_ignores(f"{reason}CVE-2026-1 exp:2027-01-26", day) == []
    for text in (
        f"{reason}CVE-2026-1",
        f"{reason}CVE-2026-1 exp:2028-01-26",
        f"{reason}CVE-2026-1 exp:2026-01-26",
        "CVE-2026-1 exp:2027-01-26",
    ):
        assert _bad_ignores(text, day), text


def test_code_scanning_covers_both_languages() -> None:
    job = _workflow("codeql.yml")["jobs"]["analyze"]
    text = yaml.safe_dump(job)
    assert "python" in text
    assert "javascript-typescript" in text
    assert job["permissions"]["security-events"] == "write"


def test_every_action_is_pinned_to_a_commit() -> None:
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            for uses in [job.get("uses"), *(s.get("uses") for s in job.get("steps", []))]:
                if uses and not uses.startswith("./"):
                    assert re.search(r"@[0-9a-f]{40}$", uses), f"{path.name}: {name}: {uses}"


def test_the_security_scan_asks_everything_costs_nothing_and_fails_on_high_findings() -> None:
    job = _workflow("live-stack-gate.yml")["jobs"]["api-security-scan"]
    text = yaml.safe_dump(job)
    # The scan calls every route with an administrator's key: with an AI key it could spend money.
    assert "secrets." not in text
    assert "STUDIO_MEDIA_PROVIDER=sample" in text
    assert not any(step.get("continue-on-error") for step in job["steps"])
    plan = yaml.safe_load((ROOT / ".github/zap/api-scan.yaml").read_text(encoding="utf-8"))
    jobs = {entry["type"]: entry for entry in plan["jobs"]}
    assert jobs["exitStatus"]["parameters"]["errorLevel"] == "High"
    assert {"openapi", "activeScan", "report"} <= set(jobs)
    assert jobs["activeScan"]["parameters"]["threadPerHost"] == 1
    assert plan["env"]["parameters"]["failOnError"] is True


def test_the_scan_gets_the_whole_api_without_the_endless_stream() -> None:
    spec = json.loads((ROOT / "docs/openapi/api-gateway.v1.json").read_text(encoding="utf-8"))
    ready = zap.for_the_scan(spec, "http://localhost:8200", "prod-1")
    assert set(spec["paths"]) - set(ready["paths"]) == zap.ENDLESS
    assert ready["servers"] == [{"url": "http://localhost:8200"}]
    production = ready["paths"]["/v1/productions/{production_id}"]["get"]["parameters"]
    assert {p["name"]: p["example"] for p in production if p["in"] == "path"} == {
        "production_id": "prod-1"
    }


def test_the_log_of_the_scan_names_the_findings_and_where_they_are() -> None:
    def alert(risk: int, name: str) -> dict[str, object]:
        place = {"method": "GET", "uri": "http://localhost:8200/v1/x", "attack": "' OR 1=1"}
        return {
            "riskcode": str(risk),
            "riskdesc": ["Info", "Low", "Medium", "High"][risk],
            "alert": name,
            "count": "1",
            "instances": [place],
        }

    report = {"site": [{"alerts": [alert(1, "small"), alert(2, "medium"), alert(3, "worst")]}]}
    text = zap_findings.lines(report)
    assert [line for line in text if line[0] != " "] == [
        "High: worst (1 places)",
        "Medium: medium (1 places)",
    ]
    assert "GET http://localhost:8200/v1/x" in text[1] and "OR 1=1" in text[1]
    assert zap_findings.lines({"site": []}) == ["nothing of medium or high risk"]


def test_the_scan_sends_its_key_only_to_this_machine() -> None:
    for url in ("http://localhost.example.com/", "https://example.com/", "file:///etc/passwd"):
        with pytest.raises(SystemExit, match="only for a studio on this machine"):
            zap._call(url, "key")
