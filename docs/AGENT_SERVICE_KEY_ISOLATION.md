# Role Service Keys

Document number: TS-4.09
Document version: 2.2
Last updated: 2026-12-28
Status: Canonical
Audience: Maintainers, operators, and security reviewers

theFactory gave each of its worker containers its own service key, so one compromised
worker couldn't act as another. theStudio runs all 38 roles inside the orchestrator, so no
role calls the orchestrator over HTTP and **no role sends a service key today**. The key
machinery is kept so an external worker (for example a future out-of-process render or
review service) can get a scoped identity. theFactory's version of this document is at
`docs/archive/factory-era/AGENT_SERVICE_KEY_ISOLATION_FACTORY_2026-04-15.md`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).

Not to be confused with **provider keys** (Gemini, xAI, BytePlus, ElevenLabs, OpenAI, Anthropic),
which are stored per role slot in the console vault as `STUDIO-NN-…-API-KEY`; see
[setup/02-environment-and-secrets.md](setup/02-environment-and-secrets.md).

## How keys are configured

`shared_runtime/agent_keys.configured_agent_service_key_map` collects keys from three
places, keeping only ids in the studio roster:

| Source | Example |
|---|---|
| One variable per role | `STUDIO_02_DIRECTOR_SERVICE_API_KEY=…` |
| A mapping | `AGENT_SERVICE_API_KEYS=STUDIO-02-DIRECTOR=key-a;STUDIO-26-EDITOR=key-b` |
| A key file | `AGENT_SERVICE_KEY_FILE=/run/secrets/agent-keys.env` |

Generate a local, git-ignored file with a strong key per role:

```bash
python scripts/generate_agent_service_keys.py      # writes .env.agent-service-keys.local
```

## What a key can do

The orchestrator adds every configured role key to its key map with the roles `worker`,
`mutate`, `internal` and `read` (`Settings.api_key_roles`). The key does not yet bind the
caller to that role's own work; any role key can call any internal route.

## Modes

`AGENT_SERVICE_KEY_MODE` is `shared` (default) or `strict`. The production overlay sets
`strict`. Today the orchestrator only logs a security warning when production runs in
`shared` mode. `enforce_production_service_auth_config` in `agent_keys.py`, which fails
closed on shared mode, placeholder keys or weak keys, is not called by any service yet.

## Key strength

`validate_key_strength` warns on keys that are too short or have low entropy, and a list
of placeholder values (`change-me`, `dev-key` and the like) is rejected wherever the production
check runs. Use the generator script or `openssl rand -hex 32`.
