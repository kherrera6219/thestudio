"""Refuse a container image that is not pinned to an exact version and a digest.

Covers the compose files, every Dockerfile and the workflows. The studio's own images are the
exception: the desktop app names them by the release it belongs to (FACTORY_IMAGE_TAG).

    python scripts/check_image_pins.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 1.2 or 1.2.3 with any suffix. A lone "16" or "latest" moves on its own.
EXACT = re.compile(r"[^\s:@]+:v?\d+\.\d+[\w.-]*@sha256:[0-9a-f]{64}")
OWN = re.compile(
    r"\$\{FACTORY_IMAGE_REGISTRY:-ghcr\.io/kherrera6219\}/thestudio-[a-z-]+:"
    r"\$\{FACTORY_IMAGE_TAG:-latest\}"
)
# Data that a version wrote and the next one cannot open.
MAJOR = {"postgres": "16."}

_YAML_IMAGE = re.compile(r"^\s*-?\s*(?:image|[A-Z_]*_IMAGE):\s*[\"']?([^\s\"'#]+)", re.MULTILINE)
_FROM = re.compile(r"^FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", re.MULTILINE | re.IGNORECASE)
_COPY_FROM = re.compile(r"^COPY\s+--from=(\S+)", re.MULTILINE | re.IGNORECASE)


def images(root: Path = ROOT) -> list[tuple[Path, str]]:
    """Every image the repository names, with the file that names it."""
    found: list[tuple[Path, str]] = []
    for folder in (root / "deploy", root / ".github" / "workflows"):
        for path in sorted([*folder.rglob("*.yaml"), *folder.rglob("*.yml")]):
            names = _YAML_IMAGE.findall(path.read_text(encoding="utf-8"))
            # In a workflow, "${{ ... }}" is an image the job itself just built.
            found += [(path, name) for name in names if not name.startswith("${{")]
    for path in sorted([*root.glob("services/*/Dockerfile*"), *root.glob("apps/*/Dockerfile*")]):
        text = path.read_text(encoding="utf-8")
        stages = {stage for _, stage in _FROM.findall(text) if stage}
        named = [image for image, _ in _FROM.findall(text)] + _COPY_FROM.findall(text)
        found += [(path, name) for name in named if name not in stages]
    return found


def problem(image: str) -> str | None:
    """What is wrong with how an image is named, or None."""
    if OWN.fullmatch(image):
        return None
    if not EXACT.fullmatch(image):
        return "needs an exact version and a digest, like name:1.2.3@sha256:..."
    name, version = image.split("@")[0].rsplit(":", 1)
    major = MAJOR.get(name.rsplit("/", 1)[-1])
    if major and not version.startswith(major):
        return f"must stay on {major}x: another version cannot open existing data"
    return None


def main() -> int:
    named = images()
    wrong = [(path, image, why) for path, image in named if (why := problem(image))]
    for path, image, why in wrong:
        print(f"{path.relative_to(ROOT).as_posix()}: {image}: {why}")
    if wrong or not named:
        return 1
    print(f"{len(named)} image references, all pinned.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
