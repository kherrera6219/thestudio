"""Provenance and AI labels (build-out PR 8b). Pure.

Every generated asset records who made it: provider, model, the provider terms
the studio checked and when, and a digest of the prompt. Every master gets a
provenance manifest listing its ingredients and its own SHA-256, a few
metadata tags written into the MP4 itself (``ai_generated``, the manifest
digest), and the AI-disclosure step each platform asks for at upload.

Signed C2PA Content Credentials: ``c2pa_block`` is sent with the render spec,
and the render worker signs the master when a signing certificate is mounted
(see ``services/render-worker/render_worker/c2pa_sign.py``). The signed claim
says the media is generative-AI made and carries this manifest's digest.
Without a certificate the master stays unsigned and the record says so.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Final

from .platform_specs import get_platform_spec
from .providers import PROVIDER_TERMS

MANIFEST_SPEC: Final[str] = "thestudio.provenance.v1"
CLAIM_GENERATOR: Final[str] = "theStudio"

# What each platform asks a creator to do for realistic AI-generated video, as of
# 2026-12-20. Platform wording changes; the Screening page shows these so a person
# sets the label at upload. Keys follow studio/platform_specs.py.
DISCLOSURES: Final[dict[str, dict[str, str]]] = {
    "tiktok": {
        "label": "AI-generated content",
        "how": "In the post settings, turn on 'AI-generated content' before posting.",
    },
    "youtube": {
        "label": "AI use",
        "how": "In YouTube Studio's upload details, under Attributes, answer Yes to 'AI use'.",
    },
    "youtube_shorts": {
        "label": "AI use",
        "how": "In the Shorts upload details, under Attributes, answer Yes to 'AI use'.",
    },
    "instagram_reels": {
        "label": "AI info",
        "how": "Under Advanced settings, turn on 'Add AI label' before sharing.",
    },
    "facebook_reels": {
        "label": "AI info",
        "how": "Turn on the 'AI info' label (Add AI label) before posting.",
    },
    "facebook": {
        "label": "AI info",
        "how": "Turn on the 'AI info' label (Add AI label) before posting.",
    },
    "film_master": {
        "label": "Credits",
        "how": "State in the credits and the delivery notes that the film is AI-generated.",
    },
}


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def asset_provenance(
    provider: str, model: str, *, prompt: str = "", generated_at: str | None = None
) -> dict[str, Any]:
    """Who made one generated asset, under which terms."""
    terms = PROVIDER_TERMS.get(provider, {})
    return {
        "ai_generated": True,
        "provider": provider,
        "model": model,
        "terms_url": terms.get("terms_url", ""),
        "terms_checked_on": terms.get("checked_on", ""),
        "generated_at": generated_at or datetime.now(UTC).isoformat(),
        "prompt_sha256": sha256_text(prompt) if prompt else "",
    }


def ingredient(asset: dict[str, Any]) -> dict[str, Any]:
    """One source asset as a manifest ingredient."""
    meta = asset.get("metadata") or {}
    prov = meta.get("provenance") or {}
    provider = str(asset.get("provider") or prov.get("provider") or "")
    terms = PROVIDER_TERMS.get(provider, {})
    return {
        "asset_id": asset.get("asset_id"),
        "kind": asset.get("kind"),
        "role": asset.get("role"),
        "shot_id": asset.get("shot_id"),
        "provider": provider,
        "model": str(asset.get("model") or prov.get("model") or ""),
        "terms_url": prov.get("terms_url") or meta.get("terms_url") or terms.get("terms_url", ""),
        "terms_checked_on": prov.get("terms_checked_on") or terms.get("checked_on", ""),
        "content_digest": asset.get("content_digest"),
    }


def disclosure_for(platform: str) -> dict[str, str]:
    """The AI-disclosure step for one platform."""
    key = get_platform_spec(platform).key
    entry = DISCLOSURES.get(key) or {
        "label": "AI-generated",
        "how": "Mark the upload as AI-generated.",
    }
    return {"platform": key, **entry}


def ingredients_manifest(
    production: dict[str, Any], platform: str, sources: list[dict[str, Any]]
) -> dict[str, Any]:
    """The manifest before rendering: what went into this master."""
    return {
        "spec": MANIFEST_SPEC,
        "claim_generator": CLAIM_GENERATOR,
        "production_id": production.get("production_id"),
        "title": production.get("title"),
        "platform": get_platform_spec(platform).key,
        "ai_generated": True,
        "contains_real_footage": False,
        # A sample film is test patterns and tones; its file says so too.
        **({"sample": True} if (production.get("metadata") or {}).get("sample") is True else {}),
        "disclosure": disclosure_for(platform),
        "ingredients": [ingredient(a) for a in sources],
        "c2pa_signed": False,
    }


def manifest_digest(manifest: dict[str, Any]) -> str:
    """A stable digest of a manifest (sorted keys, no spaces)."""
    return sha256_text(json.dumps(manifest, sort_keys=True, separators=(",", ":"), default=str))


def embedded_tags(manifest: dict[str, Any]) -> dict[str, str]:
    """Metadata written into the MP4 so the label travels with the file."""
    digest = manifest_digest(manifest)
    title = str(manifest.get("title") or "")[:200]
    return {
        "title": title,
        "comment": f"AI-generated with {CLAIM_GENERATOR}. No real footage. Provenance {digest}",
        "ai_generated": "true",
        "provenance_sha256": digest,
        **({"sample": "true"} if manifest.get("sample") else {}),
    }


def c2pa_block(manifest: dict[str, Any], tags: dict[str, str]) -> dict[str, Any]:
    """What the render worker puts in the signed C2PA claim for this master."""
    providers = sorted(
        {str(i.get("provider")) for i in manifest.get("ingredients") or [] if i.get("provider")}
    )
    return {
        "claim_generator": CLAIM_GENERATOR,
        "version": MANIFEST_SPEC,
        "production_id": str(manifest.get("production_id") or ""),
        "platform": str(manifest.get("platform") or ""),
        "provenance_sha256": tags.get("provenance_sha256", ""),
        "providers": providers[:20],
    }


def c2pa_record(result: dict[str, Any] | None) -> dict[str, Any]:
    """The worker's signing result, trimmed to what the master record keeps."""
    result = result or {}
    record: dict[str, Any] = {"signed": bool(result.get("signed"))}
    for key in ("alg", "validation_state", "trusted", "reason", "error"):
        if key in result:
            record[key] = result[key]
    if result.get("failures"):
        record["failures"] = [str(f) for f in result["failures"]][:10]
    return record


def final_manifest(
    ingredients: dict[str, Any],
    *,
    master_sha256: str,
    embedded: dict[str, str],
    created_at: str | None = None,
    c2pa: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The manifest after rendering: adds the master's own digest, its tags and its signing."""
    signing = c2pa_record(c2pa)
    return {
        **ingredients,
        "c2pa_signed": signing["signed"],
        "c2pa": signing,
        "ingredients_sha256": manifest_digest(ingredients),
        "master_sha256": master_sha256,
        "embedded_tags": embedded,
        "created_at": created_at or datetime.now(UTC).isoformat(),
    }


def check_master(master: dict[str, Any]) -> list[str]:
    """Why a master is not ready to publish, provenance-wise; empty means ready."""
    meta = master.get("metadata") or {}
    prov = meta.get("provenance") or {}
    issues: list[str] = []
    if not prov.get("manifest_sha256"):
        issues.append("no provenance manifest")
    if not prov.get("ai_generated"):
        issues.append("no AI-generated flag")
    tags = (meta.get("measurements") or {}).get("tags") or {}
    if str(tags.get("ai_generated") or "").lower() != "true":
        issues.append("the file does not carry the ai_generated tag")
    if not prov.get("disclosure"):
        issues.append("no platform AI-disclosure step")
    if any(not i.get("provider") for i in prov.get("ingredients") or []):
        issues.append("an ingredient has no provider")
    signing = prov.get("c2pa") or {}
    if signing.get("error"):
        issues.append(str(signing["error"]))
    elif signing.get("signed") and str(signing.get("validation_state") or "").lower() not in {
        "valid",
        "trusted",
    }:
        issues.append("the C2PA signature did not validate")
    return issues
