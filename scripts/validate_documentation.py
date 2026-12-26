import ast
import importlib.util
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_ROOT = REPO_ROOT / "docs"
SKIP_DIR_NAMES = {"evidence", "openapi"}
SKIP_NAME_PREFIXES = ("ADR_", "REPOSITORY_BUILD_MAP_")
MOST_FILES = 100
REQUIRED_METADATA = (
    "Document version:",
    "Last updated:",
    "Status:",
    "Audience:",
)
LINK_PATTERN = re.compile(r"(?<!\!)\[[^\]]+\]\(([^)]+)\)")


def current_source_docs() -> list[Path]:
    docs: list[Path] = []
    for path in DOCS_ROOT.rglob("*.md"):
        if any(part in SKIP_DIR_NAMES for part in path.relative_to(DOCS_ROOT).parts):
            continue
        if path.name.startswith(SKIP_NAME_PREFIXES):
            continue
        docs.append(path)
    return sorted(docs)


def markdown_files_for_link_check() -> list[Path]:
    paths = [REPO_ROOT / "README.md"]
    for path in DOCS_ROOT.rglob("*.md"):
        paths.append(path)
    return sorted(paths)


def validate_size(root: Path = DOCS_ROOT) -> list[str]:
    """Only current documents are in the tree; git history is the archive."""
    files = [path for path in root.rglob("*") if path.is_file()]
    if len(files) < MOST_FILES:
        return []
    return [
        f"docs: {len(files)} files, and fewer than {MOST_FILES} are allowed; delete what is no "
        "longer true (docs/DOCUMENTATION_STANDARDS.md, Archive Policy)"
    ]


def validate_metadata(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()[:10]
    errors: list[str] = []
    if not lines or not lines[0].startswith("# "):
        errors.append("missing top-level title")
        return errors
    for item in REQUIRED_METADATA:
        if not any(item in line for line in lines):
            errors.append(f"missing metadata field `{item}`")
    return errors


def validate_links(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    errors: list[str] = []
    for match in LINK_PATTERN.finditer(text):
        target = match.group(1).strip()
        if not target or target.startswith("#"):
            continue
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", target):
            continue
        if target.startswith("mailto:"):
            continue
        clean_target = target.split("#", 1)[0]
        resolved = (path.parent / clean_target).resolve()
        if not resolved.exists():
            errors.append(f"broken link `{target}`")
    return errors


def public_docstring_targets() -> list[Path]:
    """Return Python files covered by the Phase 12 public-docstring check."""
    targets = sorted((REPO_ROOT / "shared_runtime").glob("*.py"))
    targets.extend(
        sorted((REPO_ROOT / "services" / "orchestrator" / "orchestrator").glob("storage_*.py"))
    )
    return targets


def validate_public_docstrings(path: Path) -> list[str]:
    """Return missing public function or method docstrings for one Python file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    errors: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.name.startswith("_") and ast.get_docstring(node) is None:
                errors.append(f"missing docstring for `{node.name}`")
            continue
        if isinstance(node, ast.ClassDef):
            if node.name.startswith("_"):
                continue
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not item.name.startswith("_") and ast.get_docstring(item) is None:
                        errors.append(f"missing docstring for `{node.name}.{item.name}`")
    return errors


def validate_migration_guide() -> list[str]:
    """Return migration-guide drift errors for Phase 12."""
    path = REPO_ROOT / "MIGRATION.md"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    required_tokens = [
        "Document version:",
        "Last updated:",
        "Status: Canonical",
        "Current migration coverage",
        "`semantic-bus`",
        "`protocol-bus`",
        "python scripts/validate_documentation.py",
        "python scripts/export_openapi.py --check",
    ]
    return [f"MIGRATION.md missing `{token}`" for token in required_tokens if token not in text]


def studio_roster_ids() -> list[str]:
    """Return every role id declared in the studio roster, in roster order."""
    roster = REPO_ROOT / "services" / "orchestrator" / "orchestrator" / "studio" / "roster.py"
    text = roster.read_text(encoding="utf-8") if roster.exists() else ""
    return re.findall(r'_agent\(\s*\d+,\s*"(STUDIO-\d{2}-[A-Z-]+)"', text)


def validate_architecture_diagram_drift() -> list[str]:
    """Return architecture diagram drift errors against current runtime facts.

    The roster diagram must name every role in ``studio/roster.py``, and no diagram
    may describe the removed theFactory pipeline.
    """
    roster_ids = studio_roster_ids()
    errors: list[str] = []
    if len(roster_ids) != 38:
        errors.append(f"studio/roster.py: expected 38 roles, found {len(roster_ids)}")
    checks = {
        REPO_ROOT / "docs" / "ARCHITECTURE_DIAGRAMS.md": [
            "Last updated:",
            "render-net",
            *roster_ids,
        ],
        REPO_ROOT / "docs" / "diagrams" / "07_studio_roster.mermaid": roster_ids,
        REPO_ROOT / "docs" / "diagrams" / "02_container_architecture.mermaid": [
            "render-worker",
            "render-net",
        ],
    }
    forbidden_tokens = [
        "AGENT-0",
        "AGENT-1",
        "AGENT-2",
        "AGENT-3",
        "AGENT-4",
        "MISSION_FLOW_V2",
        "LangGraph",
        "pod-worker",
        "audit-worker",
        "sandbox-runner",
        "Milvus",
        "Qdrant",
        "Neo4j",
    ]
    diagram_files = [REPO_ROOT / "docs" / "ARCHITECTURE_DIAGRAMS.md"]
    diagram_files.extend(sorted((REPO_ROOT / "docs" / "diagrams").glob("*.mermaid")))

    for path, required_tokens in checks.items():
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        rel_path = path.relative_to(REPO_ROOT)
        for token in required_tokens:
            if token not in text:
                errors.append(f"{rel_path}: missing current diagram token `{token}`")
    for path in diagram_files:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        rel_path = path.relative_to(REPO_ROOT)
        for token in forbidden_tokens:
            if token in text:
                errors.append(f"{rel_path}: stale diagram token `{token}`")
    return errors


def validate_document_index() -> list[str]:
    """Run the numbering, history and master-index checks from generate_doc_index.py."""
    module_path = REPO_ROOT / "scripts" / "generate_doc_index.py"
    spec = importlib.util.spec_from_file_location("generate_doc_index", module_path)
    if spec is None or spec.loader is None:
        return [f"cannot load {module_path.relative_to(REPO_ROOT)}"]
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return list(module.check(REPO_ROOT))


def main() -> int:
    failures: list[str] = validate_size()

    for path in current_source_docs():
        for error in validate_metadata(path):
            failures.append(f"{path.relative_to(REPO_ROOT)}: {error}")

    build_maps = sorted(DOCS_ROOT.glob("REPOSITORY_BUILD_MAP_*.md"))
    if not build_maps:
        failures.append("docs: missing generated repository build map")

    for path in markdown_files_for_link_check():
        for error in validate_links(path):
            failures.append(f"{path.relative_to(REPO_ROOT)}: {error}")

    for path in public_docstring_targets():
        for error in validate_public_docstrings(path):
            failures.append(f"{path.relative_to(REPO_ROOT)}: {error}")

    failures.extend(validate_migration_guide())
    failures.extend(validate_architecture_diagram_drift())
    failures.extend(validate_document_index())

    if failures:
        print("documentation validation failed:")
        for failure in failures:
            print(f" - {failure}")
        return 1

    print("documentation validation passed")
    print(f"validated_metadata_files={len(current_source_docs())}")
    print(f"validated_link_files={len(markdown_files_for_link_check())}")
    print(f"validated_docstring_files={len(public_docstring_targets())}")
    print("validated_migration_guide=1")
    print("validated_architecture_diagram_sets=3")
    print("validated_document_index=1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
