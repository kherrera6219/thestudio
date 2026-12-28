"""Publish a release that was built, scanned and tested. The last step of the release workflow.

Nothing before this gave the images a name or made the installer visible. In this order, so that
a failure at any point leaves the last release as it was:

1. a draft on GitHub with all files; only the owner sees it
2. the version's tag on each image, by the digest that was scanned and tested
3. the draft is published: from here on the release exists
4. for the newest finished version, the image tag ``latest``

A run that stopped can be started again. Needs ``gh`` and ``docker`` logged in.

    python scripts/publish_release.py v2.5.0 --manifest deploy/image-manifest.json --files dist
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from release_plan import Plan, PlanError, plan, read_releases


class PublishError(RuntimeError):
    """Stops the release. The text says why."""


def _run(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise PublishError(f"{' '.join(command[:4])} failed: {done.stderr.strip()[-600:]}")
    return done.stdout.strip()


def _check_files(decided: Plan, folder: Path) -> list[str]:
    """The files of the release: exactly those, and the installer is the one that was tested."""
    installer = folder / f"theStudio-Console-Setup-{decided.version}.exe"
    checksum = folder / f"{installer.name}.sha256"
    expected = {installer.name, checksum.name, f"release-evidence-{decided.version}.json"}
    if decided.newest:
        expected.add("update.json")
    found = {path.name for path in folder.iterdir()}
    if found != expected:
        raise PublishError(f"expected {sorted(expected)}, found {sorted(found)}")
    digest = hashlib.sha256(installer.read_bytes()).hexdigest()
    if checksum.read_text(encoding="utf-8-sig").split() != [digest, installer.name]:
        raise PublishError(f"{installer.name} is not the file its checksum was made for")
    return [str(folder / name) for name in sorted(expected)]


def _own_images(decided: Plan, manifest: Path) -> list[tuple[str, str]]:
    listed = json.loads(manifest.read_text(encoding="utf-8"))
    if listed["version"] != decided.version:
        raise PublishError(f"the list of images is for {listed['version']}")
    return [
        (entry["image"], entry["digest"])
        for entry in listed["images"]
        if "/thestudio-" in entry["image"]
    ]


def _check_tag(image: str, tag: str, digest: str) -> None:
    named = _run(
        "docker", "buildx", "imagetools", "inspect", f"{image}:{tag}",
        "--format", "{{.Manifest.Digest}}",
    )  # fmt: skip
    if named != digest:
        raise PublishError(f"{image}:{tag} is {named}, not the tested {digest}")
    print(f"{image}:{tag} is {digest}")


def _tag(images: list[tuple[str, str]], tag: str) -> None:
    for image, digest in images:
        exact = f"{image}@{digest}"
        _run("docker", "buildx", "imagetools", "create", "--tag", f"{image}:{tag}", exact)
        _check_tag(image, tag, digest)


def _finish(tag: str, decided: Plan, images: list[tuple[str, str]]) -> None:
    """The release is out already: only ``latest`` may be missing. Nothing published changes."""
    for image, digest in images:
        _check_tag(image, decided.tag, digest)
    if decided.newest:
        _tag(images, "latest")
    print(f"{tag} was published before")


def publish(tag: str, *, repository: str, manifest: Path, folder: Path) -> None:
    api = f"repos/{repository}/releases"
    releases = read_releases(_run("gh", "api", "--paginate", "--slurp", api))
    others = [r for r in releases if r["draft"] or r["tag_name"] != tag]
    decided = plan(tag, others)
    if len(others) < len(releases):
        _finish(tag, decided, _own_images(decided, manifest))
        return
    files = _check_files(decided, folder)
    images = _own_images(decided, manifest)

    for release in releases:
        if release["draft"] and release["tag_name"] == tag:
            print("removing the draft of a run that stopped")
            _run("gh", "api", "--method", "DELETE", f"{api}/{release['id']}")
    kind = f"--prerelease={json.dumps(decided.prerelease)}"
    _run(
        "gh", "release", "create", tag, "--repo", repository, "--draft", "--verify-tag",
        "--title", f"theStudio {decided.version}", "--generate-notes", kind, *files,
    )  # fmt: skip
    _tag(images, decided.tag)
    # GitHub refuses "latest" on a draft, so that is said here.
    newest = f"--latest={json.dumps(decided.newest)}"
    _run("gh", "release", "edit", tag, "--repo", repository, "--draft=false", kind, newest)
    print(f"published {tag}")
    if decided.newest:
        _tag(images, "latest")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish a tested release.")
    parser.add_argument("tag")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--files", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        publish(args.tag, repository=args.repository, manifest=args.manifest, folder=args.files)
    except (PlanError, PublishError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
