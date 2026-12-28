# Step 02 — Environment and Secrets

Document number: TS-1.03
Document version: 2.5
Last updated: 2026-12-26
Status: Canonical
Audience: Operators and developers

This step creates `.env` from `.env.example`, replaces every `CHANGE_ME_*` placeholder with
a random secret, and picks the text model provider. Media provider keys (Gemini, xAI,
ElevenLabs) go in the console vault in Step 05, not in `.env`.

---

## 1. One rule before you edit `.env`

**Never put a `#` comment on the same line as a value.** Docker Compose reads everything
after `=` as the value, so `ENVIRONMENT=development # local` sets `ENVIRONMENT` to
`development # local`. Put comments on their own line. `scripts/check_env.py` refuses such
lines. It also names a value that can't be used and a `STUDIO_…` name that does not exist, with the
one you probably meant.

## 2. Create `.env` and fill in the secrets

```powershell
Copy-Item .env.example .env      # Windows
cp .env.example .env             # macOS / Linux
```

Some secrets must match each other:

| Family | Variables that must share one value | Why |
|---|---|---|
| PostgreSQL owner | `POSTGRES_PASSWORD` and the password inside `MIGRATION_POSTGRES_URL` | Migrations, backups and restores |
| PostgreSQL studio account | `POSTGRES_APP_PASSWORD` and the password inside `POSTGRES_URL` | The running studio and PgBouncer; must differ from the owner's |
| Redis | `REDIS_PASSWORD` and the password inside `REDIS_URL` | Redis `requirepass` and every client |
| Protocol bus | `MCP_API_KEY` (and `PROTOCOL_BUS_API_KEY` if you set it) | The orchestrator falls back to `MCP_API_KEY` when `PROTOCOL_BUS_API_KEY` is empty |
| Console vault | `MISSION_CONTROL_ADMIN_KEY` | Must be exactly 64 hex characters: it is the AES-256-GCM key for the vault file |

One pair must differ: the key before `=mutate,read` in `ORCHESTRATOR_API_KEYS` gets only those
roles, so it can't be `INTERNAL_SERVICE_API_KEY`. The orchestrator would refuse the gateway.

This script fills every placeholder with a fresh 32-byte hex secret and keeps the families
in step. Save it outside the repository (for example as `fill_env.py` in your home folder)
and run it from the repository root:

```python
import secrets
from pathlib import Path

fam = {
    k: secrets.token_hex(32)
    for k in [
        "pg",
        "pg_app",
        "redis",
        "obj",
        "grafana",
        "internal",
        "mc_admin",
        "mc_session",
        "vault",
        "orch_admin",
        "orch_ro",
        "mcp",
        "operator",
        "approval",
        "rate",
        "render",
    ]
}
pg_url = (
    "postgresql://{}@postgres:5432/ulr"
    "?sslmode=verify-full&sslrootcert=deploy/.local/postgres-certs/ca.crt"
)
overrides = {
    "POSTGRES_PASSWORD": fam["pg"],
    "POSTGRES_APP_PASSWORD": fam["pg_app"],
    "POSTGRES_URL": pg_url.format(f"studio_app:{fam['pg_app']}"),
    "MIGRATION_POSTGRES_URL": pg_url.format(f"postgres:{fam['pg']}"),
    "REDIS_PASSWORD": fam["redis"],
    "REDIS_URL": (
        f"rediss://:{fam['redis']}@redis:6380/0"
        "?ssl_cert_reqs=required&ssl_ca_certs=deploy/.local/redis-certs/ca.crt"
    ),
    "OBJECT_STORAGE_SECRET_KEY": fam["obj"],
    "GRAFANA_ADMIN_USER": "studio-admin",
    "GRAFANA_ADMIN_PASSWORD": fam["grafana"],
    "MISSION_CONTROL_ADMIN_KEY": fam["mc_admin"],
    "MISSION_CONTROL_SESSION_SECRET": fam["mc_session"],
    "VAULT_ADMIN_KEY": fam["vault"],
    "ORCHESTRATOR_ADMIN_API_KEY": fam["orch_admin"],
    "ORCHESTRATOR_READONLY_API_KEY": fam["orch_ro"],
    "INTERNAL_SERVICE_API_KEY": fam["internal"],
    "ORCHESTRATOR_API_KEYS": f"{fam['operator']}=mutate,read",
    "MCP_API_KEY": fam["mcp"],
    "RATE_LIMIT_HMAC_KEY": fam["rate"],
    "RENDER_WORKER_API_KEY": fam["render"],
}
path = Path(".env")
out = []
for raw in path.read_text(encoding="utf-8").splitlines():
    key = raw.split("=", 1)[0].strip()
    if "=" in raw and not raw.lstrip().startswith("#") and key in overrides:
        out.append(f"{key}={overrides[key]}")
    else:
        out.append(raw)
path.write_text("\n".join(out) + "\n", encoding="utf-8")
```

```powershell
.\.venv\Scripts\python $HOME\fill_env.py     # Windows
.venv/bin/python ~/fill_env.py               # macOS / Linux
```

An `.env` from an earlier version needs nothing: `make up` and `start_app.bat` add a password that
is missing (`check_env.py --fill`), and an existing database takes over a changed one by itself.

## 3. Text model provider

Writing, review, QC and the Producer chat use the text model provider in `LLM_PROVIDER`.
You can also change it later in **Settings → Primary LLM Provider**. The key can go in
`.env` or, better, in the console vault (Step 05).

### Default: Gemini, tiered by role

```env
LLM_PROVIDER=gemini
GEMINI_MODEL=gemini-4-tiered
```

With `gemini-4-tiered`, each studio role gets a model by its tier in
`studio/roster.py` (`STUDIO_MODEL_TIER`):

| Tier | Model | Roles |
|---|---|---|
| flagship (8) | `gemini-4-carbon` | Director, Script Editor, Art Reviewer, Continuity Reviewer, Mix Reviewer, Legal and Clearances, Safety, Creative QC |
| advanced (17) | `gemini-4-neon` | Producer, Head Writer and the writers, Production Designer and the designers, Storyboard Artist, Director of Photography, shot specialists, Performance, VFX, Editor |
| economy (13) | `gemini-helium` | Post Supervisor, Voice, Composer, Sound Effects, Colorist, Titles, Line Producer, Archivist, Version Keeper, Render Wrangler, Technical QC, Packager, Audience Analyst |

The same Gemini API key also drives the media adapters (Omni, Nano Banana, Gemini TTS, Lyria).

### OpenAI or Anthropic for text

```env
LLM_PROVIDER=openai
OPENAI_MODEL=gpt-6.1-terrea
```

```env
LLM_PROVIDER=anthropic
ANTHROPIC_MODEL=claude-opus-5-5
```

Media generation still needs a Gemini key (or `STUDIO_MEDIA_PROVIDER=dry-run`).

### Local text model

```env
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://host.docker.internal:11434
```

Only the text roles run locally; video, image, voice and music generation have no local
provider.

## 4. Studio settings worth knowing now

These are near the end of `.env.example`; most are commented out until you need them. The full list is in
[`../SETTINGS_REFERENCE.md`](../SETTINGS_REFERENCE.md).

| Setting | Default | What it does |
|---|---|---|
| `STUDIO_MEDIA_PROVIDER` | `gemini` | `dry-run` makes placeholder media at no cost |
| `STUDIO_MONTHLY_CAP_USD` | unset (no monthly cap) | Most the studio may spend in a calendar month, writing and review included |
| `STUDIO_COMPARE_TAKES` | `off` | `sample` or `all` makes alternate takes on a second video model for Creative QC to compare |
| `STUDIO_COLOR_MATCH` | `1` | Evens out small color differences between shots of one place in the render; `0` turns it off |
| `STUDIO_VIDEO_ROUTES` | dialogue, photoreal, stylized on Gemini; long, VFX, animation on xAI | Which video model gets which shot type (xAI only with an xAI key) |
| `RENDER_WORKER_API_KEY` | placeholder | Shared by the orchestrator and the render worker (the script above fills it) |

## 5. Check `.env`

```powershell
.\.venv\Scripts\python scripts/check_env.py      # Windows
.venv/bin/python scripts/check_env.py            # macOS / Linux
```

It must print `env OK`. It fails on leftover `CHANGE_ME_*` values, inline comments, short
secrets and families that do not match.

## Checklist

- [ ] `.env` created, no `CHANGE_ME_*` left
- [ ] PostgreSQL, Redis and internal-service families match
- [ ] `LLM_PROVIDER` chosen
- [ ] `scripts/check_env.py` prints `env OK`

**Next step:** [Step 03 — TLS certificates](03-tls-certificates.md)
