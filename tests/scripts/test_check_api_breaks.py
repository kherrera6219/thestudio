"""CI stops a change that breaks programs that use the API, unless it was made on purpose."""

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "check_api_breaks", ROOT / "scripts" / "check_api_breaks.py"
)
assert spec is not None and spec.loader is not None
api_breaks = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = api_breaks
spec.loader.exec_module(api_breaks)

PUBLISHED = json.loads((ROOT / api_breaks.SPEC).read_text(encoding="utf-8"))
FILM = "/v1/productions/{production_id}"


def _breaks(change) -> list[str]:
    after = copy.deepcopy(PUBLISHED)
    change(after)
    return api_breaks.Comparison(PUBLISHED, after).breaks()


def _model(after, name):
    return after["components"]["schemas"][name]


def _drop(where, *names):
    for name in names:
        del where[name]


def _body(after, path, method="post"):
    schema = after["paths"][path][method]["requestBody"]["content"]["application/json"]["schema"]
    return _model(after, schema["$ref"].rsplit("/", 1)[-1])


@pytest.mark.parametrize(
    ("change", "line"),
    [
        (lambda a: _drop(a["paths"], FILM + "/masters"), "/masters: the operation is gone"),
        (
            lambda a: _drop(_model(a, "Production")["properties"], "cost_cap_usd"),
            "answer 200.cost_cap_usd is gone",
        ),
        (
            lambda a: _model(a, "ProductionDetail")["required"].remove("scenes"),
            "answer 200.scenes may be missing now",
        ),
        (
            lambda a: _model(a, "Shot")["properties"].update(description={"type": "integer"}),
            "answer 200.scenes[].shots[].description can be integer now",
        ),
        (
            lambda a: _model(a, "Shot")["properties"].update(
                description={"anyOf": [{"type": "string"}, {"type": "null"}]}
            ),
            "answer 200.scenes[].shots[].description can be null now",
        ),
        (
            lambda a: _model(a, "Shot")["properties"].update(description={}),
            "answer 200.scenes[].shots[].description can be anything now",
        ),
        (
            lambda a: _drop(_body(a, "/v1/productions")["properties"], "title"),
            "POST /v1/productions: body.title is gone",
        ),
        (
            lambda a: _body(a, "/v1/productions").update(required=["title", "owner"]),
            "POST /v1/productions: body.owner must be given now",
        ),
        (
            lambda a: _body(a, "/v1/productions")["properties"]["title"].update(maxLength=3),
            "POST /v1/productions: body.title has a stricter maxLength now: 3",
        ),
        (
            lambda a: _body(a, FILM + "/review")["properties"].update(
                decision={"type": "string", "enum": ["approve"]}
            ),
            "body.decision takes only some values now",
        ),
        (
            lambda a: a["paths"]["/v1/productions"]["get"]["parameters"].append(
                {"in": "query", "name": "owner", "required": True, "schema": {"type": "string"}}
            ),
            "GET /v1/productions: query parameter owner is new and must be given",
        ),
        (
            lambda a: a["paths"]["/v1/productions"]["get"]["parameters"].clear(),
            "GET /v1/productions: query parameter cursor is gone",
        ),
        (
            lambda a: a["paths"][FILM + "/export"]["get"]["responses"]["200"].update(
                content={"application/json": {}}
            ),
            "answer 200 is no longer application/zip",
        ),
        (
            lambda a: a["paths"]["/health"]["get"].update(security=[{"key": []}]),
            "GET /health: it needs a key now",
        ),
    ],
)
def test_a_deliberate_break_is_named(change, line) -> None:
    assert any(line in found for found in _breaks(change)), _breaks(change)


def test_what_a_caller_may_send_can_only_grow() -> None:
    def breaks(old: dict, new: dict) -> list[str]:
        return api_breaks.Comparison({}, {})._fits(old, new, "x", True)

    two, three = {"enum": ["a", "b"]}, {"enum": ["a", "b", "c"]}
    assert breaks(two, three) == []
    assert breaks(three, two) == ["x no longer takes c"]
    text, nullable = {"type": "string"}, {"anyOf": [{"type": "string"}, {"type": "null"}]}
    assert breaks(text, nullable) == []
    assert breaks(nullable, text) == ["x can no longer be null"]
    assert breaks({"type": "integer"}, {"type": "number"}) == []
    assert breaks({"type": "number"}, {"type": "integer"}) == ["x can no longer be number"]
    assert breaks({}, text) == ["x can no longer be anything"]


def test_additions_are_not_breaks() -> None:
    def grow(after) -> None:
        after["paths"]["/v1/new"] = after["paths"]["/v1/productions"]
        shot = _model(after, "Shot")
        shot["properties"]["mood"] = {"type": "string"}
        shot["required"].append("mood")
        _body(after, "/v1/productions")["properties"]["mood"] = {"type": "string"}
        _model(after, "MaintenanceJob")["properties"]["kind"]["enum"].append("check")
        _model(after, "ProductionDetail")["properties"]["cost_cap_usd"] = {"type": "number"}
        after["paths"]["/v1/productions"]["get"]["parameters"].append(
            {"in": "query", "name": "mood", "schema": {"type": "string"}}
        )

    assert _breaks(grow) == []


def _git(folder: Path, *args: str) -> None:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *who, *args], cwd=folder, check=True, capture_output=True)


def _publish(folder: Path, spec: dict, accepted: list | None = None) -> None:
    (folder / api_breaks.SPEC).write_text(json.dumps(spec), encoding="utf-8")
    (folder / api_breaks.ACCEPTED).write_text(json.dumps(accepted or []), encoding="utf-8")


def test_a_break_against_the_base_branch_fails_until_it_is_decided(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(api_breaks, "ROOT", tmp_path)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / api_breaks.SPEC).parent.mkdir(parents=True)
    _git(tmp_path, "init", "-b", "main")
    _publish(tmp_path, PUBLISHED)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "before")
    _git(tmp_path, "checkout", "-b", "work")
    check = ["--base", "main"]
    assert api_breaks.main(check) == 0

    broken = copy.deepcopy(PUBLISHED)
    del broken["paths"]["/v1/audit/verify"]
    _publish(tmp_path, broken)
    assert api_breaks.main(check) == 1
    line = "GET /v1/audit/verify: the operation is gone"
    assert f"BREAK    {line}" in capsys.readouterr().out

    # Without a reason it is not decided.
    _publish(tmp_path, broken, [{"break": line, "reason": ""}])
    assert api_breaks.main(check) == 1
    entry = {"break": line, "reason": "Nothing used it since 1.0.", "date": "2026-12-26"}
    _publish(tmp_path, broken, [entry])
    assert api_breaks.main(check) == 0
    assert f"accepted {line}" in capsys.readouterr().out

    # The entry was for that change only: a later one needs its own.
    assert api_breaks.undecided([line], [entry], [entry]) == [line]

    # A push has no base branch, and a new branch no commit before: the last commit counts then.
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "after")
    assert api_breaks.main(["--base", "0" * 40]) == 0


def test_the_accepted_breaks_have_a_reason_and_a_date() -> None:
    for entry in json.loads((ROOT / api_breaks.ACCEPTED).read_text(encoding="utf-8")):
        assert set(entry) == {"break", "reason", "date"}, entry
        assert api_breaks.undecided([entry["break"]], [entry], []) == [], entry
