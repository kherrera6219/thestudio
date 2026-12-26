#!/usr/bin/env python3
"""Check an activity log that was exported on the Activity page.

    python scripts/verify_audit_export.py thestudio-activity-log.jsonl --seal 1a2b-3c4d-5e6f-7a8b

``--seal`` is the seal shown on the Activity page. With it, the check proves that this studio
made the file and that nobody changed it since. Without it, it only proves that the file is
unchanged since somebody signed it. It names keys, not people. Needs the ``cryptography``
package. Exit code: 0 when the file holds, 1 when it does not, 2 when it cannot be read.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared_runtime.audit_chain import check_export


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check an exported activity log.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--seal", default="", help="the seal shown on the Activity page")
    args = parser.parse_args(argv)
    try:
        content = args.file.read_bytes()
    except OSError as exc:
        print(f"Cannot read {args.file}: {exc.strerror}", file=sys.stderr)
        return 2
    found = check_export(content, expected_seal=args.seal)
    if found["problems"]:
        print("NOT VERIFIED")
        for problem in found["problems"]:
            print(f"- {problem}")
        return 1
    count = len(found["entries"])
    print(f"VERIFIED: {count} entries, exported {found['exported_at']}, seal {found['seal_id']}")
    if not args.seal:
        print("Compare the seal with the one on the Activity page, or give it with --seal.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
