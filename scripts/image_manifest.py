"""Write the list of images a release runs, each with its exact fingerprint (sha256 digest).

The release workflow runs this between building the images and building the installer. The
digests of the studio's own images come from that build, one file per image; those of the other
images are the pins in the compose files. The installed app runs exactly these
(apps/mission-control/electron/image-manifest.ts).

    python scripts/image_manifest.py --version 2.5.0 --commit "$(git rev-parse HEAD)" \
        --digests digests --output deploy/image-manifest.json

``digests`` holds one file for each own image, named after it, with ``sha256:…`` in it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

import yaml

ROOT = Path(__file__).resolve().parents[1]
# What the installed app starts (electron/factory-stack.ts).
COMPOSE: Final = ("docker-compose.yaml", "docker-compose.installer.yaml")
_OWN: Final = re.compile(
    r"\$\{FACTORY_IMAGE_REGISTRY:-(?P<registry>[^}]+)\}/thestudio-(?P<name>[a-z0-9-]+):"
    r"\$\{FACTORY_IMAGE_TAG:-latest\}"
)
_PINNED: Final = re.compile(
    r"(?P<image>[^\s:@]+(?:/[^\s:@]+)*):[^\s:@]+@(?P<digest>sha256:[0-9a-f]{64})"
)
_DIGEST: Final = re.compile(r"sha256:[0-9a-f]{64}")


class ManifestError(ValueError):
    """The list would not be complete or exact."""


def _images(deploy: Path) -> dict[str, str]:
    """The image of every service that a plain ``up`` starts."""
    services: dict[str, dict[str, Any]] = {}
    for name in COMPOSE:
        for service, spec in yaml.safe_load((deploy / name).read_text(encoding="utf-8"))[
            "services"
        ].items():
            services.setdefault(service, {}).update(spec or {})
    return {
        name: str(spec.get("image", ""))
        for name, spec in services.items()
        if not spec.get("profiles")
    }


def build(deploy: Path, digests: dict[str, str], *, version: str, commit: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ManifestError(f"{commit!r} is not a full commit")
    entries = []
    unused = set(digests)
    for service, reference in _images(deploy).items():
        if own := _OWN.fullmatch(reference):
            digest = digests.get(own["name"], "")
            if not _DIGEST.fullmatch(digest):
                raise ManifestError(f"the build gave no digest for {own['name']}")
            unused.discard(own["name"])
            image = f"{own['registry']}/thestudio-{own['name']}"
        elif pinned := _PINNED.fullmatch(reference):
            image, digest = pinned["image"], pinned["digest"]
        else:
            raise ManifestError(f"{service} has no exact image: {reference or 'none'}")
        entries.append({"service": service, "image": image, "digest": digest})
    if unused:
        raise ManifestError(f"no service uses {', '.join(sorted(unused))}")
    return {"format": 1, "version": version, "commit": commit, "images": entries}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a release's list of images.")
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--digests", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    digests = {
        path.name: path.read_text(encoding="utf-8").strip()
        for path in sorted(args.digests.iterdir())
    }
    try:
        manifest = build(ROOT / "deploy", digests, version=args.version, commit=args.commit)
    except ManifestError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    # Bytes, not text: the build takes the sha256 of this file, also on Windows.
    args.output.write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
    for entry in manifest["images"]:
        print(f"{entry['service']}: {entry['image']}@{entry['digest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
