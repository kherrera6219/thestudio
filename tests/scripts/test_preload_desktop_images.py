"""
test_preload_desktop_images.py

Unit tests for standalone desktop image pre-warming and caching tool.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.preload_desktop_images import (
    DEFAULT_REGISTRY,
    DEFAULT_TAG,
    SERVICE_IMAGES,
    build_images,
    detect_app_version,
    get_all_target_images,
    image_belongs,
    main,
    parse_pull_throughput,
    preload_images,
    pull_with_progress,
    resolve_local_candidate,
)


def test_detect_app_version(tmp_path: Path) -> None:
    # No package.json returns DEFAULT_TAG
    assert detect_app_version(tmp_path) == DEFAULT_TAG

    # Valid package.json
    pkg_dir = tmp_path / "apps" / "mission-control"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "package.json").write_text('{"version": "1.4.2"}', encoding="utf-8")
    assert detect_app_version(tmp_path) == "v1.4.2"


def test_get_all_target_images() -> None:
    targets = get_all_target_images(DEFAULT_REGISTRY, "v1.0.0")
    assert len(targets) == len(SERVICE_IMAGES)

    # Check service image structure
    orch = next(t for t in targets if t[0] == "orchestrator")
    assert orch[1] == f"{DEFAULT_REGISTRY}/thestudio-orchestrator:v1.0.0"
    assert orch[2] == orch[1]
    assert any(t[0] == "render-worker" for t in targets)
    assert not any("sandbox" in t[0] for t in targets)


def test_parse_pull_throughput() -> None:
    line = "e387034c44c5: Downloading [=====> ] 15.5MB/100.0MB"
    parsed = parse_pull_throughput(line)
    assert parsed is not None
    curr, tot = parsed
    assert pytest.approx(curr, 0.1) == 15.5
    assert pytest.approx(tot, 0.1) == 100.0

    # Non-matching line
    assert parse_pull_throughput("Already exists") is None


def test_resolve_local_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    # If image inspect returns True for candidate
    def _mock_inspect(ref: str) -> tuple[bool, float]:
        if ref == "thestudio-orchestrator:latest":
            return True, 180.0
        return False, 0.0

    monkeypatch.setattr("scripts.preload_desktop_images.inspect_image", _mock_inspect)
    monkeypatch.setattr(
        "scripts.preload_desktop_images.image_belongs", lambda _ref, tag, _commit: tag == "v1.0.0"
    )

    cand = resolve_local_candidate(
        published="ghcr.io/kherrera6219/thestudio-orchestrator:v1.0.0",
        local_name="orchestrator",
        tag="v1.0.0",
    )
    assert cand == "thestudio-orchestrator:latest"
    # An image of another version is no stand-in.
    assert resolve_local_candidate("ghcr.io/x/y:v2.0.0", "orchestrator", "v2.0.0") is None


@pytest.mark.parametrize(
    ("labels", "commit", "belongs"),
    [
        ({"version": "2.4.0", "revision": "a" * 40}, "a" * 40, True),
        ({"version": "2.4.0", "revision": "b" * 40}, "a" * 40, False),
        ({"version": "2.4.0", "revision": "unknown"}, "a" * 40, True),
        ({"version": "2.4.0", "revision": "b" * 40}, "", True),
        ({"version": "2.3.0", "revision": "a" * 40}, "a" * 40, False),
        (None, "a" * 40, False),
    ],
)
def test_image_belongs(
    monkeypatch: pytest.MonkeyPatch, labels: dict[str, str] | None, commit: str, belongs: bool
) -> None:
    named = labels and {f"org.opencontainers.image.{key}": value for key, value in labels.items()}
    monkeypatch.setattr(
        "scripts.preload_desktop_images.run_command", lambda _cmd: (0, json.dumps(named))
    )
    assert image_belongs("any", "v2.4.0", commit) is belongs


def test_build_images_passes_the_commit_and_uses_the_apps_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    module = "scripts.preload_desktop_images"
    builds: list[tuple[list[str], str]] = []
    tagged: list[list[str]] = []

    def _run(cmd: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        builds.append((cmd, env["APP_COMMIT"]))
        return subprocess.CompletedProcess(cmd, 0)

    def _command(cmd: list[str], dry_run: bool = False) -> tuple[int, str]:
        tagged.append(cmd)
        return 0, ""

    monkeypatch.setattr(f"{module}.detect_commit", lambda _root: "a" * 40)
    monkeypatch.setattr(f"{module}.subprocess.run", _run)
    monkeypatch.setattr(f"{module}.run_command", _command)
    monkeypatch.setattr(f"{module}.image_belongs", lambda *_args: True)
    assert build_images(tmp_path, DEFAULT_REGISTRY, "v2.4.0") == 0
    assert [commit for _, commit in builds] == ["a" * 40]
    assert [
        "docker",
        "tag",
        "thestudio-orchestrator:latest",
        f"{DEFAULT_REGISTRY}/thestudio-orchestrator:v2.4.0",
    ] in tagged
    assert len(tagged) == len(SERVICE_IMAGES)

    monkeypatch.setattr(f"{module}.image_belongs", lambda *_args: False)
    assert build_images(tmp_path, DEFAULT_REGISTRY, "v2.4.0") == 1


def test_pull_with_progress_dry_run() -> None:
    assert pull_with_progress("any-image:latest", dry_run=True) is True


def test_preload_images_check_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    # All cached scenario
    monkeypatch.setattr("scripts.preload_desktop_images.inspect_image", lambda _ref: (True, 150.0))
    monkeypatch.setattr("scripts.preload_desktop_images.image_belongs", lambda *_args: True)
    ret = preload_images(check_only=True, dry_run=True)
    assert ret == 0

    # Some missing scenario
    monkeypatch.setattr("scripts.preload_desktop_images.inspect_image", lambda _ref: (False, 0.0))
    ret_missing = preload_images(check_only=True, dry_run=True)
    assert ret_missing == 2


def test_preload_images_dry_run_pull_and_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("scripts.preload_desktop_images.inspect_image", lambda _ref: (False, 0.0))
    ret = preload_images(check_only=False, dry_run=True)
    assert ret == 0


def test_main_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("scripts.preload_desktop_images.preload_images", lambda **kwargs: 0)
    assert main(["--check", "--dry-run"]) == 0
    assert main(["--build", "--dry-run"]) == 0
