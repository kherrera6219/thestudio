"""Every setting is defined once, and everything that names one agrees with the definition."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from shared_runtime import flags
from shared_runtime.config import check_value
from shared_runtime.settings_catalog import (
    COMPOSE,
    CONSOLE,
    DESKTOP,
    RETIRED,
    SERVICES,
    SETTINGS,
    TOOLS,
    is_known,
)

ROOT = Path(__file__).resolve().parents[2]
CONSOLE_ROOT = ROOT / "apps" / "mission-control"
FOLDERS = {
    "orchestrator": "services/orchestrator/orchestrator",
    "api-gateway": "services/api-gateway/api_gateway",
    "protocol-bus-mcp": "services/protocol-bus-mcp/protocol_bus",
    "render-worker": "services/render-worker/render_worker",
    "dashboard": "services/dashboard/dashboard",
}
# The only files that may read the environment themselves, and why.
READERS = {
    "shared_runtime/config.py": "it is the reader",
    "shared_runtime/environments.py": "config.py needs it to read anything",
    "shared_runtime/agent_keys.py": "looks through all names for the keys of the roles",
    "services/render-worker/render_worker/tools.py": "gives PATH to FFmpeg",
}
READ = {"text", "number", "integer", "flag", "choice", "check_value", "is_on"}


def _files() -> list[Path]:
    return [*(ROOT / "services").rglob("*.py"), *(ROOT / "shared_runtime").glob("*.py")]


def test_nothing_else_reads_the_environment() -> None:
    found = set()
    for path in _files():
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            direct = isinstance(node, ast.Attribute) and node.attr in {"getenv", "environ"}
            taken = isinstance(node, ast.ImportFrom) and node.module == "os"
            if direct or (taken and {a.name for a in node.names} & {"getenv", "environ"}):
                found.add(path.relative_to(ROOT).as_posix())
    assert found == set(READERS)
    worker = (ROOT / "services/render-worker/render_worker/tools.py").read_text("utf-8")
    assert re.findall(r"os\.(?:getenv|environ)\W+(\w+)", worker) == ["PATH"]


def _names_read(path: Path) -> set[str]:
    """The settings a file reads, by name or through a constant that holds the name."""
    tree = ast.parse(path.read_text("utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in READ
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in {"config", "settings", "flags"}
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            names.add(node.args[0].value)
        # NAME_ENV = "STUDIO_...", or a tuple of names.
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            names |= {
                part.value
                for part in ast.walk(node.value)
                if isinstance(part, ast.Constant) and part.value in SETTINGS
            }
    return names


def test_a_service_reads_only_settings_that_list_it() -> None:
    """Otherwise a bad value would go unnoticed at that service's start."""
    seen: set[str] = set()
    for service, folder in FOLDERS.items():
        for path in (ROOT / folder).rglob("*.py"):
            for name in _names_read(path):
                assert name in SETTINGS, f"{path.name} reads {name}, which is not defined"
                assert service in SETTINGS[name].services, f"{name} does not list {service}"
                seen.add(name)
    for path in (ROOT / "shared_runtime").glob("*.py"):
        if path.name != "settings_catalog.py":
            seen |= _names_read(path)
    # And nothing stays in the list of a Python service that no Python code reads.
    python = {n for n, s in SETTINGS.items() if set(s.services) & set(FOLDERS)}
    assert python - seen - {"ENVIRONMENT", "AGENT_SERVICE_KEY_FILE"} == set()


def test_the_definitions_make_sense() -> None:
    assert len(SETTINGS) > 200
    for name, setting in SETTINGS.items():
        assert re.fullmatch(r"[A-Z][A-Z0-9_]+", name)
        assert setting.about and setting.services and set(setting.services) <= set(SERVICES), name
        assert re.fullmatch(r"\d+\.\d+\.\d+", setting.since), name
        assert bool(setting.choices) == (setting.kind == "choice"), name
        assert bool(setting.pattern) == bool(setting.expected), name
        assert check_value(name, setting.default) is None, f"{name}: its own default is refused"
        assert name not in RETIRED
        if setting.kind == "bool":
            assert setting.default in {"on", "off", ""}, name
        # A name that says what it holds must be marked, or its value would be shown.
        if re.search(r"(PASSWORD|_SECRET|_TOKEN|API_KEYS?|ADMIN_KEY|HMAC_KEY|SECRET_KEY)$", name):
            assert setting.secret, name


def test_the_defaults_that_the_code_also_knows_are_the_same() -> None:
    from orchestrator.studio.providers.gemini import DEFAULT_MODELS, MODEL_ENV
    from orchestrator.studio_backup import DEFAULT_FOLDER

    for kind, name in MODEL_ENV.items():
        assert SETTINGS[name].default == DEFAULT_MODELS[kind]
    assert DEFAULT_FOLDER in SETTINGS["STUDIO_BACKUP_DIR"].default_note


def _compose() -> dict[str, str]:
    return {p.name: p.read_text("utf-8") for p in (ROOT / "deploy").glob("docker-compose*.yaml")}


def test_the_compose_files_name_only_known_settings() -> None:
    for file, text in _compose().items():
        for name in set(re.findall(r"\$\{([A-Z0-9_]+)", text)):
            assert is_known(name), f"{file} passes on {name}, which is not defined"
        for service, spec in yaml.safe_load(text)["services"].items():
            label = CONSOLE if service == "mission-control" else service
            if label not in {*FOLDERS, CONSOLE}:
                continue
            for name, value in (spec.get("environment") or {}).items():
                assert is_known(name), f"{file}: {service} gets {name}, which nobody reads"
                if name in SETTINGS:
                    assert label in SETTINGS[name].services, f"{file}: {service} gets {name}"
                    fixed = re.sub(r"^\$\{[A-Z0-9_]+:-([^}$]*)\}$", r"\1", str(value))
                    if "$" not in fixed:
                        assert check_value(name, fixed) is None, f"{file}: {name}={fixed}"


def test_every_service_hears_where_it_runs_and_how_strict_it_is() -> None:
    files = {name: yaml.safe_load(text)["services"] for name, text in _compose().items()}
    for service in (*FOLDERS, "mission-control"):
        base = files["docker-compose.yaml"][service]["environment"]
        assert base["ENVIRONMENT"] == "${ENVIRONMENT:-development}"
        assert base["STUDIO_STRICT_SETTINGS"] == "${STUDIO_STRICT_SETTINGS:-}"
        for name in ("staging", "production"):
            overlay = files[f"docker-compose.{name.removesuffix('uction')}.yaml"][service]
            assert overlay["environment"]["ENVIRONMENT"] == name
    for overlay in ("staging", "prod"):
        console = files[f"docker-compose.{overlay}.yaml"]["mission-control"]["environment"]
        assert console["OPERATOR_SESSION_BYPASS"] == "false"


def _example() -> dict[str, tuple[bool, str]]:
    text = (ROOT / ".env.example").read_text("utf-8")
    lines = re.findall(r"^(# )?([A-Z][A-Z0-9_]+)=(.*)$", text, re.MULTILINE)
    return {name: (not comment, value) for comment, name, value in lines}


def test_the_example_file_agrees_with_the_definitions() -> None:
    passed = set(re.findall(r"\$\{([A-Z0-9_]+)", "".join(_compose().values())))
    # COMPOSE_PROFILES is read by Compose itself.
    addresses = {"COMPOSE_PROFILES", "REDIS_URL", "POSTGRES_URL", "MIGRATION_POSTGRES_URL"}
    for name, (active, value) in _example().items():
        assert is_known(name), f".env.example has {name}, which nobody reads"
        if name not in SETTINGS:
            continue
        assert check_value(name, value) is None, f"{name}={value}"
        # An active line that Compose does not pass on would look as if it did something.
        assert not active or name in passed | addresses, name


def test_retired_settings_are_gone_everywhere() -> None:
    texts = [*_compose().values(), (ROOT / ".env.example").read_text("utf-8")]
    texts += [path.read_text("utf-8") for path in _files() if path.name != "settings_catalog.py"]
    for name in RETIRED:
        assert not any(re.search(rf"\b{name}\b", text) for text in texts), name


def test_the_console_and_the_desktop_app_read_only_defined_settings() -> None:
    # Set by Node.js, the tools and Windows (LOCALAPPDATA), not by a person.
    own = {"NODE_ENV", "VITEST", "NEXT_RUNTIME", "LOCALAPPDATA"}
    for folder, label in (("app", CONSOLE), ("electron", DESKTOP)):
        for path in (CONSOLE_ROOT / folder).rglob("*.ts*"):
            if ".test." in path.name or "test" in path.parts:
                continue
            for name in re.findall(r"process\.env\.([A-Z][A-Z0-9_]+)", path.read_text("utf-8")):
                if name not in own:
                    assert name in SETTINGS and label in SETTINGS[name].services, (path.name, name)


def test_the_reference_and_the_consoles_copy_are_up_to_date() -> None:
    script = ROOT / "scripts" / "generate_settings_docs.py"
    done = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
    copy = json.loads((CONSOLE_ROOT / "app/lib/settings-catalog.json").read_text("utf-8"))
    assert set(copy["settings"]) == set(SETTINGS)


def test_the_render_workers_image_has_what_it_imports() -> None:
    """It gets single files of shared_runtime, not the folder."""
    dockerfile = (ROOT / "services/render-worker/Dockerfile").read_text("utf-8")
    copied = set(re.findall(r"shared_runtime/(\w+)\.py", dockerfile))
    part = re.compile(r"^from (?:shared_runtime)?\.(\w+) import", re.MULTILINE)
    whole = re.compile(r"^from (?:shared_runtime|\.) import (.+)$", re.MULTILINE)

    def imported(texts: list[str]) -> set[str]:
        text = "\n".join(texts)
        names = [name.split()[0] for line in whole.findall(text) for name in line.split(",")]
        return {*part.findall(text), *names}

    worker = (ROOT / "services/render-worker/render_worker").glob("*.py")
    own = {path.stem for path in worker}
    texts = [path.read_text("utf-8") for path in (ROOT / "services/render-worker").rglob("*.py")]
    needed: set[str] = set()
    todo = imported(texts) - own
    while todo:
        needed |= todo
        files = [ROOT / f"shared_runtime/{name}.py" for name in todo]
        todo = imported([path.read_text("utf-8") for path in files]) - needed
    assert copied == needed


@pytest.mark.parametrize("switch", flags.SWITCHES, ids=lambda s: s.name)
def test_no_switch_outlives_its_end_date(switch: flags.Switch) -> None:
    """Fails on purpose when a switch is due: decide, then remove it."""
    from datetime import UTC, datetime

    assert switch not in flags.expired(datetime.now(UTC).date()), (
        f"{switch.name} should have gone on {switch.ends}: keep what it switches or drop it, "
        f"then remove the switch ({switch.owner})"
    )
    setting = SETTINGS[switch.name]
    assert setting.kind == "bool" and setting.default in {"on", "off"}
    assert switch.owner and switch.purpose


def test_every_service_has_a_reader() -> None:
    assert {s for setting in SETTINGS.values() for s in setting.services} == {
        *FOLDERS,
        CONSOLE,
        DESKTOP,
        COMPOSE,
        TOOLS,
    }
