"""Build output, tests, backups and secrets stay out of the images; what they need gets in."""

from __future__ import annotations

import fnmatch
import importlib.util
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONSOLE = "apps/mission-control"
JUNK = (
    ".git/config",
    ".next/server/page.js",
    ".env",
    ".env.local",
    "backups/studio.dump",
    "coverage/index.html",
    "dist/app.js",
    "node_modules/next/index.js",
    "output/film.mp4",
    "playwright-report/index.html",
    "reports/junit.xml",
    "server.key",
    "studio.log",
    "test-results/shot.png",
)


def _expression(pattern: str) -> re.Pattern[str]:
    """Docker's rules: ``**`` is any number of folders, ``*`` stays within one."""
    parts = []
    for part in pattern.strip("/").split("/"):
        parts.append(
            "(?:.*/)?"
            if part == "**"
            else fnmatch.translate(part)[:-2].replace(".*", "[^/]*") + "/"
        )
    return re.compile("".join(parts).removesuffix("/") + r"(?:/.*)?")


def _sent(folder: Path, files: list[str]) -> set[str]:
    """What Docker takes from a folder: the last line of .dockerignore that fits decides."""
    lines = (folder / ".dockerignore").read_text(encoding="utf-8").splitlines()
    rules = [
        (_expression(line.removeprefix("!")), line.startswith("!"))
        for line in (line.strip() for line in lines)
        if line and not line.startswith("#")
    ]
    sent = set()
    for file in files:
        taken = [keeps for rule, keeps in rules if rule.fullmatch(file)]
        if not taken or taken[-1]:
            sent.add(file)
    return sent


def _tracked(folder: str = ".") -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files"], cwd=ROOT / folder, capture_output=True, text=True, check=True
    )
    return listed.stdout.splitlines()


def test_the_rules_are_read_as_docker_does(tmp_path) -> None:
    (tmp_path / ".dockerignore").write_text(
        "*\n!src\n# note\n**/dist\n**/*.py[co]\n**/.env.*\n!src/.env.example\n"
    )
    files = [
        "a.txt",
        "src/a.py",
        "src/a.pyc",
        "src/x/dist/y/z",
        "src/distance",
        "src/.env.example",
        "src/.env.x",
    ]
    assert _sent(tmp_path, files) == {"src/a.py", "src/distance", "src/.env.example"}


@pytest.mark.parametrize("context", [".", CONSOLE])
def test_build_output_and_private_files_stay_out(context) -> None:
    folders = ["", "services/", "services/orchestrator/", "shared_runtime/deep/er/"]
    if context == CONSOLE:
        folders = ["", "app/", "electron/deep/er/"]
    junk = [f"{folder}{name}" for folder in folders for name in JUNK]
    assert _sent(ROOT / context, junk) == set()


def test_a_service_gets_its_own_code_and_nothing_else_of_the_repository() -> None:
    tracked = _tracked()
    sent = _sent(ROOT, tracked)
    assert {name.split("/")[0] for name in sent} == {
        "protocol",
        "schemas",
        "services",
        "shared_runtime",
    }
    needed = {
        name
        for name in tracked
        if name.startswith(("protocol/", "schemas/", "services/", "shared_runtime/"))
    }
    assert needed == sent


def test_the_console_gets_everything_but_the_tests_and_the_installer() -> None:
    tracked = _tracked(CONSOLE)
    left = set(tracked) - _sent(ROOT / CONSOLE, tracked)
    assert {name.split("/")[0] for name in left} == {"build", "e2e"}


def test_every_source_a_dockerfile_copies_is_sent() -> None:
    sent = _sent(ROOT, _tracked())
    for dockerfile in ROOT.glob("services/*/Dockerfile"):
        text = dockerfile.read_text(encoding="utf-8").replace("\\\n", " ")
        for line in re.findall(r"^COPY (?!--from)(.+)$", text, re.MULTILINE):
            for source in line.split()[:-1]:
                assert any(name == source or name.startswith(f"{source}/") for name in sent), (
                    dockerfile,
                    source,
                )


def _size_check() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_image_size", ROOT / "scripts/check_image_size.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_image_has_a_size_limit_that_ci_applies(monkeypatch, capsys) -> None:
    check = _size_check()
    job = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf-8"))["jobs"][
        "docker-build"
    ]
    assert {entry["service"] for entry in job["strategy"]["matrix"]["include"]} == set(check.LIMITS)
    runs = [step.get("run", "") for step in job["steps"]]
    assert any("check_image_size.py" in run for run in runs)

    def docker(size: int) -> None:
        done = subprocess.CompletedProcess([], 0, stdout=f"{size}\n", stderr="")
        monkeypatch.setattr(check.subprocess, "run", lambda *_a, **_k: done)

    docker(200_000_000)
    assert check.main(["dashboard", "x"]) == 0
    docker(2_000_000_000)
    assert check.main(["dashboard", "x"]) == 1
    assert "2000 MB, more than the 350 MB" in capsys.readouterr().err
