"""Build and check the numbered master index of theStudio's documentation.

Every current document carries three header lines near its title::

    Document number: TS-<section>.<nn>
    Document version: <major>.<minor>
    Last updated: YYYY-MM-DD

The numbers and versions live in the documents themselves. This script reads them,
checks that numbers are unique and well formed, checks that each document's current
version has a row in ``docs/DOCUMENT_HISTORY.md``, and writes the numbered table of
contents into ``docs/DOCUMENTATION_INDEX.md`` between the generated-index markers.

Usage::

    python scripts/generate_doc_index.py          # rewrite the index
    python scripts/generate_doc_index.py --check  # fail if the index is stale or a rule is broken
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_ROOT = REPO_ROOT / "docs"
INDEX_PATH = DOCS_ROOT / "DOCUMENTATION_INDEX.md"
HISTORY_PATH = DOCS_ROOT / "DOCUMENT_HISTORY.md"

ROOT_DOCUMENTS = (
    "README.md",
    "AGENTS.md",
    "CHANGELOG.md",
    "CLA.md",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "MIGRATION.md",
    "SECURITY.md",
    "apps/mission-control/README.md",
    "deploy/c2pa/README.md",
)
SKIP_DIR_NAMES = {"archive", "evidence", "openapi", "phases"}
# Generated files carry their own date-based header and are listed separately.
GENERATED_PREFIXES = ("REPOSITORY_BUILD_MAP_",)

SECTIONS = {
    0: "Overview, status and change records",
    1: "Setup and use",
    2: "Architecture",
    3: "API and reference",
    4: "Service internals",
    5: "Operations and runbooks",
    6: "Development and quality",
    7: "Security and compliance",
    8: "Policies and legal",
}

HEADER_LINES = 15
NUMBER_RE = re.compile(r"^Document number:\s*TS-(\d+)\.(\d{2})\s*$")
VERSION_RE = re.compile(r"^Document version:\s*(\d+)\.(\d+)\s*$")
UPDATED_RE = re.compile(r"^Last updated:\s*(\d{4}-\d{2}-\d{2})\s*$")
STATUS_RE = re.compile(r"^Status:\s*(.+?)\s*$")
HISTORY_ROW_RE = re.compile(
    r"^\|\s*TS-(\d+\.\d{2})\s*\|\s*(\d+\.\d+)\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|"
)

BEGIN_MARKER = "<!-- BEGIN GENERATED INDEX: run `python scripts/generate_doc_index.py` -->"
END_MARKER = "<!-- END GENERATED INDEX -->"


@dataclass(frozen=True)
class DocumentRecord:
    """Header data read from one numbered document."""

    path: Path
    title: str
    section: int
    item: int
    version: str
    updated: str
    status: str

    @property
    def number(self) -> str:
        """Return the document number without the ``TS-`` prefix, for example ``3.04``."""
        return f"{self.section}.{self.item:02d}"


def current_documents(root: Path = REPO_ROOT) -> list[Path]:
    """Return every document that must carry a number, sorted by path."""
    paths = [root / name for name in ROOT_DOCUMENTS if (root / name).is_file()]
    docs_root = root / "docs"
    for path in docs_root.rglob("*.md"):
        relative = path.relative_to(docs_root)
        if any(part in SKIP_DIR_NAMES for part in relative.parts):
            continue
        if path.name.startswith(GENERATED_PREFIXES):
            continue
        paths.append(path)
    return sorted(paths)


def generated_documents(root: Path = REPO_ROOT) -> list[Path]:
    """Return generated documents that are listed without a number."""
    docs_root = root / "docs"
    found: list[Path] = []
    for prefix in GENERATED_PREFIXES:
        found.extend(docs_root.glob(f"{prefix}*.md"))
    return sorted(found)


def _title(lines: list[str]) -> str:
    for line in lines:
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def read_record(path: Path, root: Path = REPO_ROOT) -> tuple[DocumentRecord | None, list[str]]:
    """Read one document's header; return the record or the problems found."""
    rel = path.relative_to(root).as_posix()
    lines = path.read_text(encoding="utf-8").splitlines()[:HEADER_LINES]
    found: dict[str, re.Match[str]] = {}
    for line in lines:
        for key, pattern in (
            ("number", NUMBER_RE),
            ("version", VERSION_RE),
            ("updated", UPDATED_RE),
            ("status", STATUS_RE),
        ):
            match = pattern.match(line.rstrip())
            if match and key not in found:
                found[key] = match
    errors: list[str] = []
    title = _title(lines)
    if not title:
        errors.append(f"{rel}: no `# ` title in the first {HEADER_LINES} lines")
    labels = {
        "number": "`Document number: TS-<section>.<nn>`",
        "version": "`Document version: <major>.<minor>`",
        "updated": "`Last updated: YYYY-MM-DD`",
        "status": "`Status:`",
    }
    for key, label in labels.items():
        if key not in found:
            errors.append(f"{rel}: missing {label} in the first {HEADER_LINES} lines")
    if errors:
        return None, errors
    section = int(found["number"].group(1))
    if section not in SECTIONS:
        return None, [f"{rel}: section {section} is not one of {sorted(SECTIONS)}"]
    record = DocumentRecord(
        path=path,
        title=title,
        section=section,
        item=int(found["number"].group(2)),
        version=f"{int(found['version'].group(1))}.{int(found['version'].group(2))}",
        updated=found["updated"].group(1),
        status=found["status"].group(1),
    )
    return record, []


def read_history(path: Path = HISTORY_PATH) -> set[tuple[str, str, str]]:
    """Return the (number, version, date) rows recorded in the document history."""
    if not path.is_file():
        return set()
    rows: set[tuple[str, str, str]] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        match = HISTORY_ROW_RE.match(line)
        if match:
            rows.add((match.group(1), match.group(2), match.group(3)))
    return rows


def collect(root: Path = REPO_ROOT) -> tuple[list[DocumentRecord], list[str]]:
    """Read every numbered document and return the records and every rule broken."""
    records: list[DocumentRecord] = []
    errors: list[str] = []
    for path in current_documents(root):
        record, problems = read_record(path, root)
        errors.extend(problems)
        if record is not None:
            records.append(record)

    seen: dict[str, Path] = {}
    for record in records:
        rel = record.path.relative_to(root).as_posix()
        if record.number in seen:
            other = seen[record.number].relative_to(root).as_posix()
            errors.append(f"{rel}: TS-{record.number} is also used by {other}")
        else:
            seen[record.number] = record.path

    history = read_history(root / "docs" / "DOCUMENT_HISTORY.md")
    for record in records:
        if (record.number, record.version, record.updated) not in history:
            rel = record.path.relative_to(root).as_posix()
            errors.append(
                f"{rel}: docs/DOCUMENT_HISTORY.md has no row for TS-{record.number} "
                f"version {record.version} dated {record.updated}"
            )
    records.sort(key=lambda r: (r.section, r.item))
    return records, errors


def _link(path: Path, root: Path) -> str:
    """Return the link to ``path`` from ``docs/DOCUMENTATION_INDEX.md``."""
    return Path(os.path.relpath(path, root / "docs")).as_posix()


def render_index(records: list[DocumentRecord], root: Path = REPO_ROOT) -> str:
    """Return the generated table of contents, markers included."""
    out = [BEGIN_MARKER, ""]
    for section, name in SECTIONS.items():
        members = [r for r in records if r.section == section]
        if not members:
            continue
        out.append(f"### {section}. {name}")
        out.append("")
        out.append("| No. | Document | Version | Last updated | Status |")
        out.append("|---|---|---|---|---|")
        for record in members:
            title = record.title.replace("|", "\\|")
            link = _link(record.path, root)
            out.append(
                f"| TS-{record.number} | [{title}]({link}) | {record.version} | "
                f"{record.updated} | {record.status} |"
            )
        out.append("")
    generated = generated_documents(root)
    if generated:
        out.append("### Generated (unnumbered)")
        out.append("")
        for path in generated:
            out.append(f"- [{path.name}]({_link(path, root)})")
        out.append("")
    out.append(END_MARKER)
    return "\n".join(out)


def apply_index(text: str, block: str) -> str:
    """Replace the generated block in the index text, or raise if the markers are missing."""
    start = text.find(BEGIN_MARKER)
    end = text.find(END_MARKER)
    if start == -1 or end == -1 or end < start:
        raise ValueError("DOCUMENTATION_INDEX.md is missing the generated-index markers")
    return text[:start] + block + text[end + len(END_MARKER) :]


def check(root: Path = REPO_ROOT) -> list[str]:
    """Return every problem with the numbering, the history or the generated index."""
    records, errors = collect(root)
    index_path = root / "docs" / "DOCUMENTATION_INDEX.md"
    try:
        current = index_path.read_text(encoding="utf-8")
        expected = apply_index(current, render_index(records, root))
    except (OSError, ValueError) as exc:
        return [*errors, f"docs/DOCUMENTATION_INDEX.md: {exc}"]
    if current != expected:
        errors.append(
            "docs/DOCUMENTATION_INDEX.md: the numbered index is out of date; "
            "run `python scripts/generate_doc_index.py`"
        )
    return errors


def main(argv: list[str] | None = None) -> int:
    """Rewrite the index, or with ``--check`` report problems without writing."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail instead of rewriting")
    args = parser.parse_args(argv)

    if args.check:
        problems = check()
        for problem in problems:
            print(f" - {problem}")
        if problems:
            print("documentation index check failed")
            return 1
        print("documentation index is current")
        return 0

    records, errors = collect()
    for problem in errors:
        print(f" - {problem}")
    text = INDEX_PATH.read_text(encoding="utf-8")
    INDEX_PATH.write_text(apply_index(text, render_index(records)), encoding="utf-8")
    print(f"wrote {INDEX_PATH.relative_to(REPO_ROOT)} ({len(records)} numbered documents)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
