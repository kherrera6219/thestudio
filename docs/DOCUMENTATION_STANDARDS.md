# Documentation Standards

Document number: TS-6.06
Document version: 2.1
Last updated: 2026-12-26
Status: Canonical  
Audience: Operators, developers, maintainers, and auditors

This document defines the documentation standard for theStudio. It is the source of truth for how repository documentation is structured, versioned, reviewed, archived, and kept aligned with the live application.

## Standards Basis

The documentation system follows these primary external references:

- Diataxis: organize docs by user need into tutorials, how-to guides, reference, and explanation.
- Google developer documentation style: prefer timeless, prescriptive, globally readable documentation with clear voice and tone.
- Microsoft Writing Style Guide: use active voice, task-first structure, plain language, and scannable headings/lists.
- Write the Docs guide: treat documentation as code, maintain style guidance, and make contribution/update workflows explicit.
- C4 model: standardize architecture visuals using system context, container, component, deployment, and dynamic views.
- OpenAPI 3.1: make API reference documentation contract-driven rather than prose-only.
- WCAG 2.2: ensure user-facing documentation and examples support accessibility requirements.
- NIST SSDF and OWASP ASVS: keep operational, security, and release documentation tied to verified engineering controls.

## Documentation Model

theStudio uses a Diataxis-aligned information architecture:

- Explanation:
  - architecture, diagrams, data flows, standards, roadmap, release posture
- Reference:
  - API documentation, OpenAPI exports, repository build map, environment variable references
- How-to:
  - operations runbooks, deployment/recovery procedures, contributor workflows, testing guides
- Tutorial / getting started:
  - operator onboarding and first-success user instructions

## Canonical Folder Layout

- `README.md`
  - product entry point and high-level orientation
- `docs/DOCUMENTATION_INDEX.md`
  - master documentation map
- `docs/user/`
  - tutorials and operator-facing getting-started material
- `docs/api/` and `docs/openapi/`
  - API reference and machine-readable contracts
- `docs/runbooks/`
  - operational procedures and incident guides
- `docs/evidence/`
  - the qualification results that the release checks read; nothing older

## Required Metadata for Canonical Docs

Every current document starts with its title and, within the first lines, this header:

```text
# <Title>

Document number: TS-<section>.<nn>
Document version: <major>.<minor>
Last updated: YYYY-MM-DD
Status: Canonical | Reference | Historical | Accepted
Audience: <who reads it>
```

`README.md` keeps its centered banner, so its header sits in an HTML comment at the top of
the file. `Audience` is required for documents under `docs/` and recommended elsewhere.

## Numbering and version control

- **Numbers.** `TS-<section>.<nn>`: the section from the table in
  [DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md) (0 overview to 8 policies) and a two-digit
  item number. A number is never reused: when a document is archived its number is retired;
  a new document takes the next free item in its section. Moving a document to another
  section gives it a new number and a history row saying where it came from.
- **Versions.** `<major>.<minor>`. Raise the minor version for corrections and additions
  that keep the document's meaning (2.0 → 2.1). Raise the major version and reset the minor
  when the document is rewritten or what it tells the reader to do changes (2.3 → 3.0). Typo
  and formatting fixes need no new version. Version 2.0 is theStudio's first version of every
  document; 1.x versions belonged to theFactory.
- **History.** Every new version gets a row at the top of
  [DOCUMENT_HISTORY.md](DOCUMENT_HISTORY.md) with the same number, version and date as the
  header, and one line saying what changed. Git keeps the full text of every version.
- **Index.** Run `python scripts/generate_doc_index.py` after adding a document or changing a
  number, title, version, date or status. `scripts/validate_documentation.py` runs the same
  script with `--check` and fails on a stale index, a duplicate or malformed number, or a
  version without a history row.
- **Scope.** Root documents (README, AGENTS, CHANGELOG, CLA, CODE_OF_CONDUCT, CONTRIBUTING,
  MIGRATION, SECURITY), the console and C2PA READMEs, and everything under `docs/` except
  `evidence/`, `openapi/` and the generated `REPOSITORY_BUILD_MAP_*.md`.

## Scope and Exceptions

- Evidence under `docs/evidence/` and generated repository maps under `docs/REPOSITORY_BUILD_MAP_*.md` keep their own historical or
  generated metadata and are not numbered.
- When a document is intentionally historical but still kept in the live docs tree, mark
  `Status` as `Historical` (for example TS-7.06, the security alert record).

## Writing Rules

- Prefer active voice and imperative phrasing for tasks.
- Prefer present tense for current behavior and explicit dates for changed behavior.
- Avoid vague future-language unless a roadmap section explicitly marks it as planned.
- Use short sections, flat bullet lists, and copy-pasteable commands.
- Label examples clearly and ensure commands match the current codebase and configuration.
- Treat the reader as a global technical audience: avoid slang, culture-specific idioms, and unnecessary jargon.
- Use inclusive, neutral language.
- Do not document features that do not exist in the codebase or validated runtime.

## Diagram Requirements

The canonical diagram set for a production application must include:

- system context diagram
- container diagram
- deployment diagram
- dynamic/runtime sequence diagram
- trust-boundary or identity/access diagram
- data-flow diagrams for critical paths

For theStudio, the minimum current diagram set is:

- `ARCHITECTURE_DIAGRAMS.md`
- `ARCHITECTURE_DATA_FLOWS.md`

## File Naming Rules

- Current documents use stable filenames; the document number, not the filename, is the
  reference to use in other documents and in reviews.
- Historical snapshots, audit outputs and point-in-time evidence may keep date-stamped
  filenames.
- Material superseded by a current document is deleted: git keeps it. It does not stay in
  the documentation tree, and its number is retired.

## Review and Update Rules

- Code changes that alter behavior, APIs, runtime topology, configuration, or operator workflows must update the relevant docs in the same change set.
- New commands and environment variables must be reflected in `README.md`, relevant runbooks, and onboarding docs.
- Generated artifacts such as the repository build map must be regenerated when the documented tree materially changes.
- Validation results and documentation claims must be tied to evidence under `docs/evidence/` when they affect release readiness.

## Archive Policy

The tree holds fewer than 100 current files; `scripts/validate_documentation.py` checks it. There is
no archive folder: git history is the archive. Delete a document when any of the following are true:

- the document is superseded by a canonical stable document
- it is a dated audit, todo list, wireframe log, or temporary planning artifact no longer used as the live source of truth
- it is imported source material such as `.docx`, raw notes, or legacy specification bundles

When you delete one, say so in its row of [DOCUMENT_HISTORY.md](DOCUMENT_HISTORY.md), and for a
whole folder write the last commit that had it in
[DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md#documents-that-left-the-tree).

## Validation Workflow

Validate the current-source documentation set before merge:

```powershell
python scripts/validate_documentation.py
python scripts/generate_doc_index.py --check
```

Rebuild the numbered index after adding a document or changing a header:

```powershell
python scripts/generate_doc_index.py
```

Regenerate the repository map when the tree changes:

```powershell
python scripts/generate_build_map.py
```

## Documentation Quality Gate

Before considering a documentation update complete, verify:

- links resolve within the repo
- commands are runnable against the current codebase
- screenshots or diagrams match the current application state
- API docs align with the current OpenAPI exports
- the document appears in `DOCUMENTATION_INDEX.md`
