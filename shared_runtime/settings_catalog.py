"""settings_catalog.py: every setting theStudio reads, defined once.

``config.py`` reads and checks the environment with it. ``scripts/generate_settings_docs.py``
makes the tables of ``docs/SETTINGS_REFERENCE.md`` and the copy the console and the desktop
app use (``apps/mission-control/app/lib/settings-catalog.json``) from it.

A new setting needs a line here, one in ``.env.example`` when people should find it, and one
under its service in ``deploy/docker-compose.yaml``, or a value in ``.env`` never arrives.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Final, Literal

type Kind = Literal["text", "int", "number", "bool", "choice", "json", "environment"]

ORCHESTRATOR: Final = "orchestrator"
GATEWAY: Final = "api-gateway"
BUS: Final = "protocol-bus-mcp"
WORKER: Final = "render-worker"
DASHBOARD: Final = "dashboard"
CONSOLE: Final = "console"
DESKTOP: Final = "desktop"
# Read by the compose files, not by a program of theStudio's.
COMPOSE: Final = "compose"
# Read by scripts and tests only.
TOOLS: Final = "tools"
SERVICES: Final = (ORCHESTRATOR, GATEWAY, BUS, WORKER, DASHBOARD, CONSOLE, DESKTOP, COMPOSE, TOOLS)

_PYTHON: Final = (ORCHESTRATOR, GATEWAY, BUS, WORKER, DASHBOARD)
_TRACING: Final = (ORCHESTRATOR, GATEWAY, BUS, DASHBOARD)


@dataclass(frozen=True, slots=True)
class Setting:
    """One setting. ``default`` is written as it would be in the environment."""

    name: str
    kind: Kind
    default: str
    about: str
    services: tuple[str, ...]
    group: str
    choices: tuple[str, ...] = ()
    least: float | None = None
    most: float | None = None
    secret: bool = False
    # A pattern the whole value must match, and what to say when it does not.
    pattern: str = ""
    expected: str = ""
    # An empty value means "nothing", not "use the default".
    empty_counts: bool = False
    # What happens with a value that can't be used, when that is not "the default is used".
    if_bad: str = ""
    # A number outside the range becomes the nearest one in it, unless the default is safer.
    nearest: bool = True
    # Shown instead of the default when the default depends on something else.
    default_note: str = ""
    since: str = "2.3.0"


def _group(title: str, *settings: Setting) -> tuple[Setting, ...]:
    return tuple(replace(setting, group=title) for setting in settings)


def _s(
    name: str,
    kind: Kind,
    default: str,
    about: str,
    *services: str,
    **more: object,
) -> Setting:
    return Setting(name, kind, default, about, services, "", **more)  # type: ignore[arg-type]


_NEXT: Final = "2.5.0"
_AMOUNT: Final = r"\$?[0-9][0-9,]*(\.[0-9]+)?|\$?\.[0-9]+"
_ROUTE: Final = r"\s*(dialogue|long|vfx|photoreal|stylized|animation)\s*=\s*[a-z0-9_-]+\s*"
_URL: Final = r"https?://\S+"
_IS_URL: Final = "an address that starts with http:// or https://"

_ALL: Final[tuple[tuple[Setting, ...], ...]] = (
    _group(
        "Environment",
        _s(
            "ENVIRONMENT",
            "environment",
            "development",
            "Where this runs: `development`, `desktop` (the installed app), `staging` or "
            "`production`. See [Environments](#environments)",
            *_PYTHON,
            CONSOLE,
            if_bad="counted as production, the strictest",
        ),
        _s(
            "STUDIO_STRICT_SETTINGS",
            "bool",
            "off",
            "`on` makes a service stop at the start when a setting has a value it can't use, "
            "instead of warning and using the default. Staging and production always do, the "
            "desktop app never does. The release after this one turns it on",
            *_PYTHON,
            CONSOLE,
            since=_NEXT,
        ),
        _s(
            "APP_COMMIT",
            "text",
            "",
            "The git commit an image was built from. Written into the image; not set by hand",
            *_PYTHON,
            COMPOSE,
            default_note="`unknown`",
            since="2.4.0",
        ),
    ),
    _group(
        "Studio",
        _s(
            "STUDIO_MEDIA_PROVIDER",
            "choice",
            "gemini",
            "`gemini`, `dry-run` (placeholder media, no network, no cost) or `sample` (a finished "
            "film of test patterns marked SAMPLE; no key, no cost; needs `RENDER_SAMPLE_CLIPS=1`). "
            "See [Sample mode](#sample-mode). Staging and production take `gemini` only",
            ORCHESTRATOR,
            choices=("gemini", "dry-run", "sample"),
        ),
        _s(
            "STUDIO_ALLOW_SAMPLE_APPROVAL",
            "bool",
            "off",
            "`1` lets a sample film be approved and delivered. For tests only",
            ORCHESTRATOR,
            since=_NEXT,
        ),
        _s(
            "STUDIO_MONTHLY_CAP_USD",
            "text",
            "",
            "Most the studio may spend in a calendar month, across productions, writing and "
            "review calls included",
            ORCHESTRATOR,
            pattern=_AMOUNT,
            expected="an amount in USD, like 200",
            if_bad="nothing is generated until it is fixed",
            default_note="no cap",
        ),
        _s(
            "STUDIO_RATES_JSON",
            "json",
            "",
            "Planning rates for estimates. Keys: `video_per_second` (0.11, at 1080p), "
            "`xai_video_per_second` (0.25, at 1080p), `xai_video_720p_per_second` (0.14), "
            "`seedance_per_million_tokens` (11.70), "
            "`image_per_item` (0.04), `voice_per_second` (0.001), `music_per_item` (0.08), "
            "`music_per_second` (0), `sfx_per_item` (0.06), `sfx_per_second` (0.009), "
            "`qc_per_second` (0.01), `llm_flat` (1.0), `llm_per_shot` (0.15), "
            "`retake_factor` (1.5)",
            ORCHESTRATOR,
            default_note="built-in rates",
        ),
        _s(
            "STUDIO_VIDEO_ROUTES",
            "text",
            "",
            "Shot type to video provider, as `type=provider,...`. xAI routes need an "
            "xAI key, seedance routes a BytePlus key",
            ORCHESTRATOR,
            pattern=rf"{_ROUTE}(,{_ROUTE})*,?",
            expected="pairs like photoreal=gemini,animation=xai with the shot types dialogue, "
            "long, vfx, photoreal, stylized and animation",
            if_bad="the pairs that can't be read are left out",
            default_note="`dialogue`, `photoreal`, `stylized` → gemini; `long`, `vfx`, "
            "`animation` → xai, or seedance without an xAI key",
        ),
        _s(
            "STUDIO_COMPARE_TAKES",
            "choice",
            "off",
            "`off`, `sample` (first shot of each scene) or `all`: alternate takes on the second "
            "video model for Creative QC to compare. A production's `metadata.compare_models` "
            "wins",
            ORCHESTRATOR,
            choices=("off", "sample", "all"),
        ),
        _s(
            "STUDIO_COLOR_MATCH",
            "bool",
            "on",
            "Evens out small color differences between shots of one place in the render",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_ALLOW_PHRASE_ONLY_PROMPTS",
            "bool",
            "off",
            "`1` lets a prompt go to a paid provider on the phrase screen alone when no model can "
            "review it",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_ALLOW_UNREVIEWED_QC",
            "bool",
            "off",
            "`1` lets shots Creative QC could not review pass",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_BACKUP_DIR",
            "text",
            "",
            "Where backups are written inside the orchestrator container. It must be writable: an "
            "update of existing data does not start without its backup",
            ORCHESTRATOR,
            default_note="`/app/output/backups`",
        ),
        _s(
            "STUDIO_OUTPUT_HOST_ROOT",
            "text",
            "",
            "Where `/app/output` is on the PC, for the console to show. Compose sets it",
            ORCHESTRATOR,
            since="2.4.0",
        ),
        _s(
            "STUDIO_STORAGE_POLICY_JSON",
            "json",
            "",
            "Media size limits in MB per kind (`limits_mb`) and the days unused media is kept "
            "before a cleanup may delete it (`retention_days`)",
            ORCHESTRATOR,
            if_bad="the parts that can't be used keep their default, and no cleanup runs until "
            "it is fixed",
            default_note="image 25, video 512, voice 100, music 200, sfx 50, caption 5, master "
            "4096; 14 days",
        ),
        _s(
            "STUDIO_TRASH_DAYS",
            "int",
            "30",
            "Days a deleted production stays in the trash before it and its files are removed "
            "for good",
            ORCHESTRATOR,
            least=1,
            most=3650,
            if_bad="nothing in the trash is removed by itself until it is fixed",
            since=_NEXT,
        ),
        _s(
            "STUDIO_GEMINI_IMAGE_MODEL",
            "text",
            "gemini-nano-banana-2.1",
            "Image model",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_GEMINI_VIDEO_MODEL",
            "text",
            "gemini-omni-1.2-flash",
            "Video model",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_GEMINI_VOICE_MODEL",
            "text",
            "gemini-3.8-flash-tts",
            "Voice model",
            ORCHESTRATOR,
        ),
        _s("STUDIO_GEMINI_MUSIC_MODEL", "text", "lyria-3.5", "Music model", ORCHESTRATOR),
        _s(
            "XAI_API_KEY",
            "text",
            "",
            "xAI key when no vault key is sent",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "STUDIO_XAI_VIDEO_MODEL",
            "text",
            "grok-imagine-video-1.5",
            "xAI video model",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_XAI_BASE_URL",
            "text",
            "https://api.grok.com/v1",
            "Override the xAI endpoint",
            ORCHESTRATOR,
        ),
        _s(
            "SEEDANCE_API_KEY",
            "text",
            "",
            "BytePlus ModelArk key for Seedance when no vault key is sent",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "STUDIO_SEEDANCE_VIDEO_MODEL",
            "text",
            "dreamina-seedance-2-6-261215",
            "Seedance video model",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_SEEDANCE_BASE_URL",
            "text",
            "https://ark.ap-southeast.bytepluses.com/api/v3",
            "Override the BytePlus ModelArk endpoint",
            ORCHESTRATOR,
        ),
        _s(
            "ELEVENLABS_API_KEY",
            "text",
            "",
            "ElevenLabs key when no vault key is sent",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "STUDIO_ELEVENLABS_SFX_MODEL",
            "text",
            "eleven_text_to_sound_v3",
            "Sound-effects model",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_ELEVENLABS_SFX_FORMAT",
            "text",
            "mp3_44100_128",
            "Sound-effects output format",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_ELEVENLABS_BASE_URL",
            "text",
            "https://api.elevenlabs.io/v1",
            "Override the ElevenLabs endpoint",
            ORCHESTRATOR,
        ),
        _s(
            "STUDIO_SHUTDOWN_GRACE_SECONDS",
            "number",
            "45",
            "How long running work may go on after the orchestrator is told to stop. Keep it 15 s "
            "under Compose's `stop_grace_period` (60 s)",
            ORCHESTRATOR,
            least=0,
            since=_NEXT,
        ),
        _s(
            "STUDIO_JOB_LEASE_SECONDS",
            "number",
            "60",
            "How long a job counts as running without a sign of life from its process",
            ORCHESTRATOR,
            least=1,
            since=_NEXT,
        ),
        _s(
            "STUDIO_JOB_HEARTBEAT_SECONDS",
            "number",
            "10",
            "How often a process renews its jobs. Keep it well under the lease",
            ORCHESTRATOR,
            least=0.1,
            since=_NEXT,
        ),
        _s(
            "STUDIO_JOB_SWEEP_SECONDS",
            "number",
            "15",
            "How often jobs of a process that is gone are closed",
            ORCHESTRATOR,
            least=0.1,
            since=_NEXT,
        ),
        _s(
            "STUDIO_UPKEEP",
            "bool",
            "on",
            "`off` stops the scheduled upkeep: the daily backup, the weekly restore test, the "
            "pruning of old records, the emptying of the trash and the clean-up of finished "
            "films. All of it can still be started by hand",
            ORCHESTRATOR,
            since=_NEXT,
        ),
        _s(
            "STUDIO_UPKEEP_DELAY_SECONDS",
            "number",
            "180",
            "How long after a start the upkeep begins, so that a missed day is made up without "
            "slowing the start down",
            ORCHESTRATOR,
            least=0,
            since=_NEXT,
        ),
        _s(
            "STUDIO_RENDER_URL",
            "text",
            "",
            "Render worker address. Compose sets it to `http://render-worker:8090`",
            ORCHESTRATOR,
            pattern=_URL,
            expected=_IS_URL,
            if_bad="it is used as it is, and rendering fails",
        ),
        _s(
            "RENDER_WORKER_API_KEY",
            "text",
            "",
            "Shared key between the orchestrator and the render worker",
            ORCHESTRATOR,
            WORKER,
            secret=True,
        ),
    ),
    _group(
        "Render worker",
        _s(
            "RENDER_TIMEOUT_SECONDS",
            "int",
            "1800",
            "Longest render, all its FFmpeg runs together. The orchestrator waits as long as the "
            "worker says",
            WORKER,
            least=1,
        ),
        _s(
            "RENDER_QUEUE",
            "int",
            "4",
            "How many renders may wait while one is running. Further ones are told to ask again, "
            "and the orchestrator does so for up to 4 hours",
            WORKER,
            least=1,
            since=_NEXT,
        ),
        _s("RENDER_THREADS", "int", "2", "FFmpeg threads", WORKER, least=1),
        _s(
            "RENDER_SAMPLE_CLIPS",
            "bool",
            "off",
            "`1` turns on `POST /sample-clip`, the test-pattern clips of sample mode. Off, the "
            "route answers 404. Staging and production refuse it",
            WORKER,
            since=_NEXT,
        ),
        _s(
            "RENDER_MAX_INPUT_BYTES",
            "int",
            "1500000000",
            "Largest single input file",
            WORKER,
            least=1,
        ),
        _s(
            "RENDER_MAX_OUTPUT_BYTES",
            "int",
            "2000000000",
            "Largest master from a single-request render",
            WORKER,
            least=1,
        ),
        _s(
            "RENDER_MAX_JOB_BYTES",
            "int",
            "40000000000",
            "Largest total input of a staged job",
            WORKER,
            least=1,
        ),
        _s(
            "RENDER_MAX_JOB_OUTPUT_BYTES",
            "int",
            "20000000000",
            "Largest master from a staged job",
            WORKER,
            least=1,
        ),
        _s(
            "RENDER_JOB_TTL_SECONDS",
            "int",
            "21600",
            "How long staged job files are kept",
            WORKER,
            least=1,
        ),
        _s(
            "RENDER_JOBS_DIR",
            "text",
            "",
            "Where staged jobs live. Compose sets the `render-jobs` volume",
            WORKER,
            default_note="a temporary folder",
        ),
        _s(
            "RENDER_C2PA_CERT_PATH",
            "text",
            "/run/c2pa/chain.pem",
            "C2PA certificate chain; signing is on when it and the key exist",
            WORKER,
        ),
        _s("RENDER_C2PA_KEY_PATH", "text", "/run/c2pa/key.pem", "C2PA signing key file", WORKER),
        _s(
            "RENDER_C2PA_ALG",
            "choice",
            "es256",
            "C2PA signing algorithm",
            WORKER,
            choices=("es256", "es384", "ps256", "ed25519"),
            if_bad="masters are not signed",
        ),
        _s(
            "STUDIO_C2PA_DIR",
            "text",
            "./c2pa",
            "Host folder mounted at `/run/c2pa`, under `deploy/` by default",
            COMPOSE,
            DESKTOP,
        ),
        _s("RENDER_TMP_SIZE", "text", "6g", "Memory for the worker's `/tmp`", COMPOSE),
        _s("RENDER_MEM_LIMIT", "text", "3g", "Memory limit of the container", COMPOSE),
        _s("RENDER_CPUS", "text", "2.0", "CPU limit of the container", COMPOSE),
    ),
    _group(
        "Text models",
        _s(
            "LLM_PROVIDER",
            "choice",
            "",
            "The provider of the text models. Empty or `auto`: OpenAI when it is the only one "
            "with a key, else Gemini",
            ORCHESTRATOR,
            choices=("auto", "gemini", "openai", "anthropic", "ollama", "vllm"),
        ),
        _s(
            "GEMINI_API_KEY",
            "text",
            "",
            "Gemini key when no vault key is sent",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "GOOGLE_API_KEY",
            "text",
            "",
            "Other name for the Gemini key, for the provider check only",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "GEMINI_MODEL",
            "text",
            "",
            "`gemini-4-tiered` or empty: by role, flagship → `gemini-4-carbon`, advanced → "
            "`gemini-4-neon`, economy → `gemini-helium`. A model id: that model for all",
            ORCHESTRATOR,
        ),
        _s(
            "GEMINI_THINKING_LEVEL",
            "choice",
            "high",
            "Gemini thinking level",
            ORCHESTRATOR,
            choices=("minimal", "low", "medium", "high"),
        ),
        _s(
            "GEMINI_TIMEOUT_SECONDS",
            "number",
            "300",
            "Gemini call timeout",
            ORCHESTRATOR,
            least=1,
        ),
        _s(
            "GEMINI_BASE_URL",
            "text",
            "https://generativelanguage.googleapis.com/v1beta",
            "Gemini endpoint, also for the console's key test",
            ORCHESTRATOR,
            CONSOLE,
        ),
        _s(
            "GEMINI_API_BASE",
            "text",
            "https://generativelanguage.googleapis.com/v1beta",
            "Gemini endpoint for the provider check",
            ORCHESTRATOR,
        ),
        _s(
            "GEMINI_GROUNDING_ENABLED",
            "bool",
            "on",
            "Google Search grounding for Gemini calls that ask for it",
            ORCHESTRATOR,
        ),
        _s(
            "OPENAI_API_KEY",
            "text",
            "",
            "OpenAI key when no vault key is sent",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "OPENAI_MODEL",
            "text",
            "",
            "OpenAI model",
            ORCHESTRATOR,
            default_note="by the role's tier",
        ),
        _s("OPENAI_TIMEOUT_SECONDS", "number", "180", "OpenAI call timeout", ORCHESTRATOR, least=1),
        _s(
            "OPENAI_BASE_URL",
            "text",
            "https://api.openai.com/v1",
            "OpenAI endpoint, also for the console's key test",
            ORCHESTRATOR,
            CONSOLE,
        ),
        _s(
            "ANTHROPIC_API_KEY",
            "text",
            "",
            "Anthropic key when no vault key is sent",
            ORCHESTRATOR,
            secret=True,
        ),
        _s("ANTHROPIC_MODEL", "text", "", "Anthropic model", ORCHESTRATOR),
        _s(
            "ANTHROPIC_TIMEOUT_SECONDS",
            "number",
            "180",
            "Anthropic call timeout",
            ORCHESTRATOR,
            least=1,
        ),
        _s(
            "ANTHROPIC_BASE_URL",
            "text",
            "https://api.anthropic.com/v1",
            "Anthropic endpoint, also for the console's key test",
            ORCHESTRATOR,
            CONSOLE,
        ),
        _s(
            "ANTHROPIC_VERSION",
            "text",
            "2023-06-01",
            "Anthropic API version",
            ORCHESTRATOR,
            CONSOLE,
        ),
        _s("OLLAMA_BASE_URL", "text", "http://localhost:11434", "Local Ollama", ORCHESTRATOR),
        _s("OLLAMA_TIMEOUT_SECONDS", "number", "60", "Ollama call timeout", ORCHESTRATOR, least=1),
        _s("LLM_MAX_RETRIES", "int", "3", "Tries again after a passing error", ORCHESTRATOR),
        _s(
            "LLM_RETRY_BASE_SECONDS",
            "number",
            "1.0",
            "First pause before trying again; later ones grow",
            ORCHESTRATOR,
            least=0,
        ),
        _s(
            "LLM_RETRY_BUDGET_SECONDS",
            "number",
            "120",
            "No retry starts later than this after the first try",
            ORCHESTRATOR,
            least=0,
            since=_NEXT,
        ),
        _s(
            "PROMPT_GUARD_BLOCK_ENABLED",
            "bool",
            "on",
            "Whether prompts flagged as injection are blocked before they reach a model",
            ORCHESTRATOR,
        ),
        _s(
            "PROMPT_GUARD_BLOCK_LEVEL",
            "choice",
            "high",
            "Risk level at which the prompt-injection guard refuses a text",
            ORCHESTRATOR,
            choices=("low", "medium", "high", "critical"),
        ),
        _s(
            "LLM_SAFETY_BLOCK_ENABLED",
            "bool",
            "off",
            "Whether model answers flagged as unsafe are blocked instead of only noted",
            ORCHESTRATOR,
        ),
        _s(
            "PROMPT_INTEGRITY_ENFORCED",
            "bool",
            "off",
            "Refuse prompt asset files that have no integrity record (theStudio ships no prompt "
            "files)",
            ORCHESTRATOR,
        ),
        _s(
            "PROVIDER_PREFLIGHT_REQUIRED",
            "bool",
            "off",
            "`/readyz` also requires a working text model provider",
            ORCHESTRATOR,
        ),
    ),
    _group(
        "API gateway",
        _s(
            "AUTH_MODE",
            "choice",
            "api_key",
            "How callers prove who they are",
            GATEWAY,
            choices=("api_key", "hybrid", "oidc"),
            if_bad="the gateway does not start",
        ),
        _s("OIDC_ISSUER_URL", "text", "", "OIDC issuer; `AUTH_MODE=oidc` needs it", GATEWAY),
        _s(
            "OIDC_AUDIENCE",
            "text",
            "",
            "Audience a token must have. Staging and production need it with `hybrid` or `oidc`",
            GATEWAY,
        ),
        _s("OIDC_JWKS_URL", "text", "", "Where the issuer's public keys are", GATEWAY),
        _s(
            "OIDC_SHARED_SECRET",
            "text",
            "",
            "Secret for shared-key tokens",
            GATEWAY,
            secret=True,
        ),
        _s("OIDC_REQUIRED_ROLE", "text", "mutate", "Role that may change things", GATEWAY),
        _s("OIDC_OPERATOR_ROLE", "text", "observe", "Role that may look", GATEWAY),
        _s(
            "OIDC_ENFORCE_OPERATOR_ROUTES",
            "bool",
            "on",
            "Ask for a token on operator routes too. Can't be off in staging and production with "
            "`hybrid` or `oidc`",
            GATEWAY,
        ),
        _s(
            "OIDC_ROLE_CLAIMS",
            "text",
            "roles,role,permissions",
            "Token claims that carry roles",
            GATEWAY,
            empty_counts=True,
        ),
        _s(
            "OIDC_SCOPE_CLAIMS",
            "text",
            "scope,scp",
            "Token claims that carry scopes",
            GATEWAY,
            empty_counts=True,
        ),
        _s(
            "OIDC_ALLOWED_ALGORITHMS",
            "text",
            "RS256",
            "Accepted token algorithms. Never `HS256` together with a JWKS",
            GATEWAY,
        ),
        _s("OIDC_LEEWAY_SECONDS", "number", "60", "Clock tolerance", GATEWAY, least=0),
        _s("OIDC_STRICT_CLAIMS", "bool", "off", "Stricter claim checks", GATEWAY),
        _s("OIDC_REQUIRED_TENANT", "text", "", "The one allowed tenant", GATEWAY),
        _s(
            "API_RATE_LIMIT_PER_MINUTE",
            "int",
            "120",
            "Requests that change something, per caller and window",
            GATEWAY,
        ),
        _s(
            "API_READ_RATE_LIMIT_PER_MINUTE",
            "int",
            "600",
            "Requests that only read, counted apart",
            GATEWAY,
            default_note="600, or five times the other limit when that is more",
        ),
        _s(
            "RATE_LIMIT_WINDOW_SECONDS",
            "int",
            "60",
            "Length of the rate-limit window",
            GATEWAY,
            least=1,
        ),
        _s(
            "RATE_LIMIT_HMAC_KEY",
            "text",
            "",
            "Key for hashing rate-limit identities and the client address in the request log. "
            "Staging and production need it",
            GATEWAY,
            secret=True,
        ),
        _s(
            "STUDIO_MAX_REQUEST_BYTES",
            "int",
            "2097152",
            "The largest request, in bytes. Used by the gateway, the orchestrator, the render "
            "worker and the console's proxy; more gets a 413",
            GATEWAY,
            ORCHESTRATOR,
            WORKER,
            BUS,
            CONSOLE,
            least=1,
            nearest=False,
            since=_NEXT,
        ),
        _s(
            "STUDIO_MAX_SHOT_PLAN_BYTES",
            "int",
            "8388608",
            "The same for `PUT /internal/productions/{id}/shot-plan` in the orchestrator: a "
            "10-hour film's shot plan is about 3.4 MB",
            ORCHESTRATOR,
            least=1,
            nearest=False,
            since=_NEXT,
        ),
        _s(
            "CORS_ALLOW_ORIGINS",
            "text",
            "http://localhost:3200",
            "Allowed browser origins, with commas between them. No `*` in staging and production",
            GATEWAY,
            empty_counts=True,
        ),
        _s(
            "GATEWAY_STUDIO_TIMEOUT_SECONDS",
            "number",
            "600",
            "Wait for model-backed studio steps",
            GATEWAY,
            least=1,
        ),
        _s(
            "GATEWAY_MEDIA_TIMEOUT_SECONDS",
            "number",
            "120",
            "Wait for asset content",
            GATEWAY,
            least=5,
        ),
        _s(
            "GATEWAY_INTERNAL_TIMEOUT_SECONDS",
            "number",
            "10",
            "Wait for other internal calls",
            GATEWAY,
            least=1,
        ),
        _s(
            "GATEWAY_TRUST_PROXY_HEADERS",
            "bool",
            "off",
            "Trust `X-Forwarded-*` from a reverse proxy",
            GATEWAY,
        ),
        _s(
            "GATEWAY_ADMIN_BYPASS",
            "bool",
            "off",
            "Development only: skips operator auth. Staging and production refuse it",
            GATEWAY,
        ),
        _s(
            "ORCHESTRATOR_URL",
            "text",
            "http://orchestrator:8001",
            "Where the gateway finds the orchestrator",
            GATEWAY,
            TOOLS,
            pattern=_URL,
            expected=_IS_URL,
        ),
        _s(
            "API_GATEWAY_URL",
            "text",
            "http://api-gateway:8000",
            "Where the dashboard finds the gateway",
            DASHBOARD,
            pattern=_URL,
            expected=_IS_URL,
        ),
        _s(
            "INTERNAL_MTLS_ENABLED",
            "bool",
            "off",
            "Client certificates on internal calls",
            GATEWAY,
        ),
        _s("INTERNAL_MTLS_CA_CERT", "text", "", "File of the certificate authority", GATEWAY),
        _s("INTERNAL_MTLS_CLIENT_CERT", "text", "", "File of the client certificate", GATEWAY),
        _s("INTERNAL_MTLS_CLIENT_KEY", "text", "", "File of the client key", GATEWAY),
        _s(
            "LIVE_STREAM_BLOCK_MS",
            "int",
            "5000",
            "Live update stream: longest wait for news",
            GATEWAY,
            least=1,
        ),
        _s("LIVE_STREAM_COUNT", "int", "50", "Live update stream: batch size", GATEWAY, least=1),
        _s(
            "LIVE_STREAM_KEEPALIVE_SECONDS",
            "number",
            "15",
            "Live update stream: keepalive",
            GATEWAY,
            least=1,
        ),
    ),
    _group(
        "Console",
        _s(
            "MISSION_CONTROL_ADMIN_KEY",
            "text",
            "",
            "64 hex characters; unlock key and the vault's AES-256-GCM key",
            CONSOLE,
            secret=True,
        ),
        _s(
            "MISSION_CONTROL_SESSION_SECRET",
            "text",
            "",
            "Signs the operator's session cookie",
            CONSOLE,
            secret=True,
        ),
        _s(
            "MISSION_CONTROL_SESSION_TTL_SECONDS",
            "int",
            "28800",
            "How long a session lasts",
            CONSOLE,
            least=1,
            most=604800,
            nearest=False,
        ),
        _s(
            "MISSION_CONTROL_SESSION_SECURE",
            "bool",
            "",
            "Send the session cookie over HTTPS only",
            CONSOLE,
            default_note="on in a production build",
        ),
        _s(
            "OPERATOR_SESSION_BYPASS",
            "bool",
            "off",
            "Start unlocked. `true` in the base Compose file for local use. Staging and "
            "production refuse it",
            CONSOLE,
        ),
        _s(
            "MISSION_CONTROL_BYPASS_AUTH",
            "bool",
            "off",
            "Older name of `OPERATOR_SESSION_BYPASS`",
            CONSOLE,
        ),
        _s(
            "MISSION_CONTROL_ALLOWED_HOSTS",
            "text",
            "",
            "Host names the console answers to (DNS-rebinding guard)",
            CONSOLE,
        ),
        _s(
            "MISSION_CONTROL_DESKTOP_TOKEN",
            "text",
            "",
            "Proves that a request comes from the desktop app's window. Made at every start",
            CONSOLE,
            secret=True,
        ),
        _s(
            "MISSION_API_BASE_URL",
            "text",
            "http://127.0.0.1:8200",
            "Gateway address for the console server (Compose: `http://api-gateway:8000`)",
            CONSOLE,
        ),
        _s(
            "NEXT_PUBLIC_API_BASE_URL",
            "text",
            "http://localhost:8200",
            "Gateway address for the browser",
            CONSOLE,
        ),
        _s(
            "NEXT_PUBLIC_API_PROXY_BASE_URL",
            "text",
            "",
            "Address the browser's calls go to instead of the console's own proxy",
            CONSOLE,
        ),
        _s(
            "NEXT_PUBLIC_APP_VERSION",
            "text",
            "",
            "Version shown in the console; the build writes it",
            CONSOLE,
        ),
        _s(
            "VAULT_ADMIN_KEY",
            "text",
            "",
            "Key for scripted vault access (`x-vault-admin-key`)",
            CONSOLE,
            secret=True,
        ),
        _s(
            "VAULT_DATA_PATH",
            "text",
            "",
            "File with the saved keys",
            CONSOLE,
            default_note="`~/.thestudio/vault.json`",
        ),
        _s(
            "VAULT_SLOT_TTL_DAYS",
            "number",
            "90",
            "After how many days a key is marked as due for a change. Old keys keep working "
            "unless `VAULT_ENFORCE_SLOT_TTL` is `true`",
            CONSOLE,
            least=1,
        ),
        _s(
            "VAULT_SLOT_TTL_SECONDS",
            "number",
            "0",
            "The same in seconds; above 0 it wins",
            CONSOLE,
            least=0,
        ),
        _s(
            "VAULT_SLOT_ROTATION_WARNING_DAYS",
            "number",
            "14",
            "How many days before that the console starts to say so",
            CONSOLE,
            least=1,
        ),
        _s(
            "VAULT_SLOT_ROTATION_WARNING_SECONDS",
            "number",
            "0",
            "The same in seconds; above 0 it wins",
            CONSOLE,
            least=0,
        ),
        _s("VAULT_ENFORCE_SLOT_TTL", "bool", "off", "Stop using keys that are too old", CONSOLE),
        _s("VAULT_ADDR", "text", "", "HashiCorp Vault address, to keep the keys there", CONSOLE),
        _s("VAULT_TOKEN", "text", "", "HashiCorp Vault token", CONSOLE, secret=True),
        _s("VAULT_ROLE_ID", "text", "", "HashiCorp Vault AppRole id", CONSOLE, secret=True),
        _s("VAULT_SECRET_ID", "text", "", "HashiCorp Vault AppRole secret", CONSOLE, secret=True),
        _s("VAULT_NAMESPACE", "text", "", "HashiCorp Vault namespace", CONSOLE),
        _s("VAULT_KV_MOUNT", "text", "secret", "HashiCorp Vault KV mount", CONSOLE),
        _s(
            "VAULT_KV_PREFIX",
            "text",
            "thefactory/mission-control",
            "HashiCorp Vault path of the keys",
            CONSOLE,
        ),
    ),
    _group(
        "Desktop app",
        _s(
            "STUDIO_USE_LOCAL_IMAGES",
            "bool",
            "off",
            "`1` uses the images built on this PC, whatever build they are of",
            DESKTOP,
            since="2.4.0",
        ),
        _s(
            "MISSION_CONTROL_GATEWAY_READYZ_URL",
            "text",
            "http://localhost:8200/readyz",
            "Address the app asks whether the services are ready",
            DESKTOP,
        ),
        _s(
            "MISSION_OUTPUT_ROOT",
            "text",
            "",
            "Folder with delivered films; the app sets it",
            DESKTOP,
        ),
        _s("ELECTRON_DEV", "bool", "off", "Run the app against `npm run dev`", DESKTOP),
        _s("ELECTRON_E2E", "bool", "off", "The app runs under Playwright", DESKTOP),
        _s(
            "MISSION_OUTPUT_HOST_ROOT",
            "text",
            "../output",
            "Host folder mounted at `/app/output`; the app sets it",
            COMPOSE,
            DESKTOP,
        ),
        _s(
            "COMPOSE_PROFILES",
            "text",
            "",
            "Optional parts to run: `tracing` (Jaeger), `dashboard` (the old status page)",
            COMPOSE,
            DESKTOP,
        ),
        _s("COMPOSE_PROJECT_DIR", "text", "", "The app's `deploy` folder; it sets it", DESKTOP),
        _s(
            "FACTORY_IMAGE_TAG",
            "text",
            "latest",
            "Release of the images; the app sets its own version at every start",
            COMPOSE,
            DESKTOP,
        ),
        _s(
            "FACTORY_IMAGE_REGISTRY",
            "text",
            "ghcr.io/kherrera6219",
            "Registry of the images",
            COMPOSE,
            DESKTOP,
        ),
    ),
    _group(
        "Orchestrator: database and messages",
        _s(
            "REDIS_URL",
            "text",
            "redis://redis:6379/0",
            "Redis. Compose makes it, with TLS, from `REDIS_PASSWORD`",
            ORCHESTRATOR,
            GATEWAY,
            BUS,
            secret=True,
        ),
        _s(
            "POSTGRES_URL",
            "text",
            "postgresql://postgres:postgres@postgres:5432/ulr",
            "PostgreSQL, usually through PgBouncer. The studio's limited account; Compose makes "
            "it from `POSTGRES_APP_USER` (`studio_app`) and `POSTGRES_APP_PASSWORD`",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "MIGRATION_POSTGRES_URL",
            "text",
            "",
            "Direct PostgreSQL URL of the database's owner, for migrations (they need a session "
            "advisory lock, which PgBouncer transaction pooling drops), backups, restores, audit "
            "retention and the limited account's rights. Empty: one account does everything, "
            "with a warning",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "DB_POOL_MIN_SIZE",
            "int",
            "2",
            "Fewest open database connections",
            ORCHESTRATOR,
            least=0,
        ),
        _s(
            "DB_POOL_MAX_SIZE", "int", "10", "Most open database connections", ORCHESTRATOR, least=1
        ),
        _s(
            "INTAKE_STREAM",
            "text",
            "missions.intake",
            "Redis stream of new work, shown by the health check (a theFactory leftover)",
            GATEWAY,
        ),
        _s(
            "STATE_STREAM",
            "text",
            "missions.state",
            "Redis stream for heartbeats and studio events (the name is a theFactory leftover)",
            ORCHESTRATOR,
            GATEWAY,
        ),
        _s("MAX_STREAM_LEN", "int", "20000", "Stream length cap", ORCHESTRATOR, BUS),
        _s(
            "INTAKE_TOPIC",
            "text",
            "intake.feature_contract.created",
            "Topic of new work",
            GATEWAY,
        ),
        _s(
            "EVENT_SCHEMA_PATH",
            "text",
            "",
            "Envelope schema",
            ORCHESTRATOR,
            default_note="`schemas/event.envelope.schema.json`",
        ),
        _s(
            "TOPICS_PATH",
            "text",
            "",
            "Topic list",
            ORCHESTRATOR,
            default_note="`protocol/topics.yaml`",
        ),
        _s(
            "PROTOCOL_BUS_URL",
            "text",
            "http://protocol-bus-mcp:8090",
            "Protocol bus",
            ORCHESTRATOR,
            pattern=_URL,
            expected=_IS_URL,
        ),
        _s(
            "PROTOCOL_BUS_API_KEY",
            "text",
            "",
            "Protocol bus key",
            ORCHESTRATOR,
            secret=True,
            default_note="as `MCP_API_KEY`",
        ),
        _s("PROTOCOL_BUS_CONSUMER_ENABLED", "bool", "on", "Start the consumer", ORCHESTRATOR),
        _s(
            "AGENT_AUTOFILL_NON_POD_HEARTBEATS",
            "bool",
            "on",
            "Write heartbeats for the roles that have no process of their own",
            ORCHESTRATOR,
        ),
        _s(
            "AGENT_HEARTBEAT_INTERVAL_SECONDS",
            "number",
            "5",
            "Heartbeat rate",
            ORCHESTRATOR,
            least=2,
        ),
        _s(
            "AGENT_HEARTBEAT_STALE_SECONDS",
            "int",
            "45",
            "When a role counts as stale",
            ORCHESTRATOR,
            least=10,
        ),
        _s(
            "ALERT_ACK_TTL_SECONDS",
            "int",
            "86400",
            "How long an acknowledged alert stays quiet",
            ORCHESTRATOR,
            least=1,
        ),
        _s(
            "AUDIT_RETENTION_DAYS",
            "int",
            "90",
            "Retention for audit tables (`make prune-audit`)",
            ORCHESTRATOR,
            TOOLS,
            least=1,
        ),
    ),
    _group(
        "Object storage",
        _s("OBJECT_STORAGE_ENABLED", "bool", "on", "Media goes to the object store", ORCHESTRATOR),
        _s(
            "OBJECT_STORAGE_ENDPOINT",
            "text",
            "http://object-store:9000",
            "S3 endpoint (SeaweedFS in Compose). Set but empty: no object store",
            ORCHESTRATOR,
            GATEWAY,
            empty_counts=True,
        ),
        _s(
            "OBJECT_STORAGE_ACCESS_KEY",
            "text",
            "",
            "Name the studio uses at the object store. Staging and production refuse the default "
            "of the Compose file",
            ORCHESTRATOR,
        ),
        _s(
            "OBJECT_STORAGE_SECRET_KEY",
            "text",
            "",
            "Its password",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "OBJECT_STORAGE_BUCKET",
            "text",
            "mission-audit-artifacts",
            "Bucket (named by theFactory; kept so existing data stays readable)",
            ORCHESTRATOR,
        ),
        _s("OBJECT_STORAGE_REGION", "text", "us-east-1", "Region", ORCHESTRATOR),
        _s(
            "OBJECT_STORAGE_TIMEOUT_SECONDS",
            "number",
            "5.0",
            "Wait for the object store",
            ORCHESTRATOR,
            least=1,
        ),
        _s(
            "OBJECT_STORAGE_LEGAL_HOLD_ON_FAIL",
            "bool",
            "on",
            "Make a new bucket so that files in it can be locked (Object Lock)",
            ORCHESTRATOR,
        ),
        _s("OBJECT_STORAGE_FORCE_PATH_STYLE", "bool", "on", "Path-style URLs", ORCHESTRATOR),
        _s(
            "OBJECT_STORAGE_REQUIRE_TLS",
            "bool",
            "off",
            "Refuse non-TLS endpoints (the production overlay sets it)",
            ORCHESTRATOR,
        ),
    ),
    _group(
        "Keys between the services",
        _s(
            "ORCHESTRATOR_ADMIN_API_KEY",
            "text",
            "",
            "Roles `admin`, `mutate`, `internal`, `read`",
            ORCHESTRATOR,
            GATEWAY,
            CONSOLE,
            TOOLS,
            secret=True,
        ),
        _s(
            "INTERNAL_SERVICE_API_KEY",
            "text",
            "",
            "The gateway's own key: roles `worker`, `mutate`, `internal`, `read`, `maintenance`",
            ORCHESTRATOR,
            GATEWAY,
            CONSOLE,
            TOOLS,
            secret=True,
        ),
        _s(
            "ORCHESTRATOR_READONLY_API_KEY",
            "text",
            "",
            "Role `read`",
            ORCHESTRATOR,
            GATEWAY,
            secret=True,
        ),
        _s(
            "ORCHESTRATOR_API_KEYS",
            "text",
            "",
            "More keys: `key=role1,role2` entries separated by `;`",
            ORCHESTRATOR,
            GATEWAY,
            secret=True,
        ),
        _s(
            "AGENT_SERVICE_KEY_MODE",
            "choice",
            "shared",
            "`strict` requires a key per role; see "
            "[AGENT_SERVICE_KEY_ISOLATION.md](AGENT_SERVICE_KEY_ISOLATION.md)",
            ORCHESTRATOR,
            choices=("shared", "strict"),
        ),
        _s(
            "AGENT_SERVICE_API_KEYS",
            "text",
            "",
            "Per-role service keys in one value",
            ORCHESTRATOR,
            secret=True,
        ),
        _s(
            "AGENT_SERVICE_KEY_FILE",
            "text",
            "",
            "JSON file of role id to key, read again at every use",
            ORCHESTRATOR,
        ),
        _s(
            "APPROVAL_HMAC_SECRET",
            "text",
            "",
            "Seals and signs the activity log. Keep it: after a change, older entries can no "
            "longer be proven complete. Not set: `INTERNAL_SERVICE_API_KEY` is used. Staging and "
            "production need it",
            ORCHESTRATOR,
            secret=True,
            default_note="made by the installer",
        ),
        _s(
            "ARTIFACT_SIGNING_KEY_SOURCE",
            "choice",
            "auto",
            "Where the signing key is: `auto`, `protected` or `mounted`. Production needs "
            "`mounted`",
            ORCHESTRATOR,
            choices=("auto", "protected", "mounted"),
            if_bad="nothing is signed",
        ),
        _s("ARTIFACT_SIGNING_KEY_PATH", "text", "", "File of the signing key", ORCHESTRATOR),
        _s(
            "ARTIFACT_SIGNING_KEY_FILE",
            "text",
            "./.local/secrets/artifact-signing-key.pem",
            "Host file the production overlay mounts as the signing key",
            COMPOSE,
        ),
    ),
    _group(
        "Protocol bus",
        _s(
            "MCP_API_KEY",
            "text",
            "",
            "Key of the protocol bus. Not set: a new one at every start, which staging and "
            "production refuse",
            BUS,
            ORCHESTRATOR,
            secret=True,
        ),
        _s("MCP_PORT", "int", "8090", "Port", BUS, least=1, most=65535),
        _s("MAX_MESSAGE_BYTES", "int", "1048576", "Largest message", BUS),
        _s("MAX_RECIPIENTS", "int", "32", "Most recipients of one message", BUS),
        _s("MCP_BACKPRESSURE_LIMIT", "int", "10000", "Longest queue before a 503", BUS),
        _s(
            "MCP_DEDUP_TTL_SECONDS",
            "int",
            "300",
            "How long a message is recognized as a copy",
            BUS,
        ),
        _s(
            "MESSAGE_DEDUP_TTL_SECONDS",
            "int",
            "300",
            "Older name of `MCP_DEDUP_TTL_SECONDS`",
            BUS,
        ),
        _s("MCP_REPLAY_TTL_SECONDS", "int", "300", "Replay window", BUS, least=1),
        _s("MCP_MESSAGE_TTL_SECONDS", "int", "3600", "Message lifetime", BUS),
        _s("AGENT_HMAC_SIGNING_ENABLED", "bool", "off", "Signed agent messages", BUS),
        _s("AGENT_HMAC_MAX_AGE_SECONDS", "int", "60", "Oldest accepted signature", BUS),
    ),
    _group(
        "Observability",
        _s(
            "LOG_LEVEL",
            "choice",
            "INFO",
            "The request log and the activity log's own lines are written at every level",
            *_PYTHON,
            choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
        ),
        _s("LOG_FORMAT", "choice", "plain", "Log lines", *_PYTHON, choices=("plain", "json")),
        _s(
            "OTEL_TRACING_ENABLED",
            "bool",
            "on",
            "Tracing to Jaeger; see [TRACING.md](TRACING.md)",
            *_TRACING,
        ),
        _s(
            "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            "text",
            "http://jaeger:4318/v1/traces",
            "Where traces go",
            *_TRACING,
        ),
        _s(
            "OTEL_SAMPLING_RATIO",
            "number",
            "0.1",
            "Share of requests that are traced",
            ORCHESTRATOR,
            GATEWAY,
            least=0,
            most=1,
        ),
        _s(
            "PAGER_WEBHOOK_URL",
            "text",
            "",
            "Where Alertmanager sends alerts; it does not start without a real address",
            COMPOSE,
        ),
        _s("GRAFANA_ADMIN_USER", "text", "", "Grafana user", COMPOSE),
        _s("GRAFANA_ADMIN_PASSWORD", "text", "", "Grafana password", COMPOSE, secret=True),
    ),
    _group(
        "Docker Compose",
        _s("REDIS_PASSWORD", "text", "", "Redis password", COMPOSE, secret=True),
        _s("POSTGRES_USER", "text", "postgres", "The database's owner", COMPOSE),
        _s("POSTGRES_PASSWORD", "text", "", "The owner's password", COMPOSE, secret=True),
        _s(
            "POSTGRES_APP_USER",
            "text",
            "studio_app",
            "The running studio's limited account",
            COMPOSE,
            since=_NEXT,
        ),
        _s(
            "POSTGRES_APP_PASSWORD",
            "text",
            "",
            "Its password",
            COMPOSE,
            secret=True,
            since=_NEXT,
        ),
        _s("POSTGRES_DB", "text", "ulr", "Database name", COMPOSE),
        _s("PGBOUNCER_PORT", "int", "5432", "PgBouncer's port in the network", COMPOSE),
        _s("API_GATEWAY_HOST_BIND", "text", "127.0.0.1", "Address the gateway opens on", COMPOSE),
        _s(
            "API_GATEWAY_HOST_PORT",
            "int",
            "8200",
            "The gateway's port on this PC",
            COMPOSE,
            DESKTOP,
        ),
        _s(
            "MISSION_CONTROL_HOST_BIND",
            "text",
            "127.0.0.1",
            "Address the console opens on",
            COMPOSE,
        ),
        _s("MISSION_CONTROL_HOST_PORT", "int", "3200", "The console's port on this PC", COMPOSE),
        *(
            setting
            for prefix, port, about in (
                ("REDIS", "6480", "Redis"),
                ("POSTGRES", "5533", "PostgreSQL"),
                ("ORCHESTRATOR", "8201", "Orchestrator"),
                ("DASHBOARD", "8280", "Dashboard"),
                ("MCP", "8202", "Protocol bus"),
                ("OBJECT_STORE", "9100", "Object store"),
                ("JAEGER_UI", "16786", "Jaeger"),
                ("OTLP_GRPC", "4417", "OTLP over gRPC"),
                ("OTLP_HTTP", "4418", "OTLP over HTTP"),
            )
            for setting in (
                _s(
                    f"{prefix}_HOST_BIND",
                    "text",
                    "127.0.0.1",
                    f"{about}: address it opens on, with the ports overlay",
                    COMPOSE,
                ),
                _s(
                    f"{prefix}_HOST_PORT",
                    "int",
                    port,
                    f"{about}: port on this PC, with the ports overlay",
                    COMPOSE,
                ),
            )
        ),
        _s(
            "PGBOUNCER_HOST_PORT",
            "int",
            "5534",
            "PgBouncer: port on this PC, with the ports overlay",
            COMPOSE,
        ),
        _s("APP_OOM_SCORE_ADJ", "int", "-500", "Out-of-memory score of the services", COMPOSE),
        _s(
            "DATA_SERVICE_OOM_SCORE_ADJ",
            "int",
            "-850",
            "Out-of-memory score of the databases",
            COMPOSE,
        ),
        _s(
            "FACTORY_REDIS_CERTS",
            "text",
            "./.local/redis-certs",
            "Folder with Redis' certificates",
            COMPOSE,
            DESKTOP,
        ),
        _s(
            "FACTORY_POSTGRES_CERTS",
            "text",
            "./.local/postgres-certs",
            "Folder with PostgreSQL's certificates",
            COMPOSE,
            DESKTOP,
        ),
    ),
    _group(
        "Scripts and tests",
        _s(
            "STUDIO_LIVE_MEDIA_TESTS",
            "bool",
            "off",
            "`1` runs the live provider tests (costs money)",
            TOOLS,
        ),
        _s("STUDIO_LOAD_API_KEY", "text", "", "Key for the load test", TOOLS, secret=True),
        _s(
            "STUDIO_PG_TEST_DSN",
            "text",
            "",
            "PostgreSQL for the tests that need a real one",
            TOOLS,
            secret=True,
        ),
        _s(
            "STUDIO_SPEND_RACE_ROUNDS",
            "int",
            "",
            "Rounds of the spending race test",
            TOOLS,
            since="2.4.0",
        ),
        _s("LIVE_STACK_ENABLED", "bool", "off", "Run the tests against a running stack", TOOLS),
        _s(
            "LIVE_COMPOSE_FILE",
            "text",
            "deploy/docker-compose.yaml",
            "The Compose file of that stack",
            TOOLS,
        ),
        _s("LIVE_GATEWAY_URL", "text", "http://127.0.0.1:8200", "Its gateway", TOOLS),
        _s("LIVE_ORCHESTRATOR_URL", "text", "http://127.0.0.1:8201", "Its orchestrator", TOOLS),
        _s("LIVE_INTERNAL_SERVICE_API_KEY", "text", "", "Its internal key", TOOLS, secret=True),
        _s("LIVE_HTTP_TIMEOUT_SECONDS", "number", "30", "Wait for an answer", TOOLS),
        _s(
            "LIVE_ENABLE_DISRUPTION_TESTS",
            "bool",
            "off",
            "Also run the tests that stop its services",
            TOOLS,
        ),
    ),
)

SETTINGS: Final[dict[str, Setting]] = {s.name: s for group in _ALL for s in group}
GROUPS: Final[tuple[str, ...]] = tuple(group[0].group for group in _ALL)

# Names made from a role: a service key per studio role, a signing secret per agent.
FAMILIES: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"STUDIO_\d{2}_[A-Z0-9_]+_SERVICE_API_KEY"),
    re.compile(r"AGENT_\d{2}_[A-Z0-9_]+_SERVICE_API_KEY"),
    re.compile(r"AGENT_HMAC_SECRET_[A-Z0-9_]+"),
)

# Settings of earlier versions that nothing reads any more, with the version that dropped
# them. The desktop app takes them out of an installed ``backend.env``.
RETIRED: Final[dict[str, str]] = dict.fromkeys(
    (
        "ANTHROPIC_API_KEY_ARCH",
        "ANTHROPIC_API_KEY_JS",
        "ANTHROPIC_API_KEY_PY",
        "ANTHROPIC_API_KEY_TS",
        "API_GATEWAY_PORT",
        "APPROVAL_TTL_SECONDS",
        "AUTO_TRANSITION_ENABLED",
        "DASHBOARD_PORT",
        "DB_NAME_KNOWLEDGE_LAKE",
        "DB_NAME_LOGICNODE_REGISTRY",
        "DB_NAME_MODEL_STORE",
        "DB_NAME_STATE_GRAPH",
        "DB_NAME_TRACEABILITY_LEDGER",
        "DEFAULT_EVENT_PRIORITY",
        "DEMO_API_KEY",
        "EVENT_DRIVEN_CONTROL_PLANE_ENABLED",
        "FACTORY_DATA_ROOT",
        "GEMINI_THINKING_BUDGET",
        "MISSION_CONSUMER_GROUP",
        "MISSION_CONSUMER_NAME",
        "OBJECT_STORAGE_PREFIX",
        "OBJECT_STORAGE_RETENTION_DAYS",
        "ORCHESTRATOR_INTERNAL_BASE_URL",
        "ORCHESTRATOR_PORT",
        "ORCHESTRATOR_PRODUCER",
        "SERVICE_API_KEY",
        "STATE_TOPIC_COMPLETE",
        "STATE_TOPIC_FAILED",
        "STATE_TOPIC_QUEUED",
        "STATE_TOPIC_RUNNING",
        "STATE_TOPIC_VERIFIED",
        "STUDIO_MODE",
        "TRANSITION_STEP_SECONDS",
    ),
    _NEXT,
)


def is_known(name: str) -> bool:
    """Whether theStudio reads a setting of this name."""
    return name in SETTINGS or any(family.fullmatch(name) for family in FAMILIES)
