"""The Windows installer runs `docker compose up --no-build` with no source tree.

Every service the base compose file builds from source must therefore be
replaced by a published image in deploy/docker-compose.installer.yaml, and the
release workflow must publish every image the installed app pulls -- otherwise
a user's first start fails trying to build or pull something that does not
exist.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "deploy" / "docker-compose.yaml"
OVERLAY = ROOT / "deploy" / "docker-compose.installer.yaml"
PORTS = ROOT / "deploy" / "docker-compose.ports.yaml"
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
FACTORY_STACK = ROOT / "apps" / "mission-control" / "electron" / "factory-stack.ts"


def _services(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["services"]


def test_installer_overlay_replaces_every_build_context() -> None:
    base = _services(BASE)
    overlay = _services(OVERLAY)
    built = {
        name
        for name, spec in base.items()
        if "build" in spec and "sandbox-images" not in (spec.get("profiles") or [])
    }
    assert built, "expected services built from source in the base compose file"
    uncovered = sorted(built - {n for n, s in overlay.items() if s.get("image")})
    assert not uncovered, f"installer would try to build from source: {uncovered}"


def test_the_logs_of_every_installed_container_have_a_limit() -> None:
    """Docker keeps them without end otherwise, and fills the person's disk."""
    services = _services(BASE)
    for name, overlay in _services(OVERLAY).items():
        services[name] = services[name] | overlay
    assert len(services) >= 11
    for name, spec in services.items():
        logging = spec["logging"]
        assert logging["driver"] == "json-file", name
        size, files = logging["options"]["max-size"], int(logging["options"]["max-file"])
        assert re.fullmatch(r"\d+m", size), (name, size)
        assert int(size[:-1]) * files <= 30, (name, size, files)


def test_installer_images_are_pinned_to_the_app_release() -> None:
    for name, spec in _services(OVERLAY).items():
        image = spec["image"]
        assert image.endswith(":${FACTORY_IMAGE_TAG:-latest}"), (name, image)
        assert "thestudio-" in image


def test_release_publishes_every_image_the_installed_app_pulls() -> None:
    release = yaml.safe_load(RELEASE.read_text(encoding="utf-8"))
    matrix = release["jobs"]["images"]["strategy"]["matrix"]["include"]
    published = {entry["service"] for entry in matrix}

    overlay_images = {
        re.search(r"/thestudio-([a-z0-9-]+):", spec["image"]).group(1)
        for spec in _services(OVERLAY).values()
    }
    stack_source = FACTORY_STACK.read_text(encoding="utf-8")
    service = set(
        re.findall(
            r'^\s+"([a-z0-9-]+)",$',
            stack_source.split("SERVICE_IMAGES")[1].split("] as const")[0],
            re.MULTILINE,
        )
    )

    assert service, "factory-stack.ts lists no service images"
    missing = sorted((overlay_images | service) - published)
    assert not missing, f"installed app would pull images the release never publishes: {missing}"


def test_release_waits_for_every_check_before_it_publishes() -> None:
    jobs = yaml.safe_load(RELEASE.read_text(encoding="utf-8"))["jobs"]
    called = {name: job.get("uses", "") for name, job in jobs.items()}
    assert called["tests"].endswith("/ci.yml")
    assert called["security"].endswith("/security.yml")
    assert called["staging-live-gate"].endswith("/live-stack-gate.yml")
    for job in ("images", "publish"):
        assert {"tests", "security", "staging-live-gate"} <= set(jobs[job]["needs"]), job


# theFactory's desktop app is often installed on the same PC. Its installer,
# uninstaller and stack are found by the names below, so sharing any of them
# would let one product's uninstaller act on the other.

INSTALLER_NSH = ROOT / "apps" / "mission-control" / "build" / "installer.nsh"
ELECTRON_IDENTITY = ROOT / "apps" / "mission-control" / "electron" / "identity.ts"
PACKAGE_JSON = ROOT / "apps" / "mission-control" / "package.json"


def test_desktop_app_identity_is_thestudios_everywhere() -> None:
    build = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))["build"]
    identity = ELECTRON_IDENTITY.read_text(encoding="utf-8")
    nsh = INSTALLER_NSH.read_text(encoding="utf-8")

    assert build["appId"] == "com.thestudio.console"
    assert f'AUTOSTART_NAME = "{build["appId"]}"' in identity
    assert f'FACTORY_AUTOSTART_NAME "{build["appId"]}"' in nsh
    # The uninstaller deletes $APPDATA\${PRODUCT_NAME}; the app must write there.
    assert build["productName"] == "theStudio Console"
    assert f'PRODUCT_NAME = "{build["productName"]}"' in identity
    assert 'COMPOSE_PROJECT = "thestudio-app"' in FACTORY_STACK.read_text(encoding="utf-8")
    assert "thefactory" not in nsh.lower()


def test_uninstall_shortcut_is_created_and_removed() -> None:
    nsh = INSTALLER_NSH.read_text(encoding="utf-8")
    install, uninstall = nsh.split("!macro customUnInstall", 1)
    for desktop in ("$DESKTOP", "$PROFILE\\Desktop"):
        shortcut = f'"{desktop}\\Uninstall ${{SHORTCUT_NAME}}.lnk"'
        assert f"CreateShortCut {shortcut}" in install
        assert f"Delete {shortcut}" in uninstall


def test_uninstall_keeps_the_backups_unless_their_own_box_is_ticked() -> None:
    page, uninstall = INSTALLER_NSH.read_text(encoding="utf-8").split("!macro customUnInstall", 1)
    box = page.index("Pop $FactoryBackupsBox")
    assert "NSD_Check} $FactoryBackupsBox" not in page, "the box starts unticked"
    assert (
        box < page.index("EnableWindow $FactoryBackupsBox 0") < page.index("nsDialogs::Show", box)
    )
    leave = page.split("Function un.FactoryDataLeave", 1)[1].split("FunctionEnd", 1)[0]
    ticked = leave.index("${NSD_GetState} $FactoryBackupsBox $0")
    assert (
        leave.index('StrCpy $FactoryRemoveBackups "0"')
        < ticked
        < leave.index('StrCpy $FactoryRemoveBackups "1"')
    )

    # The whole data folder goes only with the box; a silent uninstall never asks, so never gets there.
    whole = 'RMDir /r "$R8"'
    assert uninstall.count("RMDir /r") == 1
    assert '!insertmacro studioClearPageCache "$INSTDIR"' in uninstall  # only the page cache
    asked = uninstall.index('${If} $FactoryRemoveBackups == "1"')
    kept = uninstall.index("${Else}", asked)
    assert asked < uninstall.index(whole) < kept
    assert '!insertmacro factoryDeleteAllBut "$R8" "output"' in uninstall[kept:]
    assert '!insertmacro factoryDeleteAllBut "$R8\\output" "backups"' in uninstall[kept:]
    # That is where the backups are, and where the app looks for them.
    compose = (ROOT / "apps" / "mission-control" / "electron" / "second-copy.ts").read_text(
        encoding="utf-8"
    )
    assert '"output", "backups"' in compose


def test_host_ports_in_env_example_match_compose_and_are_unique() -> None:
    """The desktop app generates its configuration from .env.example."""
    env = dict(
        line.split("=", 1)
        for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        if re.match(r"^[A-Z0-9_]+_HOST_PORT=", line)
    )
    compose = BASE.read_text(encoding="utf-8") + PORTS.read_text(encoding="utf-8")
    defaults = dict(re.findall(r"\$\{([A-Z0-9_]+_HOST_PORT):-(\d+)\}", compose))
    assert defaults
    assert {k: env.get(k, v) for k, v in defaults.items()} == defaults
    assert len(set(defaults.values())) == len(defaults)


def test_tls_certificate_mounts_can_live_outside_the_install_folder() -> None:
    mounts = re.findall(
        r"^\s+- (\S+):/\S*certs:ro$", BASE.read_text(encoding="utf-8"), re.MULTILINE
    )
    assert mounts
    assert set(mounts) == {
        "${FACTORY_REDIS_CERTS:-./.local/redis-certs}",
        "${FACTORY_POSTGRES_CERTS:-./.local/postgres-certs}",
    }
