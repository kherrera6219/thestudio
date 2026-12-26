"""Which part of the code may use which.

- ``shared_runtime`` is below everything: it imports no service.
- A service never imports another service. They talk over HTTP.
- Inside the orchestrator each layer uses only itself and the layers below it, also in an
  import inside a function.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {
    "api_gateway": ROOT / "services" / "api-gateway" / "api_gateway",
    "dashboard": ROOT / "services" / "dashboard" / "dashboard",
    "orchestrator": ROOT / "services" / "orchestrator" / "orchestrator",
    "protocol_bus": ROOT / "services" / "protocol-bus-mcp" / "protocol_bus",
    "render_worker": ROOT / "services" / "render-worker" / "render_worker",
}

# The orchestrator, from the bottom up. A module belongs to the first line that names it; a
# new module that fits none of them fails the test until it gets a place.
LAYERS = [
    (
        "base",  # settings, words and rules, text models, tools; no database
        r"studio(\..*)?|agent_\w+|llm_\w+(\..*)?|protocol(_bus_\w+)?|settings|boot|models|tracing"
        r"|data_plane_metrics|orchestrator_metrics|http_outcomes|own_calls|job_fence|job_stop"
        r"|sample_mode|prompt_registry|work_pools|alerts|__init__",
    ),
    (
        "storage",  # rows in the database, files in the object store
        r"storage(_\w+)?|database_access|database_probe|migrations|object_store|idempotency"
        r"|studio_files|auth",
    ),
    (
        "studio",  # what the studio does: it makes films, keeps itself running, makes backups
        r"studio_\w+|render_client|spend_settling|job_keeper|backup_\w+|database_setup|runtime"
        r"|readiness|heartbeat_service|system_maintenance",
    ),
    ("routes", r"routes(\..*)?"),
    ("main", r"main"),
]


def _modules(root: Path) -> dict[str, Path]:
    found = {}
    for path in root.rglob("*.py"):
        parts = path.relative_to(root).with_suffix("").parts
        found[".".join(parts[:-1] if len(parts) > 1 and parts[-1] == "__init__" else parts)] = path
    return found


def imports(name: str, source: str, modules: set[str], *, package: bool = False) -> set[str]:
    """The modules of the same service that a module imports, anywhere in its text."""
    here = [] if name == "__init__" else name.split(".")
    if here and not package:
        here = here[:-1]
    used = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ImportFrom) or not node.level:
            continue
        base = here[: len(here) - (node.level - 1)] + (node.module or "").split(".")
        base = [part for part in base if part]
        for alias in node.names:
            whole = ".".join([*base, alias.name])
            used.add(whole if whole in modules else ".".join(base) or "__init__")
    return used


def outside(source: str) -> set[str]:
    """The packages that a module imports by their full name."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and not node.level:
            names.add((node.module or "").split(".")[0])
    return names


def layer_of(name: str) -> int:
    for number, (_layer, pattern) in enumerate(LAYERS):
        if re.fullmatch(pattern, name):
            return number
    raise AssertionError(f"orchestrator.{name} has no layer: give it a place in LAYERS")


def upward(name: str, used: set[str]) -> list[str]:
    mine = layer_of(name)
    return [
        f"{name} ({LAYERS[mine][0]}) uses {other} ({LAYERS[layer_of(other)][0]})"
        for other in sorted(used)
        if layer_of(other) > mine
    ]


@pytest.mark.parametrize("service", sorted(SERVICES))
def test_a_service_imports_no_other_service(service: str) -> None:
    modules = _modules(SERVICES[service])
    assert modules
    for path in modules.values():
        used = outside(path.read_text(encoding="utf-8")) & set(SERVICES)
        # Its own modules are imported with a dot, so that the test below sees them.
        assert not used, f"{path.relative_to(ROOT)} imports {sorted(used)}"


def test_shared_code_imports_no_service() -> None:
    for path in (ROOT / "shared_runtime").rglob("*.py"):
        used = outside(path.read_text(encoding="utf-8")) & set(SERVICES)
        assert not used, f"{path.relative_to(ROOT)} imports {sorted(used)}"


def test_the_orchestrator_keeps_its_layers() -> None:
    files = _modules(SERVICES["orchestrator"])
    wrong = []
    for name, path in sorted(files.items()):
        text = path.read_text(encoding="utf-8")
        used = imports(name, text, set(files), package=path.name == "__init__.py")
        wrong += upward(name, used)
    assert wrong == []


def test_an_import_of_a_higher_layer_is_seen() -> None:
    modules = {"storage", "studio_takes", "main", "routes.probes", "studio.brief"}
    text = "from . import studio_takes\ndef f():\n    from .main import app\n"
    assert upward("storage", imports("storage", text, modules)) == [
        "storage (storage) uses main (main)",
        "storage (storage) uses studio_takes (studio)",
    ]
    text = "from .. import main, storage\nfrom ..studio.brief import x\n"
    assert upward("routes.probes", imports("routes.probes", text, modules)) == [
        "routes.probes (routes) uses main (main)"
    ]
    assert outside("import orchestrator.main\nfrom api_gateway import x") == {
        "orchestrator",
        "api_gateway",
    }
    with pytest.raises(AssertionError, match="has no layer"):
        layer_of("something_new")
