# Contributing to theStudio

Document number: TS-6.01  
Document version: 2.3  
Last updated: 2027-01-01  
Status: Canonical

Thank you for contributing to theStudio, an AI movie studio that turns a brief into a finished, provenance-labelled video. theStudio began as a copy of theFactory and is now a separate project: do not send changes to `kherrera6219/theFactory` from here.

---

## Table of Contents

- [Prerequisites](#prerequisites)
- [Local Setup](#local-setup)
- [Branch Naming](#branch-naming)
- [Commit Format](#commit-format)
- [Pull Request Process](#pull-request-process)
- [Code Quality Gates](#code-quality-gates)
- [Testing](#testing)
- [Security](#security)
- [License & Contributions](#license--contributions)

---

## Prerequisites

| Tool | Version |
|------|---------|
| Python | 3.15 |
| Node.js | 24 |
| FFmpeg | Only for render-worker tests outside Docker |
| Docker | 24+ |
| Docker Compose | v2 |
| Git | 2.40+ |

---

## Local Setup

> For full step-by-step installation instructions (including PowerShell secret generation, TLS certs, provider keys and Windows desktop packaging), see [`docs/setup/README.md`](docs/setup/README.md).

```bash
# 1. Clone the repository
git clone https://github.com/kherrera6219/thestudio.git
cd thestudio

# 2. Copy environment file and replace all CHANGE_ME_* values (see docs/setup/02-environment-and-secrets.md)
cp .env.example .env
python scripts/check_env.py

# 3. Install Python dev & core service dependencies in a virtual environment
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt -r services/api-gateway/requirements.txt -r services/orchestrator/requirements.txt -r services/render-worker/requirements.txt

# 4. Install console dependencies
npm --prefix apps/mission-control ci

# 5. Generate local TLS certificates
make tls-certs

# 6. Start the stack (console on http://localhost:3200)
docker compose --env-file .env -f deploy/docker-compose.yaml -f deploy/docker-compose.ports.yaml up -d --build --wait

# 7. Run validation & test suites
ruff check services shared_runtime tests scripts
python scripts/validate_documentation.py
python scripts/export_openapi.py --check
LIVE_GATEWAY_URL=http://127.0.0.1:1 LIVE_ORCHESTRATOR_URL=http://127.0.0.1:1 pytest --cov=services --cov-fail-under=90
npm --prefix apps/mission-control run lint && npm --prefix apps/mission-control run test
```

---

## Branch Naming

```
<type>/<short-description>

Types:
  feat      — new feature or capability
  fix       — bug fix
  docs      — documentation only
  refactor  — code change that is not a fix or feature
  test      — adding or fixing tests
  chore     — build, CI, dependency updates
  security  — security-only fix

Examples:
  feat/narration-voice-picker
  fix/vault-auth-missing
  docs/developer-onboarding-guide
  security/harden-api-keys
```

---

## Commit Format

Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <short summary>

[optional body — explain WHY not WHAT]

[optional footer: Breaking Change, Closes #issue]
```

**Examples:**

```
feat(orchestrator): add act-level screening for features

fix(api-gateway): remove hardcoded worker-key default

Closes #42

security(vault): require VAULT_ADMIN_KEY on all vault API routes

BREAKING CHANGE: /api/vault now requires x-vault-admin-key header
```

- **Subject**: 72 characters max, present tense, no period
- **Scope**: service name (`orchestrator`, `api-gateway`, `render-worker`, `console`, etc.)
- **Body**: explain _why_ the change is made, not _what_

---

## Pull Request Process

1. **Open a draft PR early** — get early feedback on approach before investing heavily
2. **Link related issues** — `Closes #<issue>` in PR description
3. **Self-review first** — review your own diff before requesting review
4. **Fill in the PR template** — all checklist items must be addressed
5. **Squash commits** — keep the merge commit history clean
6. **Do not force-push to `main`** — always use PRs

### PR Checklist

- [ ] All CI checks pass (lint, tests, build, security scan)
- [ ] Coverage does not regress below line 90%, branch 70%, mixed 90%, or module thresholds
- [ ] New settings defined in `shared_runtime/settings_catalog.py`, and in `.env.example` (secrets as `CHANGE_ME_` placeholders)
- [ ] Any new API endpoints have auth guards and are tested
- [ ] Secrets removed or replaced with env variable references
- [ ] Breaking API contract changes documented in PR description, with `tests/contracts/` rewritten
- [ ] Relevant docs updated
- [ ] Gateway route changes regenerated with `npm run gen:api` in `apps/mission-control`
- [ ] No real people, copyrighted characters or third-party media added to test briefs or fixtures

---

## Code Quality Gates

The CI pipeline enforces:

| Gate | Tool | Threshold |
|------|------|-----------|
| Python lint | `ruff` | Zero errors |
| TypeScript lint | `npm run lint` (tsc, then ESLint) | Zero errors |
| Python tests | `pytest` | line ≥90%, branch ≥70%, mixed ≥90% |
| Critical module coverage | `check_coverage_thresholds.py` | Every critical file ≥80% (some protocol files 90–100%) |
| SAST | `bandit` | Zero high/critical |
| Dependency audit | `pip-audit`, `npm audit` | Zero high/critical CVEs |
| Secret scan | `gitleaks` | Zero secrets |
| Container CVEs | `trivy` | Zero high/critical with a fix; exceptions in `.trivyignore` with a reason and an end date |
| Image pins | `python scripts/check_image_pins.py` | Exact version and digest |
| Performance budget | Lighthouse CI | Pass |
| E2E tests | Playwright | Pass |

---

## Testing

```bash
# Python unit + integration tests
pytest

# With coverage report
pytest --cov=services --cov-report=term-missing

# Console unit tests
cd apps/mission-control && npm test

# E2E tests (requires running stack)
cd apps/mission-control && npm run test:e2e

# Performance budget
cd apps/mission-control && npm run test:perf

# Load tests (requires running stack)
cd tests/load && locust -f locustfile.py
```

All tests must pass before merging. Do not write tests that assert buggy behavior to inflate coverage.

---

## Security

- **Never commit secrets** — credentials belong in `.env` (gitignored) or the console vault; never commit TLS or C2PA private keys
- **Never use real provider keys in tests** — media tests default to `STUDIO_MEDIA_PROVIDER=dry-run`; live tests need `STUDIO_LIVE_MEDIA_TESTS=1`
- **All API keys** must be generated with `openssl rand -hex 32` — no human-readable values
- **Report vulnerabilities** via the process described in [SECURITY.md](SECURITY.md)
- **Sign release tags** — release tags must be GPG-signed

---

## Code of Conduct

This project follows the [Contributor Covenant](https://www.contributor-covenant.org/) Code of Conduct. Be respectful, constructive, and professional in all interactions.

---

## License & Contributions

By contributing to theStudio, you agree that your contributions will be licensed under the project's [MIT License](LICENSE). For attribution, representation, and copyright licensing details, please review [CLA.md](CLA.md).
