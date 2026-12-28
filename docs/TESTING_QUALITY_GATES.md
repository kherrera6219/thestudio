# Testing & Quality Gates

Document number: TS-6.05
Document version: 2.10
Last updated: 2026-12-28
Status: Canonical
Audience: Developers, reviewers, and release engineers

What runs before a change merges or a release ships, and how to run it locally.

## Test layers

| Layer | Where | What it covers |
|---|---|---|
| Unit and service tests | `tests/services/`, `tests/shared_runtime/`, `tests/scripts/` | Studio domain layer, production routes, storage (real PostgreSQL 16), spend, providers (mocked), render worker (real FFmpeg), gateway auth, scripts |
| API contract | `tests/services/test_api_contract.py`, `tests/contracts/` | The shape of every gateway operation's answers, checked against the stored ones |
| AI evals | `tests/eval/` | Prompt registry and safety evals |
| Security tests | `tests/security/` | Auth on state-changing routes |
| Console unit tests | `apps/mission-control/**/*.test.ts(x)` (Vitest) | Every page and component as a person uses it (Testing Library), the console's own API routes, `app/lib/**`, and the desktop shell (`electron/**`, with Electron, Docker and the network replaced by stand-ins) |
| Console end to end | `apps/mission-control/e2e/` (Playwright) | Idea to finished film, also with the keyboard alone, roster, settings and vault, data plane pages, error states, accessibility of every page and dialog (light, dark, 320 px, 200% zoom); Electron smoke |
| Live stack | `tests/services/test_live_production_flow_integration.py` | A production through the running stack; skips when no stack is up |
| Live sample film | `tests/services/test_live_sample_film.py`, `apps/mission-control/e2e/live-film.spec.ts` | A film from idea to delivery on the running stack in sample mode, for $0: through the gateway, through a crash of the orchestrator in the middle of the shoot, and by hand in the real console |
| Paid smoke | `scripts/paid_smoke.py`, `.github/workflows/paid-smoke.yml` | One real 12-second film for $6 at most; only a person starts it ([runbook](runbooks/paid_smoke_runbook.md)) |
| Speed | `scripts/speed_test.py`, `tests/services/test_idle_database_work.py` | 1,000 films and 20 people ([below](#speed-test)); how little an idle studio asks its database |
| Load | `tests/load/locustfile.py`, `scripts/perf_smoke.py` | Gateway latency under load; the second against the real containers |

CI makes no paid provider calls by itself; the paid smoke needs a person. Live media tests need `STUDIO_LIVE_MEDIA_TESTS=1`
and real keys, and are run by hand.

## Running tests

```bash
# Whole Python suite. The dead URLs make live tests skip fast.
LIVE_GATEWAY_URL=http://127.0.0.1:1 LIVE_ORCHESTRATOR_URL=http://127.0.0.1:1 pytest -n 4

pytest tests/services/test_studio_feature.py -q     # one file
make test-fast                                       # no coverage
make test-live-extended                              # against a running stack
make eval-ai                                         # AI eval gate

cd apps/mission-control
npm run lint          # tsc, then ESLint
npm test              # Vitest
npm run build
npm run test:e2e      # needs the stack on 8200 and the console on 3200
npm run gen:api       # after changing gateway routes; CI fails if the types drift
```

Storage tests need PostgreSQL 16. Run as a non-root user and the fixture starts one with
`initdb`; otherwise set `STUDIO_PG_TEST_DSN` in `key=value` form
(`host=... port=... user=postgres dbname=postgres`). Render tests need `ffmpeg` on `PATH`.
`tests/services/test_live_job_recovery.py` kills and stops a real orchestrator during a sample shoot,
starts it again and finishes the film (about 40 s).
`test_activity_log.py` changes, removes and cuts off entries as the database's owner could, and
counts one entry for each decision of a whole film. `test_request_log.py` reads the gateway's log.
`test_stop_button.py` stops a film in every phase and compares the ledger with the bill of a
fake provider; `test_render_cancel.py` looks for the FFmpeg processes themselves. `tests/services/test_idea_to_master.py` takes an idea to a finished film in sample mode; in CI it
fails, and does not skip, when PostgreSQL or FFmpeg is missing.

## Live sample film

Every night `live-stack-gate.yml` starts the containers in sample mode, without any AI key, and
makes four films. To run the same tests, put these in `.env` and start the stack:
`STUDIO_MEDIA_PROVIDER=sample`, `RENDER_SAMPLE_CLIPS=1`, `STUDIO_ALLOW_SAMPLE_APPROVAL=1`.

```bash
LIVE_SAMPLE_FILM=1 LIVE_STACK_REQUIRED=1 python -m pytest tests/services/test_live_sample_film.py

cd apps/mission-control && npm run build
INTERNAL_SERVICE_API_KEY=<the stack's key> npm run test:e2e:live   # nothing is mocked
```

- One test kills and restarts the orchestrator during the shoot, then carries on as a user
  would. Every picture and clip made before must still be there and not be made again.
  Another presses Stop and then carries on.
  `LIVE_ORCHESTRATOR_RESTART_COMMAND` replaces the default `docker compose ... restart -t 0`.
- On a stack that is not in sample mode the tests stop before the first call that costs money.
- The workflow keeps the films and the Playwright report for 5 days.

## API contract

`tests/contracts/` holds one file for each operation in the gateway's OpenAPI document: the
status, field names and types of its good answers and its main refusals. The test runs the
real gateway in front of the real orchestrator and a real database; only AI providers, file
storage and Redis are stand-ins. It includes productions stored by older versions.
`tests/services/test_old_backup.py` restores a backup that version 2.4.0 made and works on in it.

- Removing a field, changing its type or letting it be empty where it never was fails the
  test. A new field passes.
- A new operation fails the test until it has stored answers.
- After an intended change, rewrite the files and read the difference before you commit:

```bash
UPDATE_API_CONTRACT=1 python -m pytest tests/services/test_api_contract.py
```

## Skipped tests

A run with `CI=true` fails when a test skips for a reason that is not listed in
`tests/services/ci_skip_gate.py`, and names the test. The listed reasons are live media
tests, live stack tests (the sample film included), and PowerShell tests on a machine that is not Windows. A missing
`ffmpeg`, `openssl`, `c2pa-python` or PostgreSQL is not listed: CI has them.

## Coverage

**Console.** `npm run test:coverage` measures all of `app/**` and `electron/**` and fails under
90% statements, lines and functions, or 85% branches (`vitest.config.mts`). Page tests use the
real API client against a stubbed gateway (`app/lib/test/gateway.ts`); the desktop shell's tests
start `electron/main.ts` through `electron/test/shell.ts`. A real Electron window, the NSIS
installer and Docker itself are not part of these tests; the Electron smoke job covers the first.

**Python.** CI fails under **90%** total coverage (`fail_under = 90` in `pyproject.toml`), and
`scripts/check_coverage_thresholds.py` also enforces 90% lines, 70% branches, and these
per-module floors:

| Module | Floor |
|---|---|
| `protocol-bus-mcp/protocol_bus/mcp_server.py`, `messages.py`, `delivery.py`, `orchestrator/protocol.py`, `agent_personas.py`, `agent_integrations.py`, `agent_registry.py` | 100% |
| `storage_spend.py`, `storage_productions.py`, `storage_shots.py`, `storage_takes.py`, `storage_assets.py`, `storage_rows.py` | 90% |
| `studio/cost.py`, `rights.py`, `provenance.py`, `workload.py`, `routing.py`, `providers/xai.py`, `episode.py`, `storage_policy.py`, `bible.py`, `feature.py`, `sound.py` | 90% |
| `orchestrator/runtime.py`, `render-worker/render_worker/main.py`, `assemble.py`, `tools.py` | 80% |

Money, rights and provenance code carries the highest floors because a bug there costs
money or ships an unlabelled video.

## Static checks

| Check | Command |
|---|---|
| Python lint | `ruff check services shared_runtime tests scripts` and `ruff format --check` |
| No function with more than 15 decisions | ruff `C901`, in the lint above (`max-complexity` in `pyproject.toml`) |
| No source file over 600 lines (Python, TypeScript, JavaScript, CSS; not tests) | `python scripts/check_file_sizes.py`; reasons for the exceptions are in `file-size-exceptions.toml` |
| Python types, on every function | `mypy` from the repo root |
| Layers: who may import whom | `pytest tests/test_layers.py` |
| No name of the old project that is not on the list | `pytest tests/test_old_names.py` |
| Console lint | `npm run lint` in `apps/mission-control`: types, then ESLint with no warnings. A function with a complexity over 15 fails |
| Python types | `mypy` from the repo root |
| Schemas | `python scripts/validate_schemas.py` |
| OpenAPI drift | `python scripts/export_openapi.py --check` |
| Breaking API changes | `python scripts/check_api_breaks.py --base origin/main` ([how to make one on purpose](api/README.md#changing-the-api-without-breaking-programs)) |
| Error code list | `python scripts/generate_error_codes.py --check` |
| Settings: defined once, documented, no expired switch | `pytest tests/shared_runtime/test_settings_catalog.py`; rewrite the tables with `python scripts/generate_settings_docs.py` |
| Documentation | `python scripts/validate_documentation.py` (metadata headers, links, migration guide, public docstrings, diagram drift against the 38-role roster) |
| Full pre-merge gate | `make validate` |

## Security

`.github/workflows/security.yml` runs pip-audit, Bandit, a copyleft licence scan, Trivy on
the filesystem, gitleaks over full history, a check that `.env.example` has no real
secrets, and `npm audit` plus a licence scan for the console. CI's Docker build job and the
release scan each of the six images with Trivy: a HIGH or CRITICAL finding that has a fix fails
the job. An exception goes in `.trivyignore` with a reason and an end date at most 90 days away.
`scripts/check_image_pins.py` refuses a third-party image without an exact version and digest.

`tests/security/test_route_access.py` asks every gateway and orchestrator route with every kind
of key and compares the answers with a reviewed table. The live stack gate runs an OWASP ZAP
scan of the whole gateway API with an admin key, on a stack without AI keys; a high finding
fails it, and the report is kept for 14 days (plan: `.github/zap/api-scan.yaml`).

## Speed test

```bash
python scripts/speed_test.py --dsn "host=... port=... user=postgres dbname=postgres"
```

It starts Redis, the render worker, the orchestrator and the gateway on a new database with 1,001 productions
(20,000 shots, 88,000 files) and lets 20 people use it the way the console does, for 30 seconds in each of four
parts: calm, during a shoot, without the render worker, without Redis. Providers are the free sample ones.
`speed.yml` runs it on every change, and every night with 60 people; the report is in the job's summary
and its `speed-report` artifact.

| It fails when | Why that does not depend on luck |
|---|---|
| an answer is an error | |
| 95% of the reads take over 250 ms, or of the writes over 500 ms (with 60 people: three times that) | The targets are two to three times what it takes now |
| the median is more than twice, and 25 ms, above `deploy/speed-baseline.json` | Medians hardly move; the baseline is stretched by how long a fixed piece of work takes on this machine |
| a page asks the database more often, or gets a much larger answer, than the baseline says | Counted on the wire, so it is the same on every machine |

A part that misses is measured once more, and fails only when it misses again. After a change that is
meant to cost more, run it with `--keep-as-baseline` and commit the file.

## The form of answers

In the tests, an answer that does not fit its model in `shared_runtime/api_models/` fails
(`FAIL_ON_MISFIT` in `conftest.py`); a stand-in that answers less can use the `stand_in_answers`
fixture. `tests/services/test_api_answers.py` checks the models against the recorded answers and
productions of early versions, `test_error_answers.py` asks every route for its typical errors.

## Production audit

```bash
make audit        # python scripts/production_review_audit.py
```

21 checks on CI, security, compose hardening, docs, observability and release trust. All of them pass,
and any that fails stops CI.

## Release promotion gate

```bash
make promotion-gate
```

`scripts/promotion_gate.py` evaluates `deploy/promotion-policy.json` and writes
`reports/promotion-decision.local.json`. Do not release on `BLOCKED`.

## Reliability qualification

```bash
make reliability
powershell -ExecutionPolicy Bypass -File scripts/reliability_qualification.ps1 -InjectOrchestratorRestart
python scripts/verify_reliability_evidence.py --evidence-file docs/evidence/reliability_qualification_baseline_YYYY-MM-DD.json
```

Sustained `POST /v1/productions` load (draft productions, no spend) while probing
readiness, with an optional orchestrator restart. Pass: at least 95% success, p95 under
the threshold, recovery within 60 s. Evidence goes to
`docs/evidence/reliability_qualification_baseline_*.json`.

## CI pipelines

| Workflow | Jobs |
|---|---|
| `ci.yml` | Lint and test (API type sync, schemas, production audit, docs validation, ruff, console lint, Vitest, build, Lighthouse budget, Playwright, pytest with coverage), Docker build, size limit and blocking Trivy scan per image, Electron smoke, PowerShell script tests on Windows, SBOM, agent model inventory, release trust gate. Performance smoke runs on pushes to `main` and on demand |
| `speed.yml` | The [speed test](#speed-test): 20 people on every change, 60 every night |
| `codeql.yml` | CodeQL for Python and JavaScript/TypeScript on pull requests, `main` and weekly. GitHub's own default setup for CodeQL must be off |
| `security.yml` | Python and Node dependency audit, SAST, licences, Trivy, gitleaks |
| `live-stack-gate.yml` | Starts the stack and runs the live production flow test; the live sample film, in a job of its own; the OWASP ZAP scan of the API, also in its own job; and the spend cap race tests with 10,000 reservations per cap (`STUDIO_SPEND_RACE_ROUNDS=1250`; the ordinary run does 100 rounds); every night, on demand, or called by release |
| `paid-smoke.yml` | One paid 12-second film. Only by hand, with a typed confirmation, in the `paid-smoke` environment |
| `qualification.yml` | Weekly: stack readiness, operator route auth matrix, qualification and DORA summaries |
| `release.yml` | On signed `v*` tags: runs `ci.yml`, `security.yml` and the live gate, then builds and signs the images without a name, builds the installer, runs `windows-installer.yml` on it, and publishes everything as the last step, behind the `staging` and `production` environments. A candidate (`v2.5.0-rc.1`) is a pre-release and replaces nothing |
| `windows-installer.yml` | On Windows: install without a window, start, update over the released version, uninstall, remove data; checks files, shortcuts, registry and kept data. By hand, or called by release. With Docker: [WINDOWS_RELEASE_CHECKLIST.md](WINDOWS_RELEASE_CHECKLIST.md) |
