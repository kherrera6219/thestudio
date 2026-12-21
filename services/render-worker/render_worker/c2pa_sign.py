"""Signed C2PA Content Credentials for rendered masters.

Signing is optional. It turns on when a certificate chain and its private key
are mounted at ``RENDER_C2PA_CERT_PATH`` and ``RENDER_C2PA_KEY_PATH``. The
worker has no network, so no timestamp authority is used.

``scripts/make_c2pa_cert.py`` makes a local development certificate. Players
and verifiers show a file signed with it as valid but from an untrusted
signer; a certificate from a CA on the C2PA trust list removes that warning.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

try:  # pragma: no cover - exercised by whichever branch is installed
    import c2pa
except ImportError:  # pragma: no cover
    c2pa = None  # type: ignore[assignment]

DEFAULT_CERT_PATH = "/run/c2pa/chain.pem"
DEFAULT_KEY_PATH = "/run/c2pa/key.pem"
_ALGS = ("es256", "es384", "ps256", "ed25519")


def config() -> dict[str, Any]:
    """Where the signer lives and whether signing is on."""
    cert = Path(os.environ.get("RENDER_C2PA_CERT_PATH", DEFAULT_CERT_PATH))
    key = Path(os.environ.get("RENDER_C2PA_KEY_PATH", DEFAULT_KEY_PATH))
    alg = os.environ.get("RENDER_C2PA_ALG", "es256").strip().lower()
    reason = ""
    if c2pa is None:
        reason = "c2pa library not installed"
    elif alg not in _ALGS:
        reason = f"unsupported RENDER_C2PA_ALG {alg!r}"
    elif not cert.is_file() or not key.is_file():
        reason = "no signing certificate mounted"
    return {
        "enabled": not reason,
        "reason": reason,
        "cert_path": str(cert),
        "key_path": str(key),
        "alg": alg,
    }


def manifest_definition(raw: dict[str, Any], title: str) -> dict[str, Any]:
    """The C2PA manifest for a master, from the spec's ``c2pa`` block.

    Always states that the picture and sound were made by generative AI
    (IPTC ``trainedAlgorithmicMedia``) and carries the studio's own
    provenance digest so the signed claim points at the ingredients manifest.
    """
    generator = str(raw.get("claim_generator") or "theStudio")[:80]
    version = str(raw.get("version") or "1")[:20]
    studio: dict[str, Any] = {
        k: str(raw[k])[:200] for k in ("production_id", "platform", "provenance_sha256") if k in raw
    }
    if isinstance(raw.get("providers"), list):
        studio["providers"] = [str(p)[:80] for p in raw["providers"][:20]]
    studio["ai_generated"] = True
    studio["contains_real_footage"] = False
    return {
        "claim_generator_info": [{"name": generator, "version": version}],
        "title": title[:200] or "master.mp4",
        "assertions": [
            {
                "label": "c2pa.actions",
                "data": {
                    "actions": [
                        {
                            "action": "c2pa.created",
                            "digitalSourceType": (
                                "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
                            ),
                            "softwareAgent": {"name": generator, "version": version},
                        }
                    ]
                },
            },
            {"label": "com.thestudio.provenance", "data": studio},
        ],
    }


def sign_file(path: Path, raw: dict[str, Any], title: str) -> dict[str, Any]:
    """Sign ``path`` in place. Returns what happened; never raises for a missing signer."""
    cfg = config()
    if not cfg["enabled"]:
        return {"signed": False, "reason": cfg["reason"]}
    signed_path = path.with_name(path.stem + ".signed" + path.suffix)
    try:
        info = c2pa.C2paSignerInfo(
            cfg["alg"].upper().encode(),
            Path(cfg["cert_path"]).read_bytes(),
            Path(cfg["key_path"]).read_bytes(),
            None,  # no timestamp authority: the worker has no network
        )
        signer = c2pa.Signer.from_info(info)
        definition = manifest_definition(raw, title)
        with c2pa.Builder(json.dumps(definition)) as builder:
            with path.open("rb") as src, signed_path.open("w+b") as dst:
                builder.sign(signer, "video/mp4", src, dst)
        state = verify(signed_path)
    except Exception as exc:
        signed_path.unlink(missing_ok=True)
        return {"signed": False, "error": f"C2PA signing failed: {str(exc)[:300]}"}
    signed_path.replace(path)
    return {"signed": True, "alg": cfg["alg"], **state}


def verify(path: Path) -> dict[str, Any]:
    """Read back a signed file: its validation state and any failure codes."""
    with c2pa.Reader(str(path)) as reader:
        state = str(reader.get_validation_state() or "")
        results = reader.get_validation_results() or {}
    if isinstance(results, str):
        results = json.loads(results or "{}")
    active = (results or {}).get("activeManifest") or {}
    failures = sorted(
        {str(f.get("code")) for f in active.get("failure") or [] if isinstance(f, dict)}
    )
    return {
        "validation_state": state,
        "trusted": "signingCredential.untrusted" not in failures
        and state.lower() in {"trusted", "valid"},
        "failures": failures,
    }
