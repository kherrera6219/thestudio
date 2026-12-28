"""Validate the local `.env` before starting the stack.

Beyond the original `CHANGE_ME` check, this catches the class of `.env` mistake
that silently corrupts a value rather than failing loudly.

**Inline comments are not supported.** Docker Compose's `env_file` parser treats
everything after `=` as the value, so:

    ENVIRONMENT=development# Dev bypass - removes the admin key gate

sets `ENVIRONMENT` to the whole string `"development# Dev bypass - removes the
admin key gate"`, not `"development"`. Nothing errors. Every
`ENVIRONMENT == "development"` branch silently stops matching, and the only
symptom is behaviour that quietly differs from what the file appears to say.

That exact line shipped in a working `.env` and was found only by reading the
resolved value out of a running container (2026-08-03). This check makes it fail
at `make up` instead.

**A password that is missing gets a public default** from the compose file. With `--fill`
(`make up` and `start_app.bat` use it) each missing service password is added to the `.env`
with a random value. An existing database takes over a new password at its next start
(`deploy/postgres/owner-password.sh`). In staging and production a missing or well-known password
is an error.

**A value a service can't use, or a name nobody reads,** is told with what is used instead
(``shared_runtime/settings_catalog.py`` has every setting). In staging and production, and with
``STUDIO_STRICT_SETTINGS=on``, such a value is an error.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared_runtime import config, environments, known_secrets
from shared_runtime.settings_catalog import RETIRED, SETTINGS

# Passwords between the services. The compose file has a public default for each.
_SERVICE_SETTINGS = (
    "REDIS_PASSWORD",
    "POSTGRES_PASSWORD",
    "POSTGRES_APP_PASSWORD",
    "OBJECT_STORAGE_SECRET_KEY",
    "RENDER_WORKER_API_KEY",
)

# Value types where a "#" is legitimate rather than a stray comment — secrets
# and URLs can legally contain one.
_HASH_ALLOWED_SUFFIXES = (
    "_KEY",
    "_SECRET",
    "_PASSWORD",
    "_TOKEN",
    "_DSN",
    "_URL",
    "_URI",
)

# Keys whose value must be a single bare token, because code compares them by
# equality. A stray comment or space silently breaks the match.
_SINGLE_TOKEN_KEYS = {
    "ENVIRONMENT",
    "LLM_PROVIDER",
    "AUTH_MODE",
    "GATEWAY_AUTH_MODE",
}

_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def _assignments(text: str):
    """Yield ``(lineno, key, value)`` for each assignment line."""
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _ASSIGNMENT.match(line)
        if match:
            yield lineno, match.group(1), match.group(2)


def _inline_comment_errors(path: Path, text: str) -> list[str]:
    errors: list[str] = []
    for lineno, key, value in _assignments(text):
        if "#" not in value or key.endswith(_HASH_ALLOWED_SUFFIXES):
            continue
        errors.append(
            f"{path.name}:{lineno}: {key} contains '#' in its value — .env has no "
            f"inline-comment support, so the comment becomes part of the value.\n"
            f"      fix: move the comment to its own line above."
        )
    return errors


def _single_token_errors(path: Path, text: str) -> list[str]:
    errors: list[str] = []
    for lineno, key, value in _assignments(text):
        if key not in _SINGLE_TOKEN_KEYS:
            continue
        stripped = value.strip().strip("\"'")
        if stripped and " " in stripped:
            errors.append(
                f"{path.name}:{lineno}: {key} must be a single bare token; code "
                f"compares it by equality.\n      got: {key}={value[:70]}"
            )
    return errors


def _legacy_auth_mode_warnings(path: Path, text: str) -> list[str]:
    keys = {key for _, key, _ in _assignments(text)}
    if "GATEWAY_AUTH_MODE" in keys:
        return [f"{path.name}: GATEWAY_AUTH_MODE is not read by the gateway; use AUTH_MODE."]
    return []


def _unset_names(text: str) -> list[str]:
    """The names, never the values: what this script finds goes to the screen and to logs."""
    values = {key: value for _, key, value in _assignments(text)}
    return [n for n in _SERVICE_SETTINGS if not values.get(n) and not os.environ.get(n)]


def _weak_settings(path: Path, text: str) -> tuple[list[str], list[str]]:
    """Missing or well-known passwords: errors in staging and production, warnings elsewhere."""
    values = {key: value.strip().strip("\"'") for _, key, value in _assignments(text)}
    names = [f"{name} is not set" for name in _unset_names(text)]
    names += [
        f"{key} is a well-known password"
        for key, value in values.items()
        if key.endswith(("_KEY", "_KEYS", "_PASSWORD", "_SECRET")) and known_secrets.is_known(value)
    ]
    found = [f"{path.name}: {name} (openssl rand -hex 32 makes one)" for name in names]
    strict = environments.is_strict(values.get("ENVIRONMENT", ""))
    return (found, []) if strict else ([], found)


def _setting_problems(path: Path, text: str) -> tuple[list[str], list[str]]:
    """Values a service can't use, and names nobody reads. Compose passes on only the names
    it knows, so a typing mistake in a name is seen here or nowhere."""
    values = {key: value.strip().strip("\"'") for _, key, value in _assignments(text)}
    bad = [
        f"{path.name}: {problem}"
        for key, value in values.items()
        if key in SETTINGS and (problem := config.check_value(key, value))
    ]
    names = [
        f"{path.name}: {problem}"
        for key in values
        if key not in RETIRED and (problem := config.unknown_name(key))
    ]
    if retired := sorted(set(values) & set(RETIRED)):
        names.append(f"{path.name}: nothing reads these any more: {', '.join(retired)}")
    switch = config.check_value(config.STRICT_SWITCH, values.get(config.STRICT_SWITCH, ""))
    strict = environments.is_strict(values.get("ENVIRONMENT", "")) or (
        switch is None
        and values.get(config.STRICT_SWITCH, "").lower() in {"1", "true", "yes", "on"}
    )
    return (bad, names) if strict else ([], bad + names)


def _fill_missing(path: Path) -> list[str]:
    """Give each missing service password a random value in the file; return their names."""
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    names = _unset_names(text)
    if not names:
        return []
    # An empty setting may stay where it is: the last one in the file counts.
    lines = [f"{name}={secrets.token_hex(32)}" for name in names]
    added = "\n".join(["# Added by scripts/check_env.py --fill", *lines, ""])
    partial = path.with_name(f"{path.name}.partial")
    partial.write_text(
        f"{text}{'' if not text or text.endswith(chr(10)) else chr(10)}{added}",
        encoding="utf-8",
        errors="surrogateescape",
    )
    partial.chmod(path.stat().st_mode & 0o777)
    partial.replace(path)
    return names


def _env_files(repo_root: Path) -> list[Path]:
    candidates = [repo_root / ".env", repo_root / "deploy" / ".env", Path(".env")]
    resolved: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        if path.exists() and path.resolve() not in seen:
            seen.add(path.resolve())
            resolved.append(path)
    return resolved


def check_env(*, fill: bool = False) -> int:
    """Return 0 when the environment is usable, 1 otherwise."""
    repo_root = Path(__file__).resolve().parent.parent
    paths = _env_files(repo_root)

    if not paths:
        print("WARNING: No .env file found in repo root or deploy/. Proceeding with defaults.")
        return 0

    errors: list[str] = []
    warnings: list[str] = []
    for path in paths:
        if fill and (added := _fill_missing(path)):
            print(f"{path.name}: added a random value for {', '.join(added)}")
        text = path.read_text(encoding="utf-8", errors="replace")
        if "CHANGE_ME" in text:
            errors.append(f"{path.name}: unset CHANGE_ME values")
        errors.extend(_inline_comment_errors(path, text))
        errors.extend(_single_token_errors(path, text))
        warnings.extend(_legacy_auth_mode_warnings(path, text))
        known_errors, known_warnings = _weak_settings(path, text)
        errors.extend(known_errors)
        warnings.extend(known_warnings)
        setting_errors, setting_warnings = _setting_problems(path, text)
        errors.extend(setting_errors)
        warnings.extend(setting_warnings)

    for warning in warnings:
        print(f"WARNING: {warning}")

    if errors:
        print("ERROR: .env validation failed:\n")
        for error in errors:
            print(f"  - {error}\n")
        return 1

    print(f"env OK ({', '.join(p.name for p in paths)})")
    return 0


def _check_dev_dependencies(repo_root: Path) -> list[str]:
    """Verify pinned packages in requirements-dev.txt are installed."""
    import importlib.metadata

    req_file = repo_root / "requirements-dev.txt"
    if not req_file.exists():
        return []
    missing: list[str] = []
    for raw in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        pkg = re.split(r"[=<>!~]", line, maxsplit=1)[0].strip()
        if not pkg:
            continue
        try:
            importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            missing.append(pkg)
    return missing


if __name__ == "__main__":
    if "--check-deps" in sys.argv[1:]:
        missing_pkgs = _check_dev_dependencies(Path(__file__).resolve().parent.parent)
        if missing_pkgs:
            print(f"ERROR: missing dev dependencies: {', '.join(missing_pkgs)}")
            sys.exit(1)
        print("dev dependencies OK")
    sys.exit(check_env(fill="--fill" in sys.argv[1:]))
