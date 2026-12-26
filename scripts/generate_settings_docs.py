"""Write what is made from ``shared_runtime/settings_catalog.py``.

- the tables of ``docs/SETTINGS_REFERENCE.md``, between ``<!-- settings: Group -->`` and
  ``<!-- /settings -->``;
- ``apps/mission-control/app/lib/settings-catalog.json``, the copy the console and the desktop
  app check their settings with.

    python scripts/generate_settings_docs.py            # write both
    python scripts/generate_settings_docs.py --check    # fail when one is out of date
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared_runtime.settings_catalog import (
    COMPOSE,
    CONSOLE,
    FAMILIES,
    GROUPS,
    RETIRED,
    SETTINGS,
    TOOLS,
    Setting,
)

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "docs" / "SETTINGS_REFERENCE.md"
CATALOG_JSON = ROOT / "apps" / "mission-control" / "app" / "lib" / "settings-catalog.json"
BASE_COMPOSE = ROOT / "deploy" / "docker-compose.yaml"
_BLOCK = re.compile(r"(<!-- settings: ([^>]+?) -->\n).*?(<!-- /settings -->)", re.DOTALL)
_KINDS = {"int": "whole number", "number": "number", "bool": "on or off", "json": "JSON object"}


def read_from_env(name: str) -> bool:
    """Whether a value in ``.env`` arrives: a compose file has to name the setting."""
    return any(
        re.search(rf"\$\{{{name}\b", path.read_text("utf-8"))
        for path in sorted((ROOT / "deploy").glob("docker-compose*.yaml"))
    )


def docker_default(setting: Setting) -> str | None:
    """The default the base compose file gives, when it is another one."""
    if setting.secret:
        return None
    text = BASE_COMPOSE.read_text("utf-8")
    found = re.search(
        rf"^\s+{setting.name}: \$\{{{setting.name}:-([^}}$]*)\}}$", text, re.MULTILINE
    )
    if found is None or not found[1] or _same(setting, found[1]):
        return None
    return found[1]


def _same(setting: Setting, value: str) -> bool:
    if setting.kind == "bool":
        on = {"1", "true", "yes", "on"}
        return (value in on) == (setting.default in on)
    if setting.kind in {"int", "number"}:
        return float(value) == float(setting.default)
    return value == setting.default


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _allowed(setting: Setting) -> str:
    if setting.choices:
        return ", ".join(f"`{choice}`" for choice in setting.choices)
    if setting.kind == "environment":
        return "`development`, `desktop`, `staging`, `production`"
    if setting.secret:
        return "secret"
    kind = _KINDS.get(setting.kind) or setting.expected or "text"
    least, most = setting.least, setting.most
    if least is not None and most is not None:
        return f"{kind}, {least:g} to {most:g}"
    if least is not None:
        return f"{kind}, {least:g} or more"
    return kind if most is None else f"{kind}, {most:g} or less"


def _default(setting: Setting) -> str:
    text = setting.default_note or (f"`{setting.default}`" if setting.default else "empty")
    docker = docker_default(setting)
    return f"{text} (Docker: `{docker}`)" if docker else text


def table(group: str) -> str:
    """The table of one group."""
    lines = [
        "| Setting | Value | Default | What it does | Read by | From `.env` | Since |",
        "|---|---|---|---|---|---|---|",
    ]
    for setting in SETTINGS.values():
        if setting.group != group:
            continue
        about = setting.about + (f". A bad value: {setting.if_bad}" if setting.if_bad else "")
        outside = set(setting.services) <= {TOOLS}
        arrives = "-" if outside else "yes" if read_from_env(setting.name) else "no"
        cells = (
            f"`{setting.name}`",
            _allowed(setting),
            _default(setting),
            about,
            ", ".join(setting.services),
            arrives,
            setting.since,
        )
        lines.append(f"| {' | '.join(_cell(cell) for cell in cells)} |")
    return "\n".join(lines) + "\n"


def reference(text: str) -> str:
    """The reference with every table made anew."""
    shown = [match[2] for match in _BLOCK.finditer(text)]
    if sorted(shown) != sorted(GROUPS):
        raise SystemExit(f"{REFERENCE.name} must have one block for each of: {', '.join(GROUPS)}")
    return _BLOCK.sub(lambda m: m[1] + table(m[2]) + m[3], text)


def catalog_json() -> str:
    """The definitions without their descriptions."""
    settings = {}
    for setting in SETTINGS.values():
        entry: dict[str, object] = {"kind": setting.kind, "default": setting.default}
        if setting.choices:
            entry["choices"] = setting.choices
        for key in ("least", "most"):
            if (value := getattr(setting, key)) is not None:
                entry[key] = value
        if setting.secret:
            entry["secret"] = True
        if not setting.nearest:
            entry["nearest"] = False
        if setting.pattern:
            entry["pattern"] = setting.pattern
            entry["expected"] = setting.expected
        if setting.if_bad:
            entry["ifBad"] = setting.if_bad
        if CONSOLE in setting.services:
            entry["console"] = True
        if set(setting.services) == {COMPOSE}:
            entry["composeOnly"] = True
        settings[setting.name] = entry
    data = {
        "note": "Made by scripts/generate_settings_docs.py. Do not edit.",
        "families": [family.pattern for family in FAMILIES],
        "retired": RETIRED,
        "settings": settings,
    }
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def main() -> int:
    """Write or check both files."""
    made = {REFERENCE: reference(REFERENCE.read_text("utf-8")), CATALOG_JSON: catalog_json()}
    old = [p for p, text in made.items() if not p.exists() or p.read_text("utf-8") != text]
    if "--check" in sys.argv[1:]:
        for path in old:
            print(f"{path.relative_to(ROOT)} is out of date: python scripts/{Path(__file__).name}")
        return 1 if old else 0
    for path in old:
        path.write_text(made[path], encoding="utf-8", newline="\n")
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
