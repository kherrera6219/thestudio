"""The film playbooks: what they hold and who reads which part. Pure.

The files live in ``knowledge/film``. A **core** playbook covers one project type, and each
role always gets its sections of it, read straight from the release (``core_lines``, used by
``project_guidance.guidance``). The shorter **guides** go through the knowledge lake
(``storage_knowledge.py``), which finds the few that fit a job; ``pick`` keeps them within the
size limit, whole. The ``Sources`` section is for people and never reaches a prompt.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from .roster import STUDIO_ROSTER, runs_as

PACK_DIR: Final[Path] = Path(__file__).resolve().parents[1] / "knowledge" / "film"
MAX_GUIDES: Final[int] = 3
MAX_GUIDE_CHARS: Final[int] = 4200
SOURCES: Final[str] = "Sources"

# Legal judges the material alone, so it is given no guidance on how to make it.
READERS: Final[frozenset[str]] = frozenset(
    a.short_code for a in STUDIO_ROSTER if runs_as(a.agent_id) == "model"
) - {"LEGAL"}

_PLANNERS: Final[frozenset[str]] = frozenset(
    {"DIRECTOR", "HEAD_WRITER", "SCRIPT_EDITOR", "AUDIENCE"}
)
# Section of a core playbook -> the roles that work from it.
CORE_SECTIONS: Final[dict[str, frozenset[str]]] = {
    "The job": READERS - {"DP"},
    "Questions for the brief": frozenset({"PRODUCER"}),
    "Structure": _PLANNERS,
    "Opening": _PLANNERS,
    "Pacing": _PLANNERS | {"MIX_REVIEWER"},
    "Shots": frozenset(
        {
            "DIRECTOR",
            "HEAD_WRITER",
            "PRODUCTION_DESIGNER",
            "ART_REVIEWER",
            "STORYBOARD",
            "CREATIVE_QC",
        }
    ),
    "Words and sound": frozenset({"HEAD_WRITER", "SCRIPT_EDITOR", "MIX_REVIEWER", "SOUND_EFFECTS"}),
    "What good looks like": READERS - {"DP"},
}


@dataclass(frozen=True, slots=True)
class Playbook:
    """One file of the pack with its manifest entry. Empty scopes mean "any"."""

    doc_id: str
    kind: str  # "core" or "guide"
    title: str
    summary: str
    keywords: str
    body: str  # without the title and the sources
    roles: tuple[str, ...]
    content_types: tuple[str, ...]
    visual_styles: tuple[str, ...]
    tiers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Pack:
    pack_id: str
    version: str
    digest: str
    playbooks: tuple[Playbook, ...]

    @property
    def revision_id(self) -> str:
        """Names the exact text, so edited files are a new revision even under an old version."""
        return f"{self.pack_id}-{self.version}-{self.digest[:12]}"


def sections(text: str) -> dict[str, str]:
    """The ``##`` sections of a playbook, in order; text above the first is under ``""``."""
    parts = re.split(r"^## +(.+)$", text, flags=re.MULTILINE)
    found = {"": parts[0].strip()}
    found.update(
        {name.strip(): body.strip() for name, body in zip(parts[1::2], parts[2::2], strict=True)}
    )
    return found


def _body(text: str) -> str:
    """A file's text for a prompt: no title line, no sources."""
    content = text.split("\n", 1)[1] if text.startswith("# ") else text
    found = sections(content)
    found.pop(SOURCES, None)
    return "\n\n".join(
        f"## {name}\n\n{body}" if name else body for name, body in found.items() if body
    )


def load_pack(directory: Path) -> Pack:
    """Read a pack from disk."""
    raw_manifest = (directory / "manifest.json").read_text(encoding="utf-8")
    manifest = json.loads(raw_manifest)
    digest = hashlib.sha256(raw_manifest.encode())
    found = []
    for entry in manifest["entries"]:
        text = (directory / entry["file"]).read_text(encoding="utf-8")
        digest.update(text.encode())
        found.append(
            Playbook(
                doc_id=entry["id"],
                kind=entry["kind"],
                title=entry["title"],
                summary=entry["summary"],
                keywords=entry.get("keywords", ""),
                body=_body(text),
                roles=tuple(entry.get("roles", ())),
                content_types=tuple(entry.get("content_types", ())),
                visual_styles=tuple(entry.get("visual_styles", ())),
                tiers=tuple(entry.get("tiers", ())),
            )
        )
    return Pack(manifest["pack_id"], manifest["version"], digest.hexdigest(), tuple(found))


@lru_cache(maxsize=1)
def film_pack() -> Pack:
    """The film pack of this release."""
    return load_pack(PACK_DIR)


def core_lines(role: str, content_type: str) -> list[str]:
    """A role's sections of the project type's core playbook; empty when there is none."""
    core = next(
        (p for p in film_pack().playbooks if p.kind == "core" and content_type in p.content_types),
        None,
    )
    if core is None:
        return []
    lines: list[str] = []
    for name, body in sections(core.body).items():
        if role in CORE_SECTIONS.get(name, ()):
            lines += [f"{name}:", *(line for line in body.splitlines() if line)]
    if not lines:
        return []
    return [f"Studio playbook, {core.title}. The locked brief wins where they differ.", *lines]


def pick(found: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """The best guides that fit, whole, in the order given. One that is too long is skipped."""
    picked: list[dict[str, str]] = []
    room = MAX_GUIDE_CHARS
    for guide in found:
        body = str(guide["body"])
        if len(picked) < MAX_GUIDES and len(body) <= room:
            room -= len(body)
            picked.append(
                {"doc_id": str(guide["doc_id"]), "title": str(guide["title"]), "body": body}
            )
    return picked


def guide_lines(picked: Sequence[Mapping[str, str]]) -> list[str]:
    """Guides as prompt lines."""
    lines: list[str] = []
    for guide in picked:
        # Headings become plain lines, so a guide cannot pass for a part of the task prompt.
        body = re.sub(r"^## +(.+)$", r"\1:", guide["body"], flags=re.MULTILINE)
        lines += ["", f"How-to guide: {guide['title']}", *(x for x in body.splitlines() if x)]
    if not lines:
        return []
    return [
        "Guides from the studio's knowledge lake. The brief and the task win over them.",
        *lines,
    ]
