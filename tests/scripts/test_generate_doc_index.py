import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "generate_doc_index.py"

spec = importlib.util.spec_from_file_location("generate_doc_index", MODULE_PATH)
assert spec is not None and spec.loader is not None
doc_index = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = doc_index
spec.loader.exec_module(doc_index)

INDEX_TEXT = f"""# Index

Document number: TS-0.02
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical

{doc_index.BEGIN_MARKER}
{doc_index.END_MARKER}
"""


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _doc(title: str, number: str, version: str = "2.0", date: str = "2026-12-21") -> str:
    return (
        f"# {title}\n\nDocument number: TS-{number}\nDocument version: {version}\n"
        f"Last updated: {date}\nStatus: Canonical\n\nBody.\n"
    )


def _history(*rows: tuple[str, str, str]) -> str:
    lines = _doc("Document History", "0.03").splitlines()
    lines += ["", "| No. | Version | Date | Document | Change |", "|---|"]
    lines += [f"| TS-{n} | {v} | {d} | x | y |" for n, v, d in rows]
    return "\n".join(lines) + "\n"


def _repo(tmp_path: Path) -> Path:
    _write(tmp_path / "docs" / "DOCUMENTATION_INDEX.md", INDEX_TEXT)
    _write(tmp_path / "docs" / "ARCH.md", _doc("Architecture", "2.01"))
    _write(tmp_path / "SECURITY.md", _doc("Security", "7.01"))
    _write(tmp_path / "docs" / "evidence" / "OLD.md", "# Old\n")
    _write(tmp_path / "docs" / "REPOSITORY_BUILD_MAP_2026-12-21.md", "# Map\n")
    _write(
        tmp_path / "docs" / "DOCUMENT_HISTORY.md",
        _history(
            ("0.02", "2.0", "2026-12-21"),
            ("0.03", "2.0", "2026-12-21"),
            ("2.01", "2.0", "2026-12-21"),
            ("7.01", "2.0", "2026-12-21"),
        ),
    )
    return tmp_path


def test_generated_index_lists_numbered_documents_by_section(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    records, errors = doc_index.collect(root)

    assert errors == []
    assert [r.number for r in records] == ["0.02", "0.03", "2.01", "7.01"]
    block = doc_index.render_index(records, root)
    assert "### 2. Architecture" in block
    assert "| TS-7.01 | [Security](../SECURITY.md) | 2.0 | 2026-12-21 | Canonical |" in block
    assert "REPOSITORY_BUILD_MAP_2026-12-21.md" in block
    assert "OLD.md" not in block


def test_check_reports_a_stale_index_until_it_is_regenerated(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    assert any("out of date" in e for e in doc_index.check(root))

    index = root / "docs" / "DOCUMENTATION_INDEX.md"
    records, _ = doc_index.collect(root)
    index.write_text(
        doc_index.apply_index(index.read_text(), doc_index.render_index(records, root))
    )
    assert doc_index.check(root) == []


def test_duplicate_numbers_are_rejected(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(root / "docs" / "OTHER.md", _doc("Other", "2.01"))

    _, errors = doc_index.collect(root)

    assert any("TS-2.01 is also used by" in e for e in errors)


def test_a_new_version_needs_a_history_row(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(root / "docs" / "ARCH.md", _doc("Architecture", "2.01", "2.1", "2026-12-22"))

    _, errors = doc_index.collect(root)

    assert errors == [
        "docs/ARCH.md: docs/DOCUMENT_HISTORY.md has no row for TS-2.01 version 2.1 dated 2026-12-22"
    ]


def test_missing_or_malformed_headers_are_reported(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _write(root / "docs" / "BARE.md", "# Bare\n\nDocument version: 2026.12.21\n")
    _write(root / "docs" / "BADSECTION.md", _doc("Bad", "9.01"))

    _, errors = doc_index.collect(root)

    assert any("BARE.md: missing `Document number" in e for e in errors)
    assert any("BARE.md: missing `Document version: <major>.<minor>`" in e for e in errors)
    assert any("BADSECTION.md: section 9" in e for e in errors)


def test_apply_index_requires_markers() -> None:
    try:
        doc_index.apply_index("# Index\n", "block")
    except ValueError as exc:
        assert "markers" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_repository_documents_pass_the_check() -> None:
    assert doc_index.check(ROOT) == []


def test_the_tree_holds_only_current_documents(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "validate_documentation", ROOT / "scripts" / "validate_documentation.py"
    )
    assert spec is not None and spec.loader is not None
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)
    assert validator.validate_size() == []
    assert not (ROOT / "docs" / "archive").exists()
    for number in range(validator.MOST_FILES):
        (tmp_path / f"{number}.md").write_text("old")
    assert "delete what is no longer true" in validator.validate_size(tmp_path)[0]
