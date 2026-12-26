"""Refuse a service image that is larger than it should be.

A sudden growth means that something came along that does not belong there: build output, test
tools, a cache. Look at ``docker history IMAGE`` first; raise the limit only for a package that
is really needed.

    python scripts/check_image_size.py orchestrator thestudio/orchestrator:ci
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from typing import Final

# In MB of 1,000,000 bytes, unpacked, as `docker images` shows it.
LIMITS: Final = {
    "api-gateway": 400,
    "dashboard": 350,
    "mission-control": 1000,
    "orchestrator": 600,
    "protocol-bus-mcp": 350,
    "render-worker": 1000,
}


def problem(service: str, size: int) -> str | None:
    limit = LIMITS[service]
    if size <= limit * 1_000_000:
        return None
    return (
        f"{service} is {size / 1e6:.0f} MB, more than the {limit} MB of scripts/check_image_size.py"
    )


def main(argv: Sequence[str]) -> int:
    if len(argv) != 2 or argv[0] not in LIMITS:
        print(f"usage: check_image_size.py {{{','.join(LIMITS)}}} IMAGE", file=sys.stderr)
        return 2
    service, image = argv
    shown = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Size}}", image],
        capture_output=True,
        text=True,
        check=False,
    )
    if shown.returncode != 0:
        print(f"::error::{shown.stderr.strip()}", file=sys.stderr)
        return 1
    size = int(shown.stdout)
    if wrong := problem(service, size):
        print(f"::error::{wrong}", file=sys.stderr)
        return 1
    print(f"{service}: {size / 1e6:.0f} MB of {LIMITS[service]} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
