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
        "label": "Google Gemini API (Imagen, Veo, Gemini TTS, Lyria)",
        "commercial_use": (
            "Paid-tier output may be used commercially under the Gemini API Additional "
            "Terms; Google does not claim ownership of generated content. Generated "
            "images and video carry a SynthID watermark. Free-tier prompts may be used "
            "to improve Google's products, so production work should use a paid key."
        ),
        "terms_url": "https://ai.google.dev/gemini-api/terms",
        "checked_on": "2026-12-20",
    },
    "dry-run": {
        "label": "Dry run (no generation)",
        "commercial_use": "Generates placeholders only; nothing to publish.",
        "terms_url": "",
        "checked_on": "2026-12-20",
    },
}
