# theStudio Console

Document number: TS-1.12
Document version: 2.6
Last updated: 2026-12-28
Status: Canonical

The console is theStudio's Next.js 16 operator app, also packaged as the Electron desktop
app "theStudio Console". The folder keeps theFactory's name (`apps/mission-control`) and
several identifiers still say "Mission Control" or "factory"; the product is the studio
console.

## Responsibilities

- Talk to the Producer, lock the brief and approve the estimate.
- Edit the storyboard, pick a look, add own pictures and reuse the cast of earlier films.
- Show the script and shot board, run the production, and watch progress, the draft and the cost.
- Screen cuts (shot timeline, AI label) and approve or send notes.
- Edit the cut, change a clip, make other languages, export for editors, and suggest titles and
  hashtags.
- Show the 38-role crew, protocol bus activity, alerts, audit log and data-plane status.
- Store provider keys in the encrypted vault (Gemini, per-role keys, `XAI-API-KEY` for Grok
  Imagine, `SEEDANCE-API-KEY` for Seedance, `ELEVENLABS-API-KEY` for sound effects).

## Run Locally

```bash
npm ci
npm run dev        # http://localhost:3200 against the gateway on :8200
npm run lint       # tsc, then ESLint
npm test           # Vitest
npm run test:coverage  # Vitest with the coverage limits CI uses
npm run test:e2e   # Playwright, needs a running stack
npm run test:e2e:live   # makes a film on a running stack in sample mode; build first
```

`npm run dev`, `npm run build` and `npm run start` set `NEXT_BUILD_TARGET=docker`, which
keeps the server routes (`/api/gateway/[...path]`, `/api/vault`, `/api/session/*`).
`npm run electron:package` sets `NEXT_BUILD_TARGET=electron` and builds Next's standalone
server, which the desktop app starts on localhost port 47731. After a gateway route change,
run `npm run gen:api` to regenerate the typed client.

## Pages

| Route | What it does |
|---|---|
| `/` | The box to start a production, cuts waiting to be screened, production counts, service health |
| `/dashboard` | Redirects to `/` |
| `/productions` | Productions list, monthly spend and a new production |
| `/productions/detail?id=…` | Conversation with the Producer beside the live brief, look and cast; after the lock, the Producer's update, storyboard, draft, shot board, creative plan, progress, cost and assets |
| `/screening` | Screening room with a shot timeline, AI label, approve or notes, titles and hashtags, the timeline editor and other languages |
| `/agents` | The crew, with persona detail |
| `/protocol-bus` | Protocol and event monitor |
| `/health` | What is wrong and what to do; services, disk, backups, work, spending and errors |
| `/alerts` | System alerts |
| `/audit` | Activity log |
| `/databases` | Data-plane status |
| `/settings` | Color mode, runtime, vault slots and media providers |

## Design

The look and the wording are described in
[docs/DESIGN_SYSTEM.md](../../docs/DESIGN_SYSTEM.md). Colors, type and shape come from
`assets/design-tokens/tokens.css`; run `npm run tokens:sync` after changing it.

## Server Routes

| Route | Purpose |
|---|---|
| `/api/gateway/[...path]` | Proxies to the gateway with the server-side key, with SSRF, traversal and origin guards |
| `/api/vault` | GET slot metadata, POST a slot secret with provider and model, DELETE a slot |
| `/api/vault/test` | Check a provider key |
| `/api/session/unlock`, `/api/session/logout` | Operator session for locked deployments |

## Environment

| Variable | Purpose |
|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | Gateway URL (default `http://localhost:8200`) |
| `ENVIRONMENT` | `development`, `desktop`, `staging` or `production`. In the last two the console does not start with the bypass, without `MISSION_CONTROL_ADMIN_KEY`, or with a value it can't use |
| `OPERATOR_SESSION_BYPASS` | `true` in the local profile: console starts unlocked (`MISSION_CONTROL_BYPASS_AUTH` is a legacy alias) |
| `MISSION_CONTROL_ALLOWED_HOSTS` | Extra hostnames accepted besides loopback; under the bypass any other `Host` gets `421` |
| `MISSION_CONTROL_ADMIN_KEY` | Vault encryption key (64 hex chars, AES-256-GCM) and admin key for locked profiles |
| `MISSION_CONTROL_SESSION_SECRET`, `MISSION_CONTROL_SESSION_TTL_SECONDS`, `MISSION_CONTROL_SESSION_SECURE` | Operator session signing, lifetime and secure cookies |
| `VAULT_ADMIN_KEY` | Break-glass `x-vault-admin-key` header for scripted `/api/vault` access |
| `VAULT_DATA_PATH` | Local vault file (default `~/.thestudio/vault.json`; keys are carried over once from the old `~/.thefactory/vault.json`) |
| `VAULT_SLOT_TTL_DAYS`, `VAULT_SLOT_ROTATION_WARNING_DAYS`, `VAULT_ENFORCE_SLOT_TTL` | Key expiry and rotation warnings |
| `VAULT_ADDR` with `VAULT_TOKEN` or `VAULT_ROLE_ID` and `VAULT_SECRET_ID`; `VAULT_NAMESPACE`, `VAULT_KV_MOUNT`, `VAULT_KV_PREFIX` | Optional HashiCorp Vault KV backend instead of the local file |

The settings are defined in `shared_runtime/settings_catalog.py`. `app/lib/server/config.ts` is the
only file that reads them, from the generated `app/lib/settings-catalog.json`; `instrumentation.ts`
checks them at the start.

## Security Notes

- TypeScript strict mode; CSP from `app/layout.tsx` and security headers from
  `next.config.mjs`.
- `proxy.ts` (logic in `app/lib/server/request-origin-guard.ts`) runs before every route:
  non-loopback `Host` under the bypass gets `421`; cross-site requests and foreign `Origin`
  headers on unsafe methods get `403`. This stops other web pages from driving the unlocked
  local console through DNS rebinding or CSRF.
- The desktop app sends a per-launch random `X-Desktop-Auth` token to its embedded server.
- The vault file is written with `0o600` permissions in a `0o700` folder.

## Related Backend Endpoints

- `GET/POST /v1/productions` and the `/v1/productions/{id}/...` steps
- `GET /v1/studio/spend`, `GET /v1/studio/providers`, `GET/POST /v1/studio/benchmark`
- `GET /v1/operations/agents`, `/v1/operations/agent-integrations`, `/v1/operations/summary`
