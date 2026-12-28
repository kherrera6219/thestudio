#!/usr/bin/env python3
"""Write the API description that the OWASP ZAP scan follows, for a running studio.

    python scripts/prepare_zap_scan.py --base-url http://localhost:8200 --out reports/zap/openapi.json

The scan needs paths that lead somewhere, so this makes one production and puts its id into the
description. It leaves out the live stream, which never ends and would hold the scan up. Only use
it with a studio you can throw away: the scan calls everything, with an administrator's key
(``ORCHESTRATOR_ADMIN_API_KEY`` in the environment).
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ENDLESS = {"/v1/stream/state"}
EXAMPLES = {"asset_id": "asset-1", "shot_id": "s1", "alert_id": "alert-1", "act": 1}


def _call(url: str, key: str, body: dict[str, Any] | None = None) -> Any:
    address = urlsplit(url)
    if address.scheme != "http" or address.hostname not in {"localhost", "127.0.0.1"}:
        raise SystemExit("This scan is only for a studio on this machine.")
    request = urllib.request.Request(  # http to this machine, checked above
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-API-Key": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as answer:  # nosec B310
        return json.load(answer)


def for_the_scan(spec: dict[str, Any], base_url: str, production_id: str) -> dict[str, Any]:
    """The description with this server's address, real ids and no endless answers."""
    examples = {**EXAMPLES, "production_id": production_id}
    paths = {path: item for path, item in spec["paths"].items() if path not in ENDLESS}
    for path, item in paths.items():
        for operation in item.values():
            for parameter in operation.get("parameters", []):
                if parameter["in"] != "path":
                    continue
                if parameter["name"] not in examples:
                    raise SystemExit(f"{path}: add an example for {parameter['name']} to EXAMPLES")
                parameter["example"] = examples[parameter["name"]]
    return {**spec, "servers": [{"url": base_url}], "paths": paths}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8200")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    key = os.environ["ORCHESTRATOR_ADMIN_API_KEY"]
    made = _call(f"{base_url}/v1/productions", key, {"title": "Security scan"})
    spec = for_the_scan(_call(f"{base_url}/openapi.json", key), base_url, made["production_id"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(spec, indent=1) + "\n", "utf-8")
    print(f"{args.out}: {len(spec['paths'])} paths")


if __name__ == "__main__":
    main()
