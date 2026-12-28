"""One version number everywhere, and images that say which build they are."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from scripts import sync_version
from shared_runtime import version

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    for name in (sync_version.SOURCE, *sync_version.TARGETS, *sync_version.OPENAPI):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    return tmp_path


def test_the_repository_has_one_version() -> None:
    assert sync_version.mismatches() == []
    assert sync_version.source_version() == version.VERSION


def test_set_writes_every_place_and_check_finds_what_is_left(copy: Path) -> None:
    changed = sync_version.sync(copy, version="9.8.7")
    assert set(changed) == {sync_version.SOURCE, *sync_version.TARGETS}
    # Only the exported OpenAPI files are left; export_openapi.py writes those.
    assert [problem.split()[0] for problem in sync_version.mismatches(copy)] == [
        *sync_version.OPENAPI
    ]
    lock = json.loads((copy / "apps/mission-control/package-lock.json").read_text("utf-8"))
    assert lock["version"] == lock["packages"][""]["version"] == "9.8.7"
    original = json.loads((ROOT / "apps/mission-control/package-lock.json").read_text("utf-8"))
    del lock["packages"][""], original["packages"][""]
    assert lock["packages"] == original["packages"]
    assert sync_version.sync(copy) == []


@pytest.mark.parametrize("name", list(sync_version.TARGETS))
def test_check_names_the_file_that_differs(copy: Path, name: str) -> None:
    current = sync_version.source_version(copy)
    path = copy / name
    path.write_text(path.read_text("utf-8").replace(f'"{current}"', '"0.0.1"'), "utf-8")
    problems = sync_version.mismatches(copy)
    assert len(problems) == 1
    assert problems[0].startswith(f"{name} has 0.0.1")


def test_the_release_tag_must_be_the_version(copy: Path) -> None:
    current = sync_version.source_version(copy)
    assert sync_version.mismatches(copy, tag=f"v{current}") == []
    assert len(sync_version.mismatches(copy, tag="v0.0.1")) == 1


def test_a_version_the_app_cannot_run_is_refused(copy: Path) -> None:
    with pytest.raises(SystemExit):
        sync_version.sync(copy, version="latest")


def test_every_service_uses_the_shared_version() -> None:
    apps = [
        path
        for path in (ROOT / "services").glob("*/*/*.py")
        if re.search(r"^app = FastAPI\(", path.read_text("utf-8"), re.MULTILINE)
    ]
    assert len(apps) == 5
    for path in apps:
        assert "version=VERSION" in path.read_text("utf-8"), path


def test_every_built_image_is_labelled() -> None:
    services = yaml.safe_load((ROOT / "deploy/docker-compose.yaml").read_text("utf-8"))["services"]
    built = {name: spec["build"] for name, spec in services.items() if "build" in spec}
    assert len(built) == 6
    for name, build in built.items():
        assert build["args"] == {
            "APP_VERSION": sync_version.source_version(),
            "APP_COMMIT": "${APP_COMMIT:-unknown}",
        }, name
        dockerfile = ROOT / "deploy" / build["context"] / build.get("dockerfile", "Dockerfile")
        last_stage = dockerfile.read_text("utf-8").rsplit("\nFROM ", 1)[1]
        for line in (
            "ARG APP_VERSION=unknown",
            "ARG APP_COMMIT=unknown",
            "ENV APP_COMMIT=${APP_COMMIT}",
            'org.opencontainers.image.version="${APP_VERSION}"',
            'org.opencontainers.image.revision="${APP_COMMIT}"',
        ):
            assert line in last_stage, (name, line)

    release = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text("utf-8"))
    steps = release["jobs"]["publish-images"]["steps"]
    args = next(step["with"] for step in steps if step.get("id") == "build")["build-args"]
    assert "APP_VERSION=" in args and "APP_COMMIT=" in args


def test_the_gateway_says_which_build_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    from api_gateway import health
    from api_gateway.main import app

    async def _ready(_app: object) -> dict[str, bool]:
        return dict.fromkeys(("orchestrator_healthy", "database_healthy", "redis_healthy"), True)

    monkeypatch.setattr(health, "dependency_status", _ready)
    monkeypatch.setenv("APP_COMMIT", "abc1234")
    client = TestClient(app)
    for path in ("/readyz", "/health"):
        answer = client.get(path).json()
        assert (answer["version"], answer["build"]) == (version.VERSION, "abc1234")
    monkeypatch.setenv("APP_COMMIT", " ")
    assert client.get("/readyz").json()["build"] == "unknown"
