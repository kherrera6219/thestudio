"""Alertmanager starts only when alerts have somewhere to go."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
START = DEPLOY / "monitoring" / "alertmanager" / "start.sh"
SHELLS = [shell for shell in ("sh", "dash", "busybox") if shutil.which(shell)]


def _start(shell: str, url: str | None) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/usr/bin:/bin", "ALERTMANAGER_CHECK_ONLY": "1"}
    if url is not None:
        env["PAGER_WEBHOOK_URL"] = url
    argv = [shell, *(["sh"] if shell == "busybox" else []), str(START)]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=False, timeout=20)


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "CHANGE_ME_pager_address",
        "https://<your-pager>/hook",
        "https://your-pager.net/hook",
        "https://example.com/hook",
        "https://alerts.example.org:8443/hook",
        "http://user@example.com",
        "http://localhost:9999/alert",
        "http://127.0.0.1/alert",
        "http://[::1]:9999/alert",
        "http://host.docker.internal:9999/pager",
        "HTTP://Host.Docker.Internal:9999/pager",
        "pager.studio.net/hook",
        "http://",
        "http:///hook",
        "https://pager.studio.net/a b",
    ],
)
def test_a_placeholder_is_refused_with_what_to_do(shell: str, url: str | None) -> None:
    done = _start(shell, url)
    assert done.returncode == 78, done.stderr
    assert "PAGER_WEBHOOK_URL" in done.stderr and "Set it in .env" in done.stderr
    # The address can hold a secret, so it is not repeated.
    assert url in (None, "", "http://") or url not in done.stderr


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.slack.com/services/T0/B0/x",
        "http://host.docker.internal:8088/alerts",
        "http://192.168.1.20:9999/pager",
        "http://[fd00::1]:8080/hook",
    ],
)
def test_a_real_address_starts_it(shell: str, url: str) -> None:
    done = _start(shell, url)
    assert (done.returncode, done.stderr) == (0, "")


def test_every_alert_uses_the_checked_address_and_the_studio_needs_none() -> None:
    config = yaml.safe_load((START.parent / "alertmanager.yml").read_text())
    for receiver in config["receivers"]:
        (hook,) = receiver["webhook_configs"]
        assert "url" not in hook and hook["url_file"] == "/tmp/pager-webhook-url"
    assert hook["url_file"] in START.read_text()
    service = yaml.safe_load((DEPLOY / "docker-compose.monitoring.yaml").read_text())["services"][
        "alertmanager"
    ]
    # No default that hides a missing address, and nothing that stops the other services.
    assert service["environment"]["PAGER_WEBHOOK_URL"] == "${PAGER_WEBHOOK_URL:-}"
    assert service["entrypoint"][-1] == "/etc/alertmanager/start.sh"
    # The desktop app starts these two files only.
    for name in ("docker-compose.yaml", "docker-compose.installer.yaml"):
        text = (DEPLOY / name).read_text()
        assert "PAGER_WEBHOOK_URL" not in text and "alertmanager" not in text
