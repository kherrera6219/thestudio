"""The check on long source files, on made-up files and on the real ones."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "check_file_sizes", ROOT / "scripts" / "check_file_sizes.py"
)
assert spec is not None and spec.loader is not None
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_a_long_file_needs_a_reason() -> None:
    sizes = {"a.py": 600, "b.ts": 601}
    (problem,) = check.problems(sizes, {})
    assert problem.startswith("b.ts has 601 lines")
    assert check.problems(sizes, {"b.ts": "a table"}) == []
    assert "no reason" in check.problems(sizes, {"b.ts": " "})[0]


def test_a_reason_that_is_not_needed_any_more_goes() -> None:
    reasons = {"a.py": "a table", "gone.css": "being split"}
    assert [p.split(": ")[1] for p in check.problems({"a.py": 600}, reasons)] == [
        "a.py is short or gone; take it off the list",
        "gone.css is short or gone; take it off the list",
    ]


def test_the_files_here_pass_and_all_kinds_are_read() -> None:
    sizes = check.read_sizes(ROOT)
    assert check.problems(sizes, check.read_reasons(ROOT)) == []
    assert {Path(name).suffix for name in sizes} >= {".py", ".ts", ".tsx", ".css"}
    assert not any("test" in Path(name).parts or ".test." in name for name in sizes)
