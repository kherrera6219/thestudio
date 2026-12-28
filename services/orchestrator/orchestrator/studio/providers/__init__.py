"""Real media provider adapters (build-out PR 5).

Unlike the rest of ``studio/``, these modules make network calls. Each one
implements ``media_providers.MediaProvider`` and takes its API key per call.
``PROVIDER_TERMS`` records what each provider's terms say about commercial use,
so an operator can see it in Settings before publishing.
"""

from __future__ import annotations

from typing import Final

# Commercial-use summary per provider, checked 2026-12-20. A summary, not legal
# advice: the linked terms govern. Re-check before publishing commercially.
PROVIDER_TERMS: Final[dict[str, dict[str, str]]] = {
    "gemini": {
        "label": "Google Gemini API (Nano Banana, Omni, Gemini TTS, Lyria)",
        "commercial_use": (
            "Paid-tier output may be used commercially under the Gemini API Additional "
            "Terms; Google does not claim ownership of generated content. Generated "
            "images and video carry a SynthID watermark. Free-tier prompts may be used "
            "to improve Google's products, so production work should use a paid key."
        ),
        "terms_url": "https://ai.google.dev/gemini-api/terms",
        "checked_on": "2026-12-20",
    },
    "xai": {
        "label": "xAI API (Grok Imagine video)",
        "commercial_use": (
            "Under xAI's enterprise API terms (updated 2026-10-27) the customer owns its "
            "outputs and may use them for its business, subject to the acceptable use "
            "policy. Outputs may not be presented as human-made, which the studio's AI "
            "labels already cover. Check the current terms before publishing."
        ),
        "terms_url": "https://x.ai/legal/terms-of-service-enterprise",
        "checked_on": "2026-12-20",
    },
    "seedance": {
        "label": "BytePlus ModelArk (Seedance video)",
        "commercial_use": (
            "BytePlus has its own terms for its video models. The studio could not read them "
            "when this was written, so read them yourself before you publish. Seedance takes no "
            "reference pictures with real people's faces."
        ),
        "terms_url": (
            "https://docs.byteplus.com/en/docs/ModelArk/"
            "Specific_Terms_for_the_BytePlus_Video_Generation_Model_Services"
        ),
        "checked_on": "2026-12-28",
    },
    "elevenlabs": {
        "label": "ElevenLabs API (sound effects)",
        "commercial_use": (
            "Under the ElevenCreative sound-effects terms (updated 2026-12-18) output may be "
            "used commercially in films, trailers and ads where the account's plan allows "
            "commercial use, combined with other material only: effects may not be sold or "
            "shared as standalone files or a sound library. Use a paid plan for publishing."
        ),
        "terms_url": "https://elevenlabs.io/sound-effects-terms",
        "checked_on": "2026-12-20",
    },
    "dry-run": {
        "label": "Dry run (no generation)",
        "commercial_use": "Generates placeholders only; nothing to publish.",
        "terms_url": "",
        "checked_on": "2026-12-20",
    },
    "sample": {
        "label": "Sample mode (test patterns, no model)",
        "commercial_use": "Makes labelled test patterns and tones; not for publishing.",
        "terms_url": "",
        "checked_on": "2026-12-26",
    },
}
