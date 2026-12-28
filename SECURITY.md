# Security Policy

Document number: TS-7.01
Document version: 2.5
Last updated: 2026-12-26
Status: Canonical

theStudio (AI movie studio). Applies to `kherrera6219/thestudio`.

## Supported Versions

| Version | Supported |
|---------|-----------|
| `main` branch | Yes — active security fixes |
| Release tags `v*` | Yes — backport of critical fixes |
| Feature branches | No |

---

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Please report vulnerabilities via one of the following channels:

1. **GitHub Private Vulnerability Reporting** — use the "Report a vulnerability" button on the [Security tab](../../security/advisories/new) of this repository.
2. **Email** — send details to the repository owners (see CODEOWNERS).

Include in your report:

- Description of the vulnerability
- Component(s) affected (service name, file, line)
- Steps to reproduce or proof-of-concept (where safe to share)
- Potential impact assessment
- Any suggested remediation

We will acknowledge receipt within **48 hours** and aim to provide an initial assessment within **5 business days**.

---

## Security Controls

theStudio was forked from theFactory, and most platform controls below came with it.
Content, rights and spend controls specific to theStudio are listed in
[docs/SECURITY_COMPLIANCE_MODULE.md](docs/SECURITY_COMPLIANCE_MODULE.md).

### Authentication

- API Gateway and orchestrator endpoints require an `x-api-key` header (roles `read`,
  `mutate`, `admin`, `internal`). Supported auth modes: `api_key`, `hybrid` (OIDC with API
  key fallback) and `oidc`.
- Backups, restores and diagnostics need the admin key at the gateway; at the orchestrator the
  per-role keys can't reach them, and only the admin key deletes audit rows.
- Requests over 2 MB are refused with a `413` before they are read into memory.
- Sensitive console server routes require a signed `HttpOnly` operator session from
  `/api/session/unlock`.
- The local profile runs the console unlocked (`OPERATOR_SESSION_BYPASS=true`).
  `apps/mission-control/proxy.ts` compensates: while the bypass is on it refuses any `Host`
  other than `localhost`, `127.0.0.1` or `[::1]` (DNS-rebinding defence, `421`), and on every
  deployment it refuses cross-site requests and foreign `Origin` headers on unsafe methods
  (CSRF defence, `403`). `MISSION_CONTROL_ALLOWED_HOSTS` adds hostnames.
- The desktop app injects a per-launch random token (`MISSION_CONTROL_DESKTOP_TOKEN`, sent as
  `X-Desktop-Auth`) into its embedded server.
- Vault endpoints (`/api/vault`) accept an operator session or an `x-vault-admin-key` header
  for scripted break-glass access.
- Staging and production refuse weak settings at startup: missing service keys, sample mode, the
  gateway's and the console's bypass, `*` as CORS origin, and OIDC tokens without an audience.

### Secret Management

- Credentials come from environment variables or the console vault, never source code.
- Provider API keys (Gemini, xAI, ElevenLabs and per-role keys) are entered in the console
  vault. The local backend encrypts them at rest with AES-256-GCM (`~/.thestudio/vault.json`
  by default); an optional HashiCorp Vault KV backend is used when
  `VAULT_ADDR` and a token or AppRole are set. Never paste keys into chats, issues or briefs.
- Generate API keys with `openssl rand -hex 32`. Production deployments should use distinct
  values for `MISSION_CONTROL_ADMIN_KEY`, `MISSION_CONTROL_SESSION_SECRET` and
  `VAULT_ADMIN_KEY`.
- `.env` files, TLS keys and C2PA signing keys are gitignored. `.env.example` contains only
  placeholders.

- In staging and production the services refuse to start with a default or well-known password.
  The desktop app replaces them by itself, also in older installations.

### Container Security

- Service containers run as the non-root user `appuser` (uid 10001) with
  `no-new-privileges:true` and `cap_drop: [ALL]`.
- Every third-party image, in Dockerfiles and compose files, is pinned to an exact version and
  digest (`scripts/check_image_pins.py`).
- Each container gets only the secrets it reads; the AI provider keys go to the orchestrator only.
- The render worker (FFmpeg) sits only on the internal `render-net` network, needs its own
  key and limits input size.

### CI/CD Security Pipeline

| Scan | Tool | Scope |
|------|------|-------|
| SAST | Bandit | Python services and scripts |
| Dependency CVEs | pip-audit | Python requirements files |
| Dependency CVEs | npm audit | Console (Node) |
| Container CVEs | Trivy | Repository and all six images; a HIGH or CRITICAL finding with a fix blocks the build and the release |
| Code scanning | CodeQL | Python and JavaScript/TypeScript |
| Running API | OWASP ZAP | Every gateway route, nightly; high findings fail |
| Secret detection | Gitleaks | Full git history |
| SBOM | Syft/anchore | Full repository |

Release promotion also depends on signed provenance and policy evaluation; see
[docs/RELEASE_TRUST_PROMOTION_GATE.md](docs/RELEASE_TRUST_PROMOTION_GATE.md).

### Network Security

- TLS on Redis and PostgreSQL connections. The desktop app renews its certificates by itself.
- The support file is built from an allow-list, and a test plants private data in every source of it
  (`apps/mission-control/electron/support-file.test.ts`).
- The console (3200) and the gateway (8200) are the only open ports; `docker-compose.ports.yaml`
  opens the internal services for development. Host ports bind to `127.0.0.1` only. CORS is limited to `CORS_ALLOW_ORIGINS` (default
  `http://localhost:3200`).
- Services share the Compose project network; the render worker is reachable only from the
  orchestrator on `render-net`.

### Data Security

- The running studio uses a database account that cannot change the schema, change or delete
  audit rows, or delete spending. The orchestrator also holds the owner's address (migrations,
  backup, restore), so this limits a flawed query, not a taken-over orchestrator.
- Generated media and masters live in the S3-compatible object store with configurable
  retention (`OBJECT_STORAGE_RETENTION_DAYS`).
- Database and object-store encryption at rest is the operator's responsibility
  (filesystem or volume encryption).
- Masters carry a provenance manifest and AI label, and are C2PA-signed when a signer is
  configured.

---

## Known Limitations

- `AGENT_SERVICE_KEY_MODE=strict` is accepted but not enforced yet; per-role keys are
  isolated by the vault, not by the gateway.
- The local unlocked profile trusts any process on the same machine; the origin guard only
  stops browsers. Turn the bypass off on shared or multi-user hosts.
- The locally generated C2PA certificate is valid but not trusted by viewers.
- Git history cleanup for TLS key material committed in theFactory's history must be done
  outside the working tree before a release is considered trustworthy.

---

## Vulnerability Disclosure Timeline

1. **Day 0** — Vulnerability reported privately
2. **Day 1–2** — Acknowledgement sent to reporter
3. **Day 3–5** — Initial severity triage and assessment
4. **Day 5–30** — Remediation developed and tested
5. **Day 30–45** — Coordinated disclosure and patch release
6. **Day 45+** — Public CVE disclosure (if applicable)

Critical/high severity vulnerabilities in actively exploited components may be patched on an accelerated timeline.
