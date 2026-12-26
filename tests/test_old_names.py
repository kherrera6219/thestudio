"""Names of the old project (theFactory) that may still stand in the code.

theStudio grew out of a tool that wrote software. Its code is gone. Some of its names stay
because they hold a person's data or because a saved file, a stored setting or a running
program knows them: a new name would lose the data. Each one stands here with its reason.
A name that is not on the list fails the test, so none comes back by accident.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

OLD = re.compile(
    r"[\w.-]*(?:mission|factory|hgr|logic_?node|langgraph|(?<![a-z])(?:ulr|rir)(?![a-z]))[\w.-]*",
    re.IGNORECASE,
)

# Words that only look like an old name, and the name of the console (Mission Control).
NOT_OLD = re.compile(
    r"(?:[\w.-]*(?:permission|submission|emission|default_?factory|client_?factory))[\w.-]*"
    r"|[\w.-]*mission[-_ ]?control[\w.-]*",
    re.IGNORECASE,
)

APPROVED = {
    # The database and the stores
    r"missions?_id|(?:active|normalized)_mission_ids(?:_json)?|mission_id_raw": (
        "columns of the database, and fields of the API that show them"
    ),
    r"mission_(?:audit_reports|state_events)": "tables of the database; empty, dropped later",
    r"ulr|ulr_": "the database",
    r"missions\.(?:state|intake)": "streams in Redis",
    r"logicnode_id": "a field of the messages on the Protocol Bus",
    r"mission-audit-artifacts|factory-object-store": "the bucket and its account",
    # Settings that stand in an installed settings file
    r"MISSION_OUTPUT_(?:HOST_)?ROOT|MISSION_API_BASE_URL": "settings",
    r"FACTORY_(?:IMAGE_REGISTRY|IMAGE_TAG|POSTGRES_CERTS|REDIS_CERTS|STACK)": "settings",
    r"FACTORY_DATA_ROOT|DB_NAME_LOGICNODE_REGISTRY|MISSION_CONSUMER_(?:GROUP|NAME)": (
        "settings that are gone; the app still takes them out of old files"
    ),
    # Folders, networks and files on the computer
    r"[\w.-]*hgr-(?:network|app|monitoring)": "Docker networks",
    r"\.thefactory|thefactory-secrets|factory-secrets": "folders with saved keys",
    r"[\w.-]*factory\.log": "the log file of the desktop app",
    r"ulr_\d+_\d+": "example names of database copies",
    r"(?:electron/)?factory-stack": "the module of the desktop app that starts the stack",
    # What other programs read
    r"factory_(?:auth_failures|llm)_\w*": "metrics with a history in Prometheus",
    r"FACTORY-(?:[A-Z]+-\d+)?|FactoryError|_factory_error_handler|FACTORY": (
        "error codes that support notes and saved reports show"
    ),
    r"mission_error_samples": "a field of older reliability reports",
    # Prose that names the old project itself
    r"theFactory|MISSION_FLOW_V2|LangGraph": "text about where something comes from",
}

# The console and the desktop app keep more of them; these are names inside the code, and the
# keys under which an installed app has saved something.
APPROVED_IN_THE_APP = {
    r"\w*[Ff]actory(?:Stack|Backups|Remove|Keep|Data|Docker|Wsl|Prereq|Refresh|Recheck|Start|Open"
    r"|Hint|Enable|Health|ErrorPayload|DeleteAllBut|UserPayload)\w*": (
        "names in the desktop app, its installer and the console's error reader"
    ),
    r"FACTORY_(?:AUTOSTART_NAME|DOCKER_URL|RUN_KEY|STARTUP_APPROVED_KEY)|factory_confirmed": (
        "names in the installer"
    ),
    r"factory\.1": "the older half of the log file",
    r"hgr-tour-seen-v1|hgr\.tour\.dismissed": "keys in the browser's store",
    r"(?:ulr_)(?:before|failed)_update_": "copies of the database that an update makes",
    r"(?:\w*[Mm]ission(?:Id|Api|ApiBase|ApiUrl|State|StateStreamUrl|VaultContext|Output))": (
        "names in the console for the gateway's address, its stream and the output folder"
    ),
    r"mission\.state|MISSION_|unknown-mission|LogicNode": "events that an old stream still holds",
    r"alert-mission-links": "a style class",
    r"st(?:art|op)Factory": "the two buttons of the tray menu",
    r"[Mm]issions?|factory": "words in comments and styles of the console",
}

PLACES = (
    "services",
    "shared_runtime",
    "scripts",
    "schemas",
    "protocol",
    "deploy",
    "apps",
    ".github",
    ".env.example",
    ".env.enterprise.example",
    "Makefile",
    "conftest.py",
    "pyproject.toml",
    "start_app.bat",
    "stop_app.bat",
)
# A migration never changes once it is out. Tests show old data on purpose. The lock file
# and the generated files repeat names from elsewhere.
SKIPPED = re.compile(
    r"/migrations/|(?:^|/)tests?/|/e2e/|\.test\.|package-lock\.json$|\.gen\.ts$|openapi|"
    r"settings-catalog\.json$"
)


def _files() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", *PLACES], cwd=ROOT, capture_output=True, check=True
    )
    names = listed.stdout.decode("utf-8").split("\0")
    return [name for name in names if name and not SKIPPED.search(name)]


def _approved(word: str, in_the_app: bool) -> bool:
    lists = [APPROVED, APPROVED_IN_THE_APP] if in_the_app else [APPROVED]
    parts = re.split(r"[.](?=[A-Za-z_])", word)
    return any(
        re.fullmatch(pattern, text)
        for names in lists
        for pattern in names
        for text in (word.strip(".-"), word, "." + parts[-1], *(p.strip(".-") for p in parts))
    )


def old_names(text: str, *, in_the_app: bool = False) -> set[str]:
    """The old names in a text that are not on the list."""
    return {
        found[0]
        for found in OLD.finditer(text)
        if not NOT_OLD.fullmatch(found[0]) and not _approved(found[0], in_the_app)
    }


def test_no_old_name_that_is_not_on_the_list() -> None:
    found = {}
    for name in _files():
        path = ROOT / name
        if not path.is_file():  # deleted, not committed yet
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        # "Mission Control" is the name of the console.
        text = re.sub(r"mission[ \n#/*]+control", "", text, flags=re.IGNORECASE)
        names = old_names(name + "\n" + text, in_the_app=name.startswith("apps/"))
        if names:
            found[name] = sorted(names)

    assert found == {}, (
        "These names come from the old project. Give them a new name; or, if one holds a "
        f"person's data, add it to the list in {Path(__file__).name} with the reason."
    )


@pytest.mark.parametrize(
    "text", ["MissionRecord", "put_logicnode", "import langgraph", "hgr-key", "the factory"]
)
def test_an_old_name_is_found(text: str) -> None:
    assert old_names(text)


@pytest.mark.parametrize(
    "text",
    ["default_factory=list", "permission", "mission_id", "record.mission_id", "a submission"],
)
def test_an_approved_name_passes(text: str) -> None:
    assert old_names(text) == set()
