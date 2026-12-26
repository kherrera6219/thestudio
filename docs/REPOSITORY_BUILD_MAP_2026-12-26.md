# Repository Build Map

Document version: 2026.12.26
Generated at: 2026-12-26T23:08:13+00:00
Repository root: `backend`

This map is generated from the current filesystem so it can be reproduced and reviewed as code.

## Inclusion Rules

- Includes all files and folders under the repository root except cache/vendor directories that are not part of the maintained application source tree.
- Excludes `.claude`, `.git`, `.pytest_cache`, `.pytest-tmp`, `.ruff_cache`, `.next`, `.venv`, `node_modules`, `playwright-report`, `test-results`, `__pycache__`, `dist`, `out`, and `output_extracted` directories.
- Paths are shown exactly as present at generation time.

## Summary

- Directories included: `156`
- Files included: `1559`

## Tree

```text
backend
├── .github
│   ├── ISSUE_TEMPLATE
│   │   ├── bug_report.md
│   │   ├── feature_request.md
│   │   └── security_report.md
│   ├── workflows
│   │   ├── ci.yml
│   │   ├── codeql.yml
│   │   ├── live-stack-gate.yml
│   │   ├── paid-smoke.yml
│   │   ├── qualification.yml
│   │   ├── release.yml
│   │   ├── security.yml
│   │   └── windows-installer.yml
│   ├── zap
│   │   └── api-scan.yaml
│   ├── CODEOWNERS
│   ├── dependabot.yml
│   └── PULL_REQUEST_TEMPLATE.md
├── .mypy_cache
│   ├── 3.14
│   │   ├── cache.0.db
│   │   ├── cache.1.db
│   │   ├── cache.10.db
│   │   ├── cache.11.db
│   │   ├── cache.12.db
│   │   ├── cache.13.db
│   │   ├── cache.14.db
│   │   ├── cache.15.db
│   │   ├── cache.2.db
│   │   ├── cache.3.db
│   │   ├── cache.4.db
│   │   ├── cache.5.db
│   │   ├── cache.6.db
│   │   ├── cache.7.db
│   │   ├── cache.8.db
│   │   └── cache.9.db
│   ├── .gitignore
│   └── CACHEDIR.TAG
├── apps
│   └── mission-control
│       ├── app
│       │   ├── (shell)
│       │   │   ├── agents
│       │   │   │   ├── page.test.tsx
│       │   │   │   └── page.tsx
│       │   │   ├── alerts
│       │   │   │   ├── page.test.tsx
│       │   │   │   └── page.tsx
│       │   │   ├── audit
│       │   │   │   ├── page.test.tsx
│       │   │   │   └── page.tsx
│       │   │   ├── dashboard
│       │   │   │   └── page.tsx
│       │   │   ├── databases
│       │   │   │   ├── page.test.tsx
│       │   │   │   └── page.tsx
│       │   │   ├── health
│       │   │   │   ├── page.test.tsx
│       │   │   │   └── page.tsx
│       │   │   ├── productions
│       │   │   │   ├── detail
│       │   │   │   │   ├── asset-library.tsx
│       │   │   │   │   ├── brief-panel.tsx
│       │   │   │   │   ├── creative-plan.tsx
│       │   │   │   │   ├── page.test.tsx
│       │   │   │   │   ├── page.tsx
│       │   │   │   │   ├── producer-chat.tsx
│       │   │   │   │   ├── producer-update.tsx
│       │   │   │   │   ├── shot-board.tsx
│       │   │   │   │   ├── shot-player.tsx
│       │   │   │   │   ├── side-panels.tsx
│       │   │   │   │   └── stage-bar.tsx
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   └── trash-list.tsx
│       │   │   ├── protocol-bus
│       │   │   │   ├── page.test.tsx
│       │   │   │   └── page.tsx
│       │   │   ├── screening
│       │   │   │   ├── change-plan.tsx
│       │   │   │   ├── cut-player.tsx
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   ├── review-lists.tsx
│       │   │   │   ├── screening-production.tsx
│       │   │   │   └── studio-notes.tsx
│       │   │   ├── settings
│       │   │   │   ├── appearance-panel.tsx
│       │   │   │   ├── backup-panel.tsx
│       │   │   │   ├── data-care-panel.tsx
│       │   │   │   ├── media-cleanup-panel.tsx
│       │   │   │   ├── model-options.ts
│       │   │   │   ├── model-recommendations.test.ts
│       │   │   │   ├── model-recommendations.ts
│       │   │   │   ├── notifications-panel.tsx
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   ├── second-copy.tsx
│       │   │   │   ├── settings-check-panel.tsx
│       │   │   │   ├── studio-providers-panel.tsx
│       │   │   │   ├── support-panel.tsx
│       │   │   │   └── updates-panel.tsx
│       │   │   ├── error.tsx
│       │   │   ├── launch-pad.test.tsx
│       │   │   ├── launch-pad.tsx
│       │   │   ├── layout.test.tsx
│       │   │   ├── layout.tsx
│       │   │   ├── loading.tsx
│       │   │   ├── not-found.tsx
│       │   │   └── page.tsx
│       │   ├── api
│       │   │   ├── gateway
│       │   │   │   └── [...path]
│       │   │   │       ├── route.test.ts
│       │   │   │       └── route.ts
│       │   │   ├── session
│       │   │   │   ├── logout
│       │   │   │   │   ├── route.test.ts
│       │   │   │   │   └── route.ts
│       │   │   │   └── unlock
│       │   │   │       ├── route.test.ts
│       │   │   │       └── route.ts
│       │   │   ├── settings
│       │   │   │   └── route.ts
│       │   │   └── vault
│       │   │       ├── test
│       │   │       │   ├── route.test.ts
│       │   │       │   └── route.ts
│       │   │       ├── auth.test.ts
│       │   │       ├── auth.ts
│       │   │       ├── route.test.ts
│       │   │       └── route.ts
│       │   ├── components
│       │   │   ├── command-palette.tsx
│       │   │   ├── copy-id.tsx
│       │   │   ├── decisions-panel.test.tsx
│       │   │   ├── decisions-panel.tsx
│       │   │   ├── desktop-navigation.test.tsx
│       │   │   ├── desktop-navigation.tsx
│       │   │   ├── dialog-provider.test.tsx
│       │   │   ├── dialog-provider.tsx
│       │   │   ├── electron-titlebar.tsx
│       │   │   ├── error-boundary.tsx
│       │   │   ├── guided-tour.tsx
│       │   │   ├── icons.tsx
│       │   │   ├── idea-composer.tsx
│       │   │   ├── keyboard-shortcuts.tsx
│       │   │   ├── notification-bell.tsx
│       │   │   ├── operator-auth-error-action.tsx
│       │   │   ├── operator-unlock-form.tsx
│       │   │   ├── page-header.tsx
│       │   │   ├── panel.tsx
│       │   │   ├── production-list-tools.tsx
│       │   │   ├── reconnect-banner.tsx
│       │   │   ├── shell-brand.tsx
│       │   │   ├── shell-footer.tsx
│       │   │   ├── shell-nav.tsx
│       │   │   ├── status.test.ts
│       │   │   ├── status.tsx
│       │   │   ├── step-problem.tsx
│       │   │   ├── stop-run.tsx
│       │   │   ├── tooltip.tsx
│       │   │   ├── video-actions.test.tsx
│       │   │   └── video-actions.tsx
│       │   ├── lib
│       │   │   ├── server
│       │   │   │   ├── config.test.ts
│       │   │   │   ├── config.ts
│       │   │   │   ├── content-security-policy.ts
│       │   │   │   ├── gateway-fetch.test.ts
│       │   │   │   ├── gateway-fetch.ts
│       │   │   │   ├── key-log.ts
│       │   │   │   ├── limited-body.ts
│       │   │   │   ├── log.ts
│       │   │   │   ├── operator-session.test.ts
│       │   │   │   ├── operator-session.ts
│       │   │   │   ├── request-origin-guard.test.ts
│       │   │   │   ├── request-origin-guard.ts
│       │   │   │   ├── request-validation.ts
│       │   │   │   ├── unlock-limit.test.ts
│       │   │   │   ├── unlock-limit.ts
│       │   │   │   ├── vault.preflight.test.ts
│       │   │   │   ├── vault.test.ts
│       │   │   │   └── vault.ts
│       │   │   ├── test
│       │   │   │   ├── event-source.ts
│       │   │   │   ├── fixtures.ts
│       │   │   │   ├── gateway.ts
│       │   │   │   ├── navigation.ts
│       │   │   │   ├── server-only.ts
│       │   │   │   └── setup.ts
│       │   │   ├── types
│       │   │   │   ├── api.gen.ts
│       │   │   │   └── api.ts
│       │   │   ├── action-keys.ts
│       │   │   ├── api-client.test.ts
│       │   │   ├── api-client.ts
│       │   │   ├── clipboard.ts
│       │   │   ├── data-care.json
│       │   │   ├── decisions.test.ts
│       │   │   ├── decisions.ts
│       │   │   ├── electron-bridge.test.ts
│       │   │   ├── electron-bridge.ts
│       │   │   ├── export.ts
│       │   │   ├── format.test.ts
│       │   │   ├── format.ts
│       │   │   ├── health.test.ts
│       │   │   ├── health.ts
│       │   │   ├── navigation.test.ts
│       │   │   ├── navigation.ts
│       │   │   ├── operator-auth-error.test.ts
│       │   │   ├── operator-auth-error.ts
│       │   │   ├── producer.test.ts
│       │   │   ├── producer.ts
│       │   │   ├── reference.test.ts
│       │   │   ├── reference.ts
│       │   │   ├── security.ts
│       │   │   ├── settings-catalog.json
│       │   │   ├── settings-check.test.ts
│       │   │   ├── settings-check.ts
│       │   │   ├── studio.test.ts
│       │   │   ├── studio.ts
│       │   │   ├── theme.test.ts
│       │   │   ├── theme.ts
│       │   │   ├── types.ts
│       │   │   ├── use-is-electron.ts
│       │   │   ├── use-last-refreshed.test.tsx
│       │   │   ├── use-last-refreshed.ts
│       │   │   ├── use-load-data.ts
│       │   │   ├── use-productions.ts
│       │   │   ├── use-watch.ts
│       │   │   ├── video-files.test.ts
│       │   │   └── video-files.ts
│       │   ├── unlock
│       │   │   └── page.tsx
│       │   ├── error.tsx
│       │   ├── generated-tokens.css
│       │   ├── globals.css
│       │   ├── layout.tsx
│       │   └── not-found.tsx
│       ├── build
│       │   └── installer.nsh
│       ├── e2e
│       │   ├── electron.spec.ts
│       │   ├── health.spec.ts
│       │   ├── live-film.spec.ts
│       │   ├── mission-control-extended.spec.ts
│       │   ├── mission-control.spec.ts
│       │   ├── screening-changes.spec.ts
│       │   ├── stub-gateway.mjs
│       │   ├── studio-productions.spec.ts
│       │   └── test-helpers.ts
│       ├── electron
│       │   ├── test
│       │   │   ├── shell.ts
│       │   │   └── unzip.ts
│       │   ├── app-log.test.ts
│       │   ├── app-log.ts
│       │   ├── backup-mirror.test.ts
│       │   ├── backup-mirror.ts
│       │   ├── c2pa-certs.test.ts
│       │   ├── c2pa-certs.ts
│       │   ├── diagnostics.test.ts
│       │   ├── diagnostics.ts
│       │   ├── env-generator.test.ts
│       │   ├── env-generator.ts
│       │   ├── factory-stack.test.ts
│       │   ├── factory-stack.ts
│       │   ├── health-source.ts
│       │   ├── image-manifest.test.ts
│       │   ├── image-manifest.ts
│       │   ├── links.test.ts
│       │   ├── links.ts
│       │   ├── main.test.ts
│       │   ├── main.ts
│       │   ├── maintenance.ts
│       │   ├── notifier.test.ts
│       │   ├── notifier.ts
│       │   ├── preload.test.ts
│       │   ├── preload.ts
│       │   ├── redact.test.ts
│       │   ├── redact.ts
│       │   ├── run-command.test.ts
│       │   ├── run-command.ts
│       │   ├── secrets.test.ts
│       │   ├── secrets.ts
│       │   ├── service-health.test.ts
│       │   ├── service-health.ts
│       │   ├── service-passwords.test.ts
│       │   ├── service-passwords.ts
│       │   ├── settings-upgrade.test.ts
│       │   ├── settings-upgrade.ts
│       │   ├── setup-preload.ts
│       │   ├── setup-wizard.html
│       │   ├── stack-version.test.ts
│       │   ├── stack-version.ts
│       │   ├── starting-preload.ts
│       │   ├── starting.html
│       │   ├── support-file.test.ts
│       │   ├── support-file.ts
│       │   ├── support-log.ts
│       │   ├── tls-certs.test.ts
│       │   ├── tls-certs.ts
│       │   ├── tls-renewal.live.test.ts
│       │   ├── tls-renewal.test.ts
│       │   ├── tls-renewal.ts
│       │   ├── tray-icon.test.ts
│       │   ├── tray.test.ts
│       │   ├── tray.ts
│       │   ├── tsconfig.json
│       │   ├── update-feed.ts
│       │   ├── update-keys.json
│       │   ├── updater.test.ts
│       │   ├── updater.ts
│       │   ├── upgrade.ts
│       │   ├── video-files.test.ts
│       │   ├── video-files.ts
│       │   ├── wizard-ipc-channels.ts
│       │   ├── x509.ts
│       │   ├── zip.test.ts
│       │   └── zip.ts
│       ├── public
│       │   ├── .gitkeep
│       │   └── tray-icon-win.ico
│       ├── scripts
│       │   ├── build-electron.mjs
│       │   ├── capture_readme_screenshots.mjs
│       │   ├── eslint.mjs
│       │   ├── gen-api.mjs
│       │   ├── run-npm-exec-clean-env.mjs
│       │   └── sync-design-tokens.mjs
│       ├── .dockerignore
│       ├── .env.example
│       ├── .gitignore
│       ├── .npmrc
│       ├── .nvmrc
│       ├── Dockerfile
│       ├── eslint.config.mjs
│       ├── instrumentation.ts
│       ├── lighthouserc.json
│       ├── next-env.d.ts
│       ├── next.config.mjs
│       ├── package-lock.json
│       ├── package.json
│       ├── playwright.config.ts
│       ├── playwright.electron.config.ts
│       ├── playwright.live.config.ts
│       ├── proxy.ts
│       ├── README.md
│       ├── tsconfig.json
│       └── vitest.config.mts
├── assets
│   └── design-tokens
│       ├── tokens.css
│       └── tokens.json
├── deploy
│   ├── c2pa
│   │   └── README.md
│   ├── monitoring
│   │   ├── alertmanager
│   │   │   ├── alertmanager.yml
│   │   │   └── start.sh
│   │   ├── grafana
│   │   │   └── provisioning
│   │   │       ├── dashboards
│   │   │       │   ├── json
│   │   │       │   │   ├── production-lifecycle.json
│   │   │       │   │   └── thestudio-overview.json
│   │   │       │   └── dashboards.yml
│   │   │       └── datasources
│   │   │           ├── datasources.yml
│   │   │           └── jaeger.yaml
│   │   ├── loki
│   │   │   └── loki-config.yml
│   │   ├── prometheus
│   │   │   ├── rules
│   │   │   │   └── thestudio-alerts.yml
│   │   │   └── prometheus.yml
│   │   └── promtail
│   │       └── promtail-config.yml
│   ├── postgres
│   │   ├── entrypoint.prod.sh
│   │   ├── entrypoint.sh
│   │   ├── owner-password.sh
│   │   ├── pg_hba.conf
│   │   └── postgresql.conf
│   ├── redis
│   │   ├── entrypoint.sh
│   │   ├── redis.conf
│   │   └── redis.prod.conf
│   ├── docker-compose.dev.yaml
│   ├── docker-compose.installer.yaml
│   ├── docker-compose.monitoring.yaml
│   ├── docker-compose.ports.yaml
│   ├── docker-compose.prod.yaml
│   ├── docker-compose.staging.yaml
│   ├── docker-compose.yaml
│   └── promotion-policy.json
├── docs
│   ├── api
│   │   └── README.md
│   ├── archive
│   │   ├── 2026-03-29
│   │   │   ├── historical
│   │   │   │   ├── COMPLETION_TODO_2026-03-02.md
│   │   │   │   ├── COMPLETION_TODO_2026-03-13.md
│   │   │   │   ├── COMPREHENSIVE_APPLICATION_AUDIT_2026-03-02.md
│   │   │   │   ├── DELIVERY_PHASE_LOG_2026-03-02.md
│   │   │   │   ├── GAP_ANALYSIS.md
│   │   │   │   ├── HGR_BACKEND_CHECKLIST_AUDIT_2026-03-02.md
│   │   │   │   ├── LEGACY_ROADMAP_RECONCILIATION_2026-03-03.md
│   │   │   │   ├── MISSION_FLOW_V1_1_CANONICAL_2026-03-07.md
│   │   │   │   ├── MISSION_FLOW_V2_COMPARISON_2026-03-08.md
│   │   │   │   ├── PRODUCTION_PHASE_PLAN.md
│   │   │   │   ├── PRODUCTION_REVIEW_AUDIT.md
│   │   │   │   ├── UI_UX_PHASE_EXECUTION_LOG_2026-03-01.md
│   │   │   │   ├── UI_UX_WIREFRAME_FRONTEND_MASTER_PLAN.md
│   │   │   │   ├── UPDATED_PHASE_PLAN_2026-03-03.md
│   │   │   │   ├── UPDATED_TODO_FROM_WORD_AUDIT_2026-03-03.md
│   │   │   │   ├── UX_USER_STORY_JOURNEY_INTERACTION_REVIEW_2026-03-01.md
│   │   │   │   ├── WORD_DOC_APP_REMAINING_AUDIT_2026-03-08.md
│   │   │   │   ├── WORD_DOC_APP_REMAINING_TODO_2026-03-08.md
│   │   │   │   └── WORD_DOC_AUDIT_2026-03-03.md
│   │   │   ├── legacy-workspace
│   │   │   │   ├── docs-legacy-documentation
│   │   │   │   │   ├── agent_profile_SPECIALIST_AI_001.docx
│   │   │   │   │   ├── agent_profiles_batch5.docx
│   │   │   │   │   ├── agent_profiles_batch6.docx
│   │   │   │   │   ├── agent_profiles_batch7.docx
│   │   │   │   │   └── agent_profiles_batch8_FINAL.docx
│   │   │   │   ├── root-legacy-documentation
│   │   │   │   │   ├── unified-logic-refinery-blueprint-single
│   │   │   │   │   │   └── unified-logic-refinery-starter
│   │   │   │   │   │       ├── deploy
│   │   │   │   │   │       │   └── docker-compose.yaml
│   │   │   │   │   │       ├── examples
│   │   │   │   │   │       │   ├── logicnode.example.json
│   │   │   │   │   │       │   ├── rir.fn.example.json
│   │   │   │   │   │       │   └── rir.module.example.json
│   │   │   │   │   │       ├── ledger
│   │   │   │   │   │       │   └── schema.sql
│   │   │   │   │   │       ├── protocol
│   │   │   │   │   │       │   └── topics.yaml
│   │   │   │   │   │       ├── schemas
│   │   │   │   │   │       │   ├── event.envelope.schema.json
│   │   │   │   │   │       │   ├── logicnode.schema.json
│   │   │   │   │   │       │   ├── rir.fn.schema.json
│   │   │   │   │   │       │   └── rir.module.schema.json
│   │   │   │   │   │       ├── scripts
│   │   │   │   │   │       │   └── validate_schemas.py
│   │   │   │   │   │       ├── services
│   │   │   │   │   │       │   ├── dashboard
│   │   │   │   │   │       │   │   ├── dashboard
│   │   │   │   │   │       │   │   │   ├── __init__.py
│   │   │   │   │   │       │   │   │   └── main.py
│   │   │   │   │   │       │   │   ├── Dockerfile
│   │   │   │   │   │       │   │   └── requirements.txt
│   │   │   │   │   │       │   └── orchestrator
│   │   │   │   │   │       │       ├── orchestrator
│   │   │   │   │   │       │       │   ├── __init__.py
│   │   │   │   │   │       │       │   └── main.py
│   │   │   │   │   │       │       ├── Dockerfile
│   │   │   │   │   │       │       └── requirements.txt
│   │   │   │   │   │       ├── BLUEPRINT.md
│   │   │   │   │   │       ├── BLUEPRINT_SPEC.md
│   │   │   │   │   │       ├── Makefile
│   │   │   │   │   │       └── README.md
│   │   │   │   │   ├── unified-logic-refinery-starter
│   │   │   │   │   │   └── unified-logic-refinery-starter
│   │   │   │   │   │       ├── deploy
│   │   │   │   │   │       │   └── docker-compose.yaml
│   │   │   │   │   │       ├── examples
│   │   │   │   │   │       │   ├── logicnode.example.json
│   │   │   │   │   │       │   ├── rir.fn.example.json
│   │   │   │   │   │       │   └── rir.module.example.json
│   │   │   │   │   │       ├── ledger
│   │   │   │   │   │       │   └── schema.sql
│   │   │   │   │   │       ├── protocol
│   │   │   │   │   │       │   └── topics.yaml
│   │   │   │   │   │       ├── schemas
│   │   │   │   │   │       │   ├── event.envelope.schema.json
│   │   │   │   │   │       │   ├── logicnode.schema.json
│   │   │   │   │   │       │   ├── rir.fn.schema.json
│   │   │   │   │   │       │   └── rir.module.schema.json
│   │   │   │   │   │       ├── scripts
│   │   │   │   │   │       │   └── validate_schemas.py
│   │   │   │   │   │       ├── services
│   │   │   │   │   │       │   ├── dashboard
│   │   │   │   │   │       │   │   ├── dashboard
│   │   │   │   │   │       │   │   │   ├── __init__.py
│   │   │   │   │   │       │   │   │   └── main.py
│   │   │   │   │   │       │   │   ├── Dockerfile
│   │   │   │   │   │       │   │   └── requirements.txt
│   │   │   │   │   │       │   └── orchestrator
│   │   │   │   │   │       │       ├── orchestrator
│   │   │   │   │   │       │       │   ├── __init__.py
│   │   │   │   │   │       │       │   └── main.py
│   │   │   │   │   │       │       ├── Dockerfile
│   │   │   │   │   │       │       └── requirements.txt
│   │   │   │   │   │       ├── BLUEPRINT_SPEC.md
│   │   │   │   │   │       ├── Makefile
│   │   │   │   │   │       └── README.md
│   │   │   │   │   ├── # PART 8 PROFESSIONAL GROUNDING & C.txt
│   │   │   │   │   ├── # Pod D Mathematical Pod - Complete.txt
│   │   │   │   │   ├── 00_Documentation_Index.md
│   │   │   │   │   ├── 00_Documentation_Index.txt
│   │   │   │   │   ├── 00_Documentation_Index.txt.md
│   │   │   │   │   ├── 01_Product_Requirements_Document.md
│   │   │   │   │   ├── 02_Technical_Vision_Document.md
│   │   │   │   │   ├── 03_Market_Competitive_Analysis.md
│   │   │   │   │   ├── 04_Product_Roadmap_Phasing_Strategy.md
│   │   │   │   │   ├── 05_System_Architecture_Document.md
│   │   │   │   │   ├── 06_Agent_Architecture_Specification.md
│   │   │   │   │   ├── 07_Communication_Protocol_Specification.md
│   │   │   │   │   ├── 08_Data_Architecture_Document.md
│   │   │   │   │   ├── 09_Refined_IR_Specification.md
│   │   │   │   │   ├── 10_Pod_A_Dynamic_Languages_Specification.md
│   │   │   │   │   ├── 11_Pod_B_Systems_Specification.md
│   │   │   │   │   ├── 12_Pod_C_Enterprise_Specification.md
│   │   │   │   │   ├── 13_Pod_D_Mathematical_Languages_Specification.md
│   │   │   │   │   ├── 14_Workflow_Orchestration_Design.md
│   │   │   │   │   ├── 15_Mission_Control_UI_Specification.md
│   │   │   │   │   ├── 16_Development_Environment_Setup.md
│   │   │   │   │   ├── 17_Docker_Containerization_Guide.md
│   │   │   │   │   ├── 18_Local_Infrastructure_Configuration_AW1.md
│   │   │   │   │   ├── 19_Agent_Base_Classes_Templates.md
│   │   │   │   │   ├── 20_Semantic_Bus_Implementation_Guide.md
│   │   │   │   │   ├── 21_Database_Setup_and_Schemas.md
│   │   │   │   │   ├── 22_API_Layer_Design_Implementation.md
│   │   │   │   │   ├── 23_Testing_Framework_Quality_Assurance.md
│   │   │   │   │   ├── 24_CICD_Pipeline_Configuration.md
│   │   │   │   │   ├── 25_Monitoring_Observability_Implementation.md
│   │   │   │   │   ├── 26_Security_Implementation_Hardening.md
│   │   │   │   │   ├── 27_Agent_Deployment_Operations_Guide.md
│   │   │   │   │   ├── 28_Development_Workflow_Best_Practices.md
│   │   │   │   │   ├── 29_Knowledge_Lake_Implementation_Guide.md
│   │   │   │   │   ├── 30_LogicNode_Registry_Implementation.md
│   │   │   │   │   ├── 31_Agent_Communication_Patterns.md
│   │   │   │   │   ├── 32_Production_Deployment_Guide.md
│   │   │   │   │   ├── 33_System_Maintenance_Procedures.md
│   │   │   │   │   ├── 34_Backup_Recovery_Operations.md
│   │   │   │   │   ├── 35_Scaling_Performance_Tuning.md
│   │   │   │   │   ├── 36_Incident_Response_Playbook.md
│   │   │   │   │   ├── 37_System_Monitoring_Dashboard_Configuration.md
│   │   │   │   │   ├── 38_Log_Aggregation_Analysis_Setup.md
│   │   │   │   │   ├── 39_Alerting_Notification_System.md
│   │   │   │   │   ├── 40_Disaster_Recovery_Testing_Procedures.md
│   │   │   │   │   ├── 41_Unit_Testing_Standards_Implementation.md
│   │   │   │   │   ├── 42_Integration_Testing_Framework.md
│   │   │   │   │   ├── 43_End_to_End_Testing_Scenarios.md
│   │   │   │   │   ├── 44_Performance_Testing_Benchmarking.md
│   │   │   │   │   ├── 45_Load_Testing_Stress_Testing.md
│   │   │   │   │   ├── 46_Security_Testing_Vulnerability_Assessment.md
│   │   │   │   │   ├── 47_Audit_Agent_Testing_Procedures.md
│   │   │   │   │   ├── 48_Test_Data_Management_Seeding.md
│   │   │   │   │   ├── 49_Regression_Testing_Strategy.md
│   │   │   │   │   ├── 50_Continuous_Testing_Strategy.md
│   │   │   │   │   ├── 51_Developer_Onboarding_Guide.md
│   │   │   │   │   ├── 52_API_Documentation_Reference.md
│   │   │   │   │   ├── 53_Agent_Development_Guide.md
│   │   │   │   │   ├── 54_Protocol_Extension_Guide.md
│   │   │   │   │   ├── 55_Glossary_Terminology_Reference.md
│   │   │   │   │   ├── 56_Architecture_Decision_Records_ADRs.md
│   │   │   │   │   ├── 57_FAQ_Document.md
│   │   │   │   │   ├── 58_Changelog_Release_Notes.md
│   │   │   │   │   ├── 59_User_Guide.md
│   │   │   │   │   ├── 60_System_Administrator_Guide.md
│   │   │   │   │   ├── 61_User_Stories_Use_Cases.md
│   │   │   │   │   ├── 62_User_Interaction_Guide.md
│   │   │   │   │   ├── 63_Graphics_Visual_Design_Style_Guide.md
│   │   │   │   │   ├── 64_User_Facing_IDE_Interface_Specification.md
│   │   │   │   │   ├── 8.txt
│   │   │   │   │   ├── AGENT-C-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-CPP-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-CS-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-GO-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-JAVA-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-PHP-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-RUBY-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-RUST-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-SCALA-001_Complete_Profile.md
│   │   │   │   │   ├── AGENT-ZIG-001_Complete_Profile.md
│   │   │   │   │   ├── agent1.txt
│   │   │   │   │   ├── agentsnotes2.txt
│   │   │   │   │   ├── AUDIT-CORRECTNESS-001_Complete_Profile.md
│   │   │   │   │   ├── AUDIT-LEAD-001_Complete_Profile.md
│   │   │   │   │   ├── AUDIT-PERF-001_Complete_Profile.md
│   │   │   │   │   ├── core idea.txt
│   │   │   │   │   ├── holy grail notes 1.txt
│   │   │   │   │   ├── holy grail notes 2.txt
│   │   │   │   │   ├── holy_grail_notes_1.txt
│   │   │   │   │   ├── LANGUAGE_AGENTS_BATCH.md
│   │   │   │   │   ├── MANAGER-POD-B-001_Complete_Profile.md
│   │   │   │   │   ├── MANAGER-POD-C-001_Complete_Profile.md
│   │   │   │   │   ├── MANAGER-POD-D-001_Complete_Profile.md
│   │   │   │   │   ├── master notes.txt
│   │   │   │   │   ├── New chatSearchChatsProjectsArtifact.txt
│   │   │   │   │   ├── notes 2.txt
│   │   │   │   │   ├── notes3.txt
│   │   │   │   │   ├── notes4.txt
│   │   │   │   │   ├── Part_8_Professional_Grounding_Reference.md
│   │   │   │   │   ├── plan.txt
│   │   │   │   │   ├── Pod A Manager.txt
│   │   │   │   │   ├── pod b setup.txt
│   │   │   │   │   ├── pod1.txt
│   │   │   │   │   ├── pod_b_setup.txt
│   │   │   │   │   ├── pod_c_complete.txt
│   │   │   │   │   ├── pod_c_detailed_specification.txt
│   │   │   │   │   ├── pod_d_mathematical_spec.md
│   │   │   │   │   ├── podnotes.txt
│   │   │   │   │   ├── PROFILE_COMPLETION_STATUS.md
│   │   │   │   │   ├── profile_creation_summary.md
│   │   │   │   │   ├── protocol_alpha_directive.md
│   │   │   │   │   ├── protocol_beta_production.md
│   │   │   │   │   ├── protocol_delta_sigma_audit_knowledge.md
│   │   │   │   │   ├── protocol_omega_rho_user_traffic.md
│   │   │   │   │   ├── README.md
│   │   │   │   │   ├── Security Audit Agent.txt
│   │   │   │   │   ├── SUPPORT-DEVOPS-001_Complete_Profile.md
│   │   │   │   │   ├── Untitled.txt
│   │   │   │   │   ├── Untitled1.txt
│   │   │   │   │   ├── Untitled11.txt
│   │   │   │   │   ├── Untitled13.txt
│   │   │   │   │   ├── Untitled3.txt
│   │   │   │   │   ├── Untitled6.txt
│   │   │   │   │   └── Untitled9.txt
│   │   │   │   └── tmp_docs
│   │   │   │       ├── HGR_Backend_Checklist_v3_Final.docx.md
│   │   │   │       ├── HGR_Mission_Flow_v1_1.txt
│   │   │   │       ├── HGR_Mission_Flow_v2.txt
│   │   │   │       ├── HolyGrail_Development_Standards.docx.md
│   │   │   │       ├── HolyGrail_Frontend_Design_3.docx.md
│   │   │   │       ├── HolyGrail_Production_Review_Checklist.docx.md
│   │   │   │       └── HolyGrail_Style_Guide.docx.md
│   │   │   └── source-docx
│   │   │       ├── HGR_Agent_Model_Register.docx
│   │   │       ├── HGR_Backend_Checklist_v3_Final.docx
│   │   │       ├── HGR_Mission_Flow.docx
│   │   │       ├── HGR_Mission_Flow_v1_1.docx
│   │   │       ├── HGR_Mission_Flow_v2.docx
│   │   │       ├── HolyGrail_Design_Checklist.docx
│   │   │       ├── HolyGrail_Development_Standards.docx
│   │   │       ├── HolyGrail_Frontend_Design_3.docx
│   │   │       ├── HolyGrail_Production_Review_Checklist.docx
│   │   │       └── HolyGrail_Style_Guide.docx
│   │   ├── 2026-05-22
│   │   │   ├── # Local-First Error Handling Standa.txt
│   │   │   ├── # Local-First Security Architecture.txt
│   │   │   ├── Phase_25_completion_summary.md
│   │   │   ├── Phase_26_completion_summary.md
│   │   │   ├── Phase_27_completion_summary.md
│   │   │   ├── README.md
│   │   │   └── UI_UX_wireframe_review_original_2026-05-21.txt
│   │   ├── 2026-06-12
│   │   │   ├── ast-vs-regex-comparison-2026-04-14.md
│   │   │   ├── BLUEPRINT_SPEC.md
│   │   │   ├── codex-baseline-findings-2026-04-14.md
│   │   │   ├── Debugging_Error_Sweep_Plan.md
│   │   │   ├── end-to-end-review-2026-04-15.md
│   │   │   ├── fix_plan_2026-05-22.md
│   │   │   ├── Frontend_Phase_Updates.md
│   │   │   ├── HGR_Gap_Report_1.md
│   │   │   ├── HGR_Phased_Build_Plan.md
│   │   │   ├── HGR_Phased_Build_Plan_1.md
│   │   │   ├── mission-control-ui-ux-update-plan-2026-05-22.md
│   │   │   ├── Phase_01_Fix_Model_Layer.md
│   │   │   ├── Phase_02_CEO_Contract.md
│   │   │   ├── Phase_03_Specialist_Codegen.md
│   │   │   ├── Phase_03_to_07_Intelligence_Layer.md
│   │   │   ├── Phase_04_PM_Cognition.md
│   │   │   ├── Phase_08_to_11_Smelt_Cycle.md
│   │   │   ├── Phase_12_Equivalence_Verification_Harness.md
│   │   │   ├── Phase_12_to_18_Quality_Production.md
│   │   │   ├── Phase_13_Security_Compliance_Agents.md
│   │   │   ├── Phase_14_Dependency_Absorption_Engine.md
│   │   │   ├── Phase_15_Token_Cost_Ledger.md
│   │   │   ├── Phase_16_Knowledge_Lake_Embeddings.md
│   │   │   ├── Phase_17_DR_Release_Hardening.md
│   │   │   ├── Phase_18_Reproducible_Demo_Missions.md
│   │   │   ├── Phase_19_Agent_Prompt_Intelligence.md
│   │   │   ├── Phase_20_CEO_and_Support_Agent_Workflows.md
│   │   │   ├── Phase_21_Pod_Agent_Workflow_Depth.md
│   │   │   ├── Phase_22_Runtime_QC_TESTDATA_RQCA.md
│   │   │   ├── Phase_23_DEPABS_Execution.md
│   │   │   ├── Phase_24_PORT_Cross_Pod.md
│   │   │   ├── Phase_25_Prompt_Versioning_AI_Safety.md
│   │   │   ├── Phase_26_Production_Hardening.md
│   │   │   ├── Phase_27_Mission_Control_Convergence.md
│   │   │   ├── phased-update-plan-validated-2026-04-14.md
│   │   │   ├── production-remediation-plan-2026-04-17.md
│   │   │   ├── production_code_review_2026-05-22.md
│   │   │   ├── QC_Master_Checklist.md
│   │   │   └── review-todo-action-plan-2026-04-15.md
│   │   ├── 2026-06-13
│   │   │   ├── LONG_DURATION_RELIABILITY_QUALIFICATION.md
│   │   │   ├── PHASED_UPDATE_PLAN.md
│   │   │   ├── RELEASE_COMPLETION_PLAN.md
│   │   │   ├── REPOSITORY_BUILD_MAP_2026-03-29.md
│   │   │   ├── ROADMAP.md
│   │   │   ├── SMELT_CYCLE_RUNTIME_MAPPING_2026-03-04.md
│   │   │   └── SPRINT_BACKLOG.md
│   │   ├── 2026-06-27
│   │   │   ├── API_SPECIFICATION_GUIDE.md
│   │   │   ├── LEGACY_PROFILE_ID_MAPPING_INDEX.md
│   │   │   ├── OPERATIONS_DR_PLAYBOOK.md
│   │   │   └── README.md
│   │   ├── 2026-07-03
│   │   │   ├── AGENT_PROTOCOL_BUS_DATA_SYSTEMS_PLAN.md
│   │   │   ├── AUDIT_PLAN.md
│   │   │   ├── CURRENT_TODO_OLDER_HISTORY.md
│   │   │   ├── FIRST_FULL_SYSTEM_RUN_FINDINGS_2026-06-30.md
│   │   │   ├── HANDOFF_CURRENT_OLDER_HISTORY.md
│   │   │   ├── MISSION_TESTS_SESSION_LOG_2026-06-30.md
│   │   │   ├── PROTOCOL_BUS_LANE_ACTIVATION_PLAN.md
│   │   │   ├── PROTOCOL_BUS_MISSION_BATTERY_PLAN.md
│   │   │   ├── README.md
│   │   │   ├── STACK_REMEDIATION_PLAN_2026-07-01.md
│   │   │   └── UPDATE_PLAN_VERIFICATION_HARDENING_2026-06-29.md
│   │   ├── 2026-11-13
│   │   │   ├── GEMINI_NEXT_PHASE_PLAN_2026-11-13.md
│   │   │   └── GEMINI_REVIEW_FINDINGS_2026-11-13.md
│   │   ├── factory-era
│   │   │   ├── benchmarks
│   │   │   │   └── sovereigns_of_the_arcane_prompt.txt
│   │   │   ├── reviews
│   │   │   │   └── theFactory_Deep_Code_Review_2026-08-18.md
│   │   │   ├── runbooks
│   │   │   │   ├── dedicated_agent_canary_runbook.md
│   │   │   │   ├── dr_validation_runbook.md
│   │   │   │   └── qualification_matrix_runbook.md
│   │   │   ├── screenshots
│   │   │   │   ├── 01-home.png
│   │   │   │   ├── 02-chat.png
│   │   │   │   ├── 03-builder.png
│   │   │   │   ├── 04-missions.png
│   │   │   │   ├── 05-mission-history.png
│   │   │   │   ├── 06-projects.png
│   │   │   │   ├── 07-agents.png
│   │   │   │   ├── 08-logicnodes.png
│   │   │   │   ├── 09-protocol-bus.png
│   │   │   │   ├── 10-alerts.png
│   │   │   │   ├── 11-performance.png
│   │   │   │   ├── 12-databases.png
│   │   │   │   ├── 13-repo-import.png
│   │   │   │   ├── 14-audit-log.png
│   │   │   │   ├── 15-settings.png
│   │   │   │   └── 16-mission-detail.png
│   │   │   ├── ADR_35_AGENT_RUNTIME_TOPOLOGY_2026-03-04.md
│   │   │   ├── ADR_DESIGN_RECONCILIATION_2026-08-01.md
│   │   │   ├── ADR_MISSION_FLOW_V2_STATUS_2026-03-08.md
│   │   │   ├── ADR_STRATEGIC_DEFERRED_SCOPE_DECISIONS_2026-03-08.md
│   │   │   ├── ADR_V2_MISSION_FLOW_ADOPTION_DESIGN_2026-03-08.md
│   │   │   ├── AGENT_LLM_PROVIDER_MODEL_MATRIX_2026-03-02.md
│   │   │   ├── AGENT_PERSONA_STANDARDS_EVIDENCE_2026-03-02.md
│   │   │   ├── AGENT_RUNTIME_SPLIT_PLAN.md
│   │   │   ├── AGENT_SCALING_AND_HEARTBEAT_FACTORY.md
│   │   │   ├── AGENT_SERVICE_KEY_ISOLATION_FACTORY_2026-04-15.md
│   │   │   ├── APPLICATION_INTELLIGENCE_MAP.md
│   │   │   ├── BLUEPRINT_MAP.md
│   │   │   ├── CANARY_BUILD_ARTIFACT_REGRESSION.md
│   │   │   ├── CHAT_TO_MISSION_FINDINGS_2026-08-12.md
│   │   │   ├── CURRENT_TODO_FACTORY_2026-12-19.md
│   │   │   ├── DATA_CLASSIFICATION_POLICY.md
│   │   │   ├── DEMO_MISSION_SETUP.md
│   │   │   ├── DEPENDENCY_ABSORPTION_DOCTRINE.md
│   │   │   ├── DESIGN_TRACEABILITY.md
│   │   │   ├── DESIGN_VS_BUILD_AUDIT_2026-08-01.md
│   │   │   ├── EDCP_PHASE_PLAN.md
│   │   │   ├── ELECTRON_INSTALLER_FACTORY_2026-12-12.md
│   │   │   ├── ERROR_CODES_FACTORY.md
│   │   │   ├── EXPANDED_AGENT_ROSTER_PLAN.md
│   │   │   ├── FULL_APP_CODE_REVIEW_FINDINGS_2026-07-05.md
│   │   │   ├── FUTURE_FEATURES_2026-12-12.md
│   │   │   ├── HANDOFF_FACTORY_2026-12-19.md
│   │   │   ├── IMPLEMENTATION_PLAN_2026-12-12.md
│   │   │   ├── IMPLEMENTATION_STATUS_FACTORY_2026-12-16.md
│   │   │   ├── LANGUAGE_COVERAGE_FINDINGS_2026-08-27.md
│   │   │   ├── LANGUAGE_MATURITY.md
│   │   │   ├── LIVE_E2E_VALIDATION_2026-12-16.md
│   │   │   ├── LOCAL_FIRST_COMPLIANCE_PLAN.md
│   │   │   ├── LOGICNODE_SCHEMA.md
│   │   │   ├── MISSION_CONTROL_README_FACTORY.md
│   │   │   ├── MISSION_FLOW_V2.md
│   │   │   ├── MISSION_TAXONOMY.md
│   │   │   ├── PRIVACY_POLICY.md
│   │   │   ├── PROJECT_CONTINUITY_BUS.md
│   │   │   ├── PROTOCOL_BUS_PROGRAM_ROADMAP.md
│   │   │   ├── PROTOCOL_ENVELOPES_FACTORY_2026-12-18.md
│   │   │   ├── README.md
│   │   │   ├── REPO_ZIP_IMPORT_MIGRATION_PLAN.md
│   │   │   ├── REPOSITORY_BUILD_MAP_2026-06-13.md
│   │   │   ├── RUNTIME_AND_AGENT_BASE.md
│   │   │   ├── RUNTIME_QC_AND_TEST_ENVIRONMENTS.md
│   │   │   ├── SECURITY_COMPLIANCE_MODULE.md
│   │   │   ├── SEMANTIC_BUS_PLAN.md
│   │   │   ├── SENSITIVE_CODE_HANDLING_POLICY.md
│   │   │   ├── TEN_OUT_OF_TEN_ENTERPRISE_PLAN.md
│   │   │   ├── TERMS_OF_SERVICE.md
│   │   │   ├── theFactory_Audit_2026-12-12.md
│   │   │   ├── UPGRADE_RECONCILIATION_PLAN_2026-08-01.md
│   │   │   ├── WHAT_THEFACTORY_IS_AND_IS_NOT.md
│   │   │   └── WORK_QUEUE.md
│   │   ├── plans
│   │   │   ├── COMPLETION_PLAN_2026-10-26.md
│   │   │   ├── FULL_APP_REMEDIATION_PLAN_2026-07-05.md
│   │   │   ├── PM_SOW_FACTORY_PLAN_2026-08-17.md
│   │   │   ├── PRODUCTION_COMPLETION_PLAN.md
│   │   │   └── STUCK_MISSIONS_PLAN_2026-08-27.md
│   │   └── README.md
│   ├── codex
│   │   ├── DEFINITION_OF_DONE.md
│   │   └── REVIEW_CHECKLIST.md
│   ├── diagrams
│   │   ├── 01_system_context.mermaid
│   │   ├── 02_container_architecture.mermaid
│   │   ├── 03_component_orchestrator.mermaid
│   │   ├── 04_component_api_gateway.mermaid
│   │   ├── 05_component_protocol_bus.mermaid
│   │   ├── 06_production_lifecycle_sequence.mermaid
│   │   ├── 07_studio_roster.mermaid
│   │   ├── 08_data_information_flow.mermaid
│   │   ├── 09_security_trust_boundaries.mermaid
│   │   ├── 10_deployment_infrastructure.mermaid
│   │   └── README.md
│   ├── evidence
│   │   ├── canary-runs
│   │   │   ├── dedicated_agent_canary_julia_20260308T043002Z.json
│   │   │   ├── dedicated_agent_canary_julia_20260308T173500Z.json
│   │   │   ├── dedicated_agent_canary_julia_20260529T024601Z.json
│   │   │   ├── dedicated_agent_canary_julia_20260529T025335Z.json
│   │   │   ├── dedicated_agent_canary_julia_20260529T025729Z.json
│   │   │   ├── dedicated_agent_canary_kotlin_20260308T043002Z.json
│   │   │   ├── dedicated_agent_canary_kotlin_20260308T173500Z.json
│   │   │   ├── dedicated_agent_canary_kotlin_20260529T024601Z.json
│   │   │   ├── dedicated_agent_canary_kotlin_20260529T025335Z.json
│   │   │   ├── dedicated_agent_canary_kotlin_20260529T025729Z.json
│   │   │   ├── dedicated_agent_canary_python_20260308T043002Z.json
│   │   │   ├── dedicated_agent_canary_python_20260308T173500Z.json
│   │   │   ├── dedicated_agent_canary_python_20260529T023049Z.json
│   │   │   ├── dedicated_agent_canary_python_20260529T024601Z.json
│   │   │   ├── dedicated_agent_canary_python_20260529T025335Z.json
│   │   │   ├── dedicated_agent_canary_python_20260529T025729Z.json
│   │   │   ├── dedicated_agent_canary_rust_20260308T043002Z.json
│   │   │   ├── dedicated_agent_canary_rust_20260308T173500Z.json
│   │   │   ├── dedicated_agent_canary_rust_20260529T024601Z.json
│   │   │   ├── dedicated_agent_canary_rust_20260529T025335Z.json
│   │   │   └── dedicated_agent_canary_rust_20260529T025729Z.json
│   │   ├── agent_model_inventory_latest.json
│   │   ├── agent_validation_all_41_agents.json
│   │   ├── brownfield_benchmark_2026-11-14.json
│   │   ├── brownfield_benchmark_2026-11-16.json
│   │   ├── brownfield_benchmark_2026-12-14.json
│   │   ├── brownfield_benchmark_2026-12-17.json
│   │   ├── brownfield_benchmark_2026-12-18.json
│   │   ├── brownfield_benchmark_latest.json
│   │   ├── brownfield_benchmark_latest.md
│   │   ├── dedicated_agent_canary_full_dedicated_local_2026-04-15.json
│   │   ├── dedicated_agent_canary_full_dedicated_strict_2026-03-09.json
│   │   ├── dedicated_agent_canary_trend_2026-03-08.json
│   │   ├── dedicated_agent_canary_trend_history.jsonl
│   │   ├── dedicated_agent_canary_trend_latest.json
│   │   ├── demo_mission_20261028_182201.json
│   │   ├── dr_drill_phase26_20260519_232452.json
│   │   ├── dr_drill_phase26_20260519_234143.json
│   │   ├── dr_drill_phase26_latest.json
│   │   ├── dr_tls_verification_2026-05-22.md
│   │   ├── end_state_live_proof_20260816.json
│   │   ├── end_state_live_proof_20260817.json
│   │   ├── frontend_style_guide_compliance_2026-03-03.md
│   │   ├── langgraph_postgres_recovery_qualification_latest.json
│   │   ├── langgraph_v2_prototype_matrix_2026-03-08.json
│   │   ├── langgraph_v2_prototype_matrix_history.jsonl
│   │   ├── langgraph_v2_prototype_matrix_latest.json
│   │   ├── language_verification_20_languages.json
│   │   ├── live_demo_sprint5_2026-05-25.json
│   │   ├── mission_artifact_qualification_dedicated_2026-03-08.json
│   │   ├── mission_artifact_qualification_full_dedicated_local_2026-04-15.json
│   │   ├── mission_artifact_qualification_full_dedicated_strict_2026-03-09.json
│   │   ├── mission_artifact_qualification_history.jsonl
│   │   ├── mission_artifact_qualification_latest.json
│   │   ├── mission_artifact_qualification_shared_2026-03-08.json
│   │   ├── mission_artifact_qualification_v1_1_latest.json
│   │   ├── mission_control_ux_lockin_2026-07-02.md
│   │   ├── model_inventory_latest.json
│   │   ├── operator_route_oidc_matrix_2026-03-08.json
│   │   ├── operator_route_oidc_matrix_history.jsonl
│   │   ├── operator_route_oidc_matrix_latest.json
│   │   ├── phase12_builder_repo_validation_2026-03-03.md
│   │   ├── phase13_script_validation_2026-03-03.md
│   │   ├── phase13_smoke_latest.json
│   │   ├── phase14_legacy_reconciliation_2026-03-03.md
│   │   ├── phase15_live_integration_validation_2026-03-03.md
│   │   ├── phase16_data_system_activation_validation_2026-03-03.md
│   │   ├── phase17_dr_release_hardening_2026-05-19.json
│   │   ├── phase17_neo4j_feature_flag_validation_2026-03-03.md
│   │   ├── phase18_demo_missions_latest.json
│   │   ├── phase18_object_storage_validation_2026-03-03.md
│   │   ├── phase19_20_prompt_workflow_2026-05-19.json
│   │   ├── phase21_pod_workflow_depth_2026-05-20.json
│   │   ├── phase22_23_runtime_qc_depabs_2026-05-20.json
│   │   ├── phase23_langgraph_baseline_validation_2026-03-03.md
│   │   ├── phase24_langgraph_postgres_checkpointer_validation_2026-03-03.md
│   │   ├── phase25_word_doc_audit_and_langgraph_runtime_visibility_2026-03-03.md
│   │   ├── phase26_langgraph_live_recovery_validation_2026-03-03.md
│   │   ├── phase26_langgraph_postgres_live_recovery_qualification_2026-03-03.json
│   │   ├── phase27_final_release_qualification_2026-05-19.md
│   │   ├── phase27_mission_control_live_transport_validation_2026-03-04.md
│   │   ├── phase28_smelt_cycle_runtime_reconciliation_validation_2026-03-04.md
│   │   ├── phase29_topology_and_security_adr_validation_2026-03-04.md
│   │   ├── phase30_auth_mode_and_dedicated_profile_validation_2026-03-04.md
│   │   ├── phase31_dedicated_agent_binding_scheduler_validation_2026-03-04.md
│   │   ├── phase32_optional_data_plane_observability_validation_2026-03-04.md
│   │   ├── phase33_extended_data_plane_live_qualification_validation_2026-03-04.md
│   │   ├── phase34_mission_control_advanced_operator_ux_validation_2026-03-04.md
│   │   ├── phase35_mission_artifact_runtime_integrity_validation_2026-03-08.md
│   │   ├── phase36_frontend_budget_a11y_enforcement_2026-03-08.md
│   │   ├── phase37_strategy_auth_canary_2026-03-08.md
│   │   ├── phase38_qualification_matrix_automation_2026-03-08.md
│   │   ├── phase39_llm_node_wiring_hardening_2026-03-08.md
│   │   ├── phase3_agent_harness_verification_2026-11-13.json
│   │   ├── phase3_non_ascii_smoke_latest.json
│   │   ├── phase40_supply_chain_and_secret_hygiene.md
│   │   ├── phase41_build_and_package_artifact_pipeline.md
│   │   ├── phase42_shared_state_and_api_convergence.md
│   │   ├── phase43_ai_safety_prompt_governance_eval_gates.md
│   │   ├── phase44_infrastructure_backup_restore_incident_readiness.md
│   │   ├── phase45_mission_control_convergence_and_final_release_qualification.md
│   │   ├── phase4_dependency_provisioner_verification_2026-11-13.json
│   │   ├── phase5_repo_understanding_verification_2026-11-13.json
│   │   ├── phase6_baseline_equivalence_verification_2026-11-13.json
│   │   ├── phase7_sliced_execution_pr_delivery_2026-11-13.json
│   │   ├── pod_language_extraction_2026-03-03.md
│   │   ├── protocol_bus_mission_battery_latest.json
│   │   ├── qualification_gate_summary_latest.json
│   │   ├── qualification_gate_summary_phase17_2026-05-19.json
│   │   ├── reliability_qualification_baseline_2026-03-03.json
│   │   ├── reliability_qualification_baseline_2026-06-26.json
│   │   ├── remaining_live_proof_20260817.json
│   │   ├── repo_zip_phases_5_7_verification_20260821.md
│   │   ├── s1_01_live_generation_go_20260811.json
│   │   ├── s1_01_live_generation_go_20260812.json
│   │   ├── s502_cost_ledger_live_2026-05-29.json
│   │   ├── s503_gemini_embeddings_live_2026-05-29.json
│   │   ├── s5_handoff_findings_2026-05-28.md
│   │   ├── sovereigns_benchmark_baseline.md
│   │   ├── tier1_specialist_rerun2_20261209.json
│   │   ├── tier1_specialist_rerun3_20261209.json
│   │   ├── tier1_specialist_rerun4_20261209.json
│   │   ├── tier1_specialist_rerun5_20261209.json
│   │   ├── tier1_specialist_rerun6_20261209.json
│   │   ├── tier1_specialist_rerun_20261209.json
│   │   ├── tier1_specialist_validation_20261209.json
│   │   ├── tier23_specialist_rerun2_20261210.json
│   │   ├── tier23_specialist_rerun3_20261210.json
│   │   ├── tier23_specialist_rerun_20261210.json
│   │   ├── tier23_specialist_validation_20261210.json
│   │   └── word_doc_extraction_2026-03-08.json
│   ├── images
│   │   ├── changes.png
│   │   ├── producer.png
│   │   └── shoot.png
│   ├── openapi
│   │   ├── accepted-breaks.json
│   │   ├── api-gateway.v1.json
│   │   └── orchestrator.v1.json
│   ├── runbooks
│   │   ├── dr_validation_runbook.md
│   │   ├── optional_data_plane_incident_runbook.md
│   │   ├── paid_smoke_runbook.md
│   │   ├── protocol_bus_incident_runbook.md
│   │   └── qualification_matrix_runbook.md
│   ├── setup
│   │   ├── 01-prerequisites-and-clone.md
│   │   ├── 02-environment-and-secrets.md
│   │   ├── 03-tls-certificates.md
│   │   ├── 04-launch-and-verify-stack.md
│   │   ├── 05-first-production.md
│   │   ├── 06-windows-desktop-build-and-install.md
│   │   ├── 07-verification-gates-and-troubleshooting.md
│   │   └── README.md
│   ├── user
│   │   ├── GETTING_STARTED.md
│   │   └── OPERATOR_GUIDE.md
│   ├── 00_PRODUCT_OVERVIEW.md
│   ├── ACCESSIBILITY_STATEMENT.md
│   ├── ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md
│   ├── AGENT_SCALING_AND_HEARTBEAT.md
│   ├── AGENT_SERVICE_KEY_ISOLATION.md
│   ├── API_INTEGRATION_GUIDE.md
│   ├── ARCHITECTURE.md
│   ├── ARCHITECTURE_DATA_FLOWS.md
│   ├── ARCHITECTURE_DIAGRAMS.md
│   ├── COMPLIANCE_EVIDENCE_MAPPING.md
│   ├── COMPOSE_ENVIRONMENT_PROFILES.md
│   ├── CURRENT_TODO.md
│   ├── DATA_CLASSIFICATION_POLICY.md
│   ├── DEPLOYMENT_DR_PLAYBOOK.md
│   ├── DESIGN_SYSTEM.md
│   ├── DEVELOPER_GUIDE.md
│   ├── DEVELOPER_ONBOARDING_GUIDE.md
│   ├── DIAGRAM_STANDARDS.md
│   ├── DOCUMENT_HISTORY.md
│   ├── DOCUMENTATION_INDEX.md
│   ├── DOCUMENTATION_STANDARDS.md
│   ├── ELECTRON_INSTALLER.md
│   ├── ERROR_CODES.md
│   ├── HANDOFF_CURRENT.md
│   ├── IMPLEMENTATION_STATUS.md
│   ├── KNOWLEDGE_LAKE_AND_EMBEDDINGS.md
│   ├── LICENSE_STRATEGY.md
│   ├── LLM_DELEGATION.md
│   ├── LLM_SAFETY_AND_DOCUMENT_PARSER.md
│   ├── METRICS_SOURCE_MODULES.md
│   ├── MODEL_PROMOTION_GOVERNANCE.md
│   ├── MODELS_AND_DOMAIN_SCHEMA.md
│   ├── OBJECT_STORE_MIGRATION.md
│   ├── OBSERVABILITY_STACK.md
│   ├── OPERATIONS_RUNBOOK.md
│   ├── ORCHESTRATOR_MAIN.md
│   ├── PRIVACY_POLICY.md
│   ├── PRODUCTION_STANDARDS_REFERENCES.md
│   ├── PROMPT_REGISTRY_AND_ASSETS.md
│   ├── PROTOCOL_ENVELOPES.md
│   ├── README.md
│   ├── RELEASE_TRUST_PROMOTION_GATE.md
│   ├── REPOSITORY_BUILD_MAP_2026-12-26.md
│   ├── ROUTES_REFERENCE.md
│   ├── SCHEMA_REGISTRY_AND_VERSIONING.md
│   ├── SECURITY_ALERT_REMEDIATION.md
│   ├── SECURITY_COMPLIANCE_MODULE.md
│   ├── SETTINGS_REFERENCE.md
│   ├── STORAGE_LAYER.md
│   ├── STUDIO_FOUNDATION.md
│   ├── SUPPORTING_MODULES.md
│   ├── TERMS_OF_SERVICE.md
│   ├── TESTING_QUALITY_GATES.md
│   ├── TRACING.md
│   └── WINDOWS_RELEASE_CHECKLIST.md
├── protocol
│   └── topics.yaml
├── schemas
│   └── event.envelope.schema.json
├── scripts
│   ├── backup_postgres.ps1
│   ├── check_api_breaks.py
│   ├── check_coverage_thresholds.py
│   ├── check_env.py
│   ├── check_file_sizes.py
│   ├── check_image_pins.py
│   ├── check_image_size.py
│   ├── check_windows_installer.py
│   ├── debug_sweep.ps1
│   ├── dora_metrics_summary.py
│   ├── dr_drill.ps1
│   ├── export_agent_model_inventory.py
│   ├── export_openapi.py
│   ├── force_stop.py
│   ├── generate_agent_service_keys.py
│   ├── generate_build_map.py
│   ├── generate_dev_tls_certs.ps1
│   ├── generate_dev_tls_certs.sh
│   ├── generate_doc_index.py
│   ├── generate_error_codes.py
│   ├── generate_postgres_tls_certs.py
│   ├── generate_prompt_manifest.py
│   ├── generate_settings_docs.py
│   ├── image_manifest.py
│   ├── make_c2pa_cert.py
│   ├── migrate_object_store.py
│   ├── normalize_document_headers.py
│   ├── operator_route_auth_matrix_qualification.ps1
│   ├── operator_route_auth_matrix_qualification.py
│   ├── paid_smoke.py
│   ├── perf_smoke.ps1
│   ├── perf_smoke.py
│   ├── phase17_release_hardening_evidence.py
│   ├── pre_deploy_check.ps1
│   ├── preload_desktop_images.py
│   ├── prepare_zap_scan.py
│   ├── production_review_audit.py
│   ├── promotion_gate.py
│   ├── prune_audit_tables.py
│   ├── publish_release.py
│   ├── qualification_gate_summary.py
│   ├── release_plan.py
│   ├── reliability_qualification.ps1
│   ├── reliability_qualification.py
│   ├── restore_postgres.ps1
│   ├── rotate_secrets.sh
│   ├── run_automated_dr_drill.py
│   ├── sync_version.py
│   ├── update_feed.mjs
│   ├── validate_documentation.py
│   ├── validate_schemas.py
│   ├── verify_audit_export.py
│   ├── verify_backup_artifacts.py
│   ├── verify_release_evidence.py
│   ├── verify_release_tag.sh
│   ├── verify_reliability_evidence.py
│   ├── wait_for_stack_ready.sh
│   └── write_ci_env.sh
├── services
│   ├── api-gateway
│   │   ├── api_gateway
│   │   │   ├── routers
│   │   │   │   ├── __init__.py
│   │   │   │   ├── audit.py
│   │   │   │   ├── maintenance.py
│   │   │   │   ├── operations.py
│   │   │   │   ├── productions.py
│   │   │   │   ├── stream.py
│   │   │   │   └── system.py
│   │   │   ├── __init__.py
│   │   │   ├── auth.py
│   │   │   ├── caller.py
│   │   │   ├── files.py
│   │   │   ├── gateway_metrics.py
│   │   │   ├── health.py
│   │   │   ├── http_middleware.py
│   │   │   ├── main.py
│   │   │   ├── middleware.py
│   │   │   ├── openapi_schema.py
│   │   │   ├── proxy.py
│   │   │   ├── rate_limit.py
│   │   │   ├── settings.py
│   │   │   ├── stream_helpers.py
│   │   │   ├── studio_health.py
│   │   │   └── tracing.py
│   │   ├── Dockerfile
│   │   └── requirements.txt
│   ├── dashboard
│   │   ├── dashboard
│   │   │   ├── __init__.py
│   │   │   ├── main.py
│   │   │   └── tracing.py
│   │   ├── Dockerfile
│   │   └── requirements.txt
│   ├── orchestrator
│   │   ├── orchestrator
│   │   │   ├── knowledge
│   │   │   │   └── film
│   │   │   │       ├── core
│   │   │   │       │   ├── ad.md
│   │   │   │       │   ├── explainer.md
│   │   │   │       │   ├── faceless.md
│   │   │   │       │   ├── music_video.md
│   │   │   │       │   └── story.md
│   │   │   │       ├── guides
│   │   │   │       │   ├── ad-claims.md
│   │   │   │       │   ├── captions.md
│   │   │   │       │   ├── consistent-characters.md
│   │   │   │       │   ├── cutting-continuity.md
│   │   │   │       │   ├── designed-look.md
│   │   │   │       │   ├── dialogue.md
│   │   │   │       │   ├── endings.md
│   │   │   │       │   ├── episodes.md
│   │   │   │       │   ├── facts.md
│   │   │   │       │   ├── features.md
│   │   │   │       │   ├── flashing.md
│   │   │   │       │   ├── generatable-shots.md
│   │   │   │       │   ├── hooks.md
│   │   │   │       │   ├── learning.md
│   │   │   │       │   ├── lifelike-look.md
│   │   │   │       │   ├── music-cuts.md
│   │   │   │       │   ├── narration.md
│   │   │   │       │   ├── originality.md
│   │   │   │       │   ├── refused-prompts.md
│   │   │   │       │   ├── review-notes.md
│   │   │   │       │   ├── scoping.md
│   │   │   │       │   ├── shot-prompts.md
│   │   │   │       │   ├── sound-review.md
│   │   │   │       │   ├── subtext.md
│   │   │   │       │   ├── thumbnail-title.md
│   │   │   │       │   └── vertical.md
│   │   │   │       ├── manifest.json
│   │   │   │       └── README.md
│   │   │   ├── llm_delegation
│   │   │   │   ├── __init__.py
│   │   │   │   ├── agents.py
│   │   │   │   ├── anthropic_api.py
│   │   │   │   ├── capabilities.py
│   │   │   │   ├── config.py
│   │   │   │   ├── gemini_api.py
│   │   │   │   ├── health.py
│   │   │   │   ├── metrics.py
│   │   │   │   ├── ollama_api.py
│   │   │   │   ├── openai_api.py
│   │   │   │   ├── providers.py
│   │   │   │   ├── sample_api.py
│   │   │   │   ├── text.py
│   │   │   │   └── transport.py
│   │   │   ├── migrations
│   │   │   │   ├── V001_initial_runtime_schema.sql
│   │   │   │   ├── V002_build_artifact_runtime_schema.sql
│   │   │   │   ├── V003_review_approval_runtime_schema.sql
│   │   │   │   ├── V004_review_approval_expiry_and_hmac.sql
│   │   │   │   ├── V005_project_audit_event_schema.sql
│   │   │   │   ├── V006_runtime_qc_schema.sql
│   │   │   │   ├── V007_llm_usage_ledger_schema.sql
│   │   │   │   ├── V008_audit_table_retention.sql
│   │   │   │   ├── V009_immutable_audit.sql
│   │   │   │   ├── V010_project_continuity_bus.sql
│   │   │   │   ├── V011_database_performance_indexes.sql
│   │   │   │   ├── V012_project_decisions_and_versions.sql
│   │   │   │   ├── V013_llm_usage_telemetry.sql
│   │   │   │   ├── V014_llm_prompt_cache_telemetry.sql
│   │   │   │   ├── V015_productions.sql
│   │   │   │   ├── V016_studio_spend.sql
│   │   │   │   ├── V017_studio_benchmark.sql
│   │   │   │   ├── V018_knowledge_playbooks.sql
│   │   │   │   ├── V019_studio_text_spend.sql
│   │   │   │   ├── V020_spend_outlives_productions.sql
│   │   │   │   ├── V021_studio_spend_submission.sql
│   │   │   │   ├── V022_studio_jobs.sql
│   │   │   │   ├── V023_stop_requests.sql
│   │   │   │   ├── V025_studio_audit.sql
│   │   │   │   ├── V026_trash_and_tombstones.sql
│   │   │   │   ├── V027_studio_upkeep.sql
│   │   │   │   ├── V028_studio_idempotency.sql
│   │   │   │   └── V029_job_reference.sql
│   │   │   ├── routes
│   │   │   │   ├── productions
│   │   │   │   │   ├── __init__.py
│   │   │   │   │   ├── _jobs.py
│   │   │   │   │   ├── _shared.py
│   │   │   │   │   ├── briefing.py
│   │   │   │   │   ├── filming.py
│   │   │   │   │   ├── generation.py
│   │   │   │   │   ├── library.py
│   │   │   │   │   ├── records.py
│   │   │   │   │   ├── screening.py
│   │   │   │   │   ├── trash.py
│   │   │   │   │   └── writing.py
│   │   │   │   ├── __init__.py
│   │   │   │   ├── _deps.py
│   │   │   │   ├── audit.py
│   │   │   │   ├── internal.py
│   │   │   │   ├── operations.py
│   │   │   │   └── probes.py
│   │   │   ├── studio
│   │   │   │   ├── providers
│   │   │   │   │   ├── __init__.py
│   │   │   │   │   ├── elevenlabs.py
│   │   │   │   │   ├── gemini.py
│   │   │   │   │   ├── ordering.py
│   │   │   │   │   ├── polling.py
│   │   │   │   │   └── xai.py
│   │   │   │   ├── __init__.py
│   │   │   │   ├── activity.py
│   │   │   │   ├── art.py
│   │   │   │   ├── benchmark.py
│   │   │   │   ├── bible.py
│   │   │   │   ├── brief.py
│   │   │   │   ├── changes.py
│   │   │   │   ├── cost.py
│   │   │   │   ├── creative_record.py
│   │   │   │   ├── direction.py
│   │   │   │   ├── edit.py
│   │   │   │   ├── episode.py
│   │   │   │   ├── feature.py
│   │   │   │   ├── final_review.py
│   │   │   │   ├── media_providers.py
│   │   │   │   ├── narration.py
│   │   │   │   ├── personas.py
│   │   │   │   ├── platform_specs.py
│   │   │   │   ├── playbooks.py
│   │   │   │   ├── producer.py
│   │   │   │   ├── production_records.py
│   │   │   │   ├── production_tiers.py
│   │   │   │   ├── project_guidance.py
│   │   │   │   ├── provenance.py
│   │   │   │   ├── qc.py
│   │   │   │   ├── rights.py
│   │   │   │   ├── roster.py
│   │   │   │   ├── routing.py
│   │   │   │   ├── sample_media.py
│   │   │   │   ├── sample_script.py
│   │   │   │   ├── script.py
│   │   │   │   ├── shoot.py
│   │   │   │   ├── shots.py
│   │   │   │   ├── sound.py
│   │   │   │   ├── status_sheet.py
│   │   │   │   ├── storage_policy.py
│   │   │   │   └── workload.py
│   │   │   ├── __init__.py
│   │   │   ├── agent_integrations.py
│   │   │   ├── agent_personas.py
│   │   │   ├── agent_registry.py
│   │   │   ├── alerts.py
│   │   │   ├── auth.py
│   │   │   ├── backup_database.py
│   │   │   ├── backup_files.py
│   │   │   ├── boot.py
│   │   │   ├── data_plane_metrics.py
│   │   │   ├── database_access.py
│   │   │   ├── database_probe.py
│   │   │   ├── database_setup.py
│   │   │   ├── heartbeat_service.py
│   │   │   ├── http_outcomes.py
│   │   │   ├── idempotency.py
│   │   │   ├── job_fence.py
│   │   │   ├── job_keeper.py
│   │   │   ├── job_stop.py
│   │   │   ├── llm_pricing.py
│   │   │   ├── llm_safety.py
│   │   │   ├── main.py
│   │   │   ├── migrations.py
│   │   │   ├── models.py
│   │   │   ├── object_store.py
│   │   │   ├── orchestrator_metrics.py
│   │   │   ├── own_calls.py
│   │   │   ├── prompt_registry.py
│   │   │   ├── protocol.py
│   │   │   ├── protocol_bus_consumer.py
│   │   │   ├── protocol_bus_emissions.py
│   │   │   ├── protocol_bus_producer.py
│   │   │   ├── readiness.py
│   │   │   ├── render_client.py
│   │   │   ├── runtime.py
│   │   │   ├── sample_mode.py
│   │   │   ├── settings.py
│   │   │   ├── spend_settling.py
│   │   │   ├── storage.py
│   │   │   ├── storage_agents.py
│   │   │   ├── storage_assets.py
│   │   │   ├── storage_audit.py
│   │   │   ├── storage_benchmark.py
│   │   │   ├── storage_changes.py
│   │   │   ├── storage_core.py
│   │   │   ├── storage_job_views.py
│   │   │   ├── storage_jobs.py
│   │   │   ├── storage_knowledge.py
│   │   │   ├── storage_paging.py
│   │   │   ├── storage_productions.py
│   │   │   ├── storage_rows.py
│   │   │   ├── storage_shots.py
│   │   │   ├── storage_spend.py
│   │   │   ├── storage_takes.py
│   │   │   ├── storage_upkeep.py
│   │   │   ├── studio_art.py
│   │   │   ├── studio_backup.py
│   │   │   ├── studio_benchmark.py
│   │   │   ├── studio_changes.py
│   │   │   ├── studio_context.py
│   │   │   ├── studio_deletion.py
│   │   │   ├── studio_direction.py
│   │   │   ├── studio_export.py
│   │   │   ├── studio_files.py
│   │   │   ├── studio_final.py
│   │   │   ├── studio_generation.py
│   │   │   ├── studio_health.py
│   │   │   ├── studio_intake.py
│   │   │   ├── studio_jobs.py
│   │   │   ├── studio_maintenance.py
│   │   │   ├── studio_media.py
│   │   │   ├── studio_narration.py
│   │   │   ├── studio_package.py
│   │   │   ├── studio_qc.py
│   │   │   ├── studio_references.py
│   │   │   ├── studio_render.py
│   │   │   ├── studio_restore_test.py
│   │   │   ├── studio_screening.py
│   │   │   ├── studio_shoot.py
│   │   │   ├── studio_shot_review.py
│   │   │   ├── studio_sound.py
│   │   │   ├── studio_storage.py
│   │   │   ├── studio_takes.py
│   │   │   ├── studio_text_spend.py
│   │   │   ├── studio_writing.py
│   │   │   ├── system_maintenance.py
│   │   │   ├── tracing.py
│   │   │   └── work_pools.py
│   │   ├── Dockerfile
│   │   └── requirements.txt
│   ├── protocol-bus-mcp
│   │   ├── protocol_bus
│   │   │   ├── __init__.py
│   │   │   ├── delivery.py
│   │   │   ├── mcp_server.py
│   │   │   ├── messages.py
│   │   │   └── tracing.py
│   │   ├── Dockerfile
│   │   └── requirements.txt
│   └── render-worker
│       ├── render_worker
│       │   ├── __init__.py
│       │   ├── assemble.py
│       │   ├── c2pa_sign.py
│       │   ├── color.py
│       │   ├── main.py
│       │   ├── measure.py
│       │   ├── sample_clip.py
│       │   ├── timeline.py
│       │   ├── tools.py
│       │   └── work.py
│       ├── Dockerfile
│       └── requirements.txt
├── shared_runtime
│   ├── api_models
│   │   ├── __init__.py
│   │   ├── common.py
│   │   ├── files.py
│   │   ├── operations.py
│   │   ├── productions.py
│   │   ├── reports.py
│   │   └── studio.py
│   ├── __init__.py
│   ├── agent_auth.py
│   ├── agent_keys.py
│   ├── api_answers.py
│   ├── api_error_answers.py
│   ├── api_errors.py
│   ├── atomic_io.py
│   ├── audit_chain.py
│   ├── audit_identity.py
│   ├── body_limit.py
│   ├── config.py
│   ├── crypto_keystore.py
│   ├── crypto_signing.py
│   ├── cut_off.py
│   ├── environments.py
│   ├── errors.py
│   ├── flags.py
│   ├── health_items.py
│   ├── known_secrets.py
│   ├── logging_config.py
│   ├── pii_guard.py
│   ├── prompt_guard.py
│   ├── protocol.py
│   ├── recent_errors.py
│   ├── reference.py
│   ├── settings_catalog.py
│   ├── settings_report.py
│   ├── trace_context.py
│   └── version.py
├── tests
│   ├── contracts
│   │   ├── delete_v1_productions_production_id.json
│   │   ├── get.json
│   │   ├── get_health.json
│   │   ├── get_metrics.json
│   │   ├── get_readyz.json
│   │   ├── get_v1_audit.json
│   │   ├── get_v1_audit_export.json
│   │   ├── get_v1_audit_verify.json
│   │   ├── get_v1_maintenance_backups.json
│   │   ├── get_v1_maintenance_media_cleanup.json
│   │   ├── get_v1_maintenance_upkeep.json
│   │   ├── get_v1_operations_agent_events.json
│   │   ├── get_v1_operations_agent_integrations.json
│   │   ├── get_v1_operations_agents.json
│   │   ├── get_v1_operations_alerts.json
│   │   ├── get_v1_operations_events.json
│   │   ├── get_v1_operations_health.json
│   │   ├── get_v1_operations_settings.json
│   │   ├── get_v1_operations_summary.json
│   │   ├── get_v1_productions.json
│   │   ├── get_v1_productions_production_id.json
│   │   ├── get_v1_productions_production_id_acts.json
│   │   ├── get_v1_productions_production_id_assets.json
│   │   ├── get_v1_productions_production_id_assets_asset_id_content.json
│   │   ├── get_v1_productions_production_id_bible.json
│   │   ├── get_v1_productions_production_id_changes.json
│   │   ├── get_v1_productions_production_id_creative_record.json
│   │   ├── get_v1_productions_production_id_export.json
│   │   ├── get_v1_productions_production_id_masters.json
│   │   ├── get_v1_productions_production_id_masters_asset_id_provenance.json
│   │   ├── get_v1_productions_production_id_produce.json
│   │   ├── get_v1_productions_production_id_status_sheet.json
│   │   ├── get_v1_stream_state.json
│   │   ├── get_v1_studio_benchmark.json
│   │   ├── get_v1_studio_providers.json
│   │   ├── get_v1_studio_references.json
│   │   ├── get_v1_studio_spend.json
│   │   ├── post_v1_audit_key_changes.json
│   │   ├── post_v1_maintenance_backup.json
│   │   ├── post_v1_maintenance_diagnostics.json
│   │   ├── post_v1_maintenance_media_cleanup.json
│   │   ├── post_v1_maintenance_prune_audit.json
│   │   ├── post_v1_maintenance_restore.json
│   │   ├── post_v1_maintenance_restore_test.json
│   │   ├── post_v1_operations_alerts_alert_id_state.json
│   │   ├── post_v1_productions.json
│   │   ├── post_v1_productions_production_id_acts_act_review.json
│   │   ├── post_v1_productions_production_id_apply_changes.json
│   │   ├── post_v1_productions_production_id_approve_estimate.json
│   │   ├── post_v1_productions_production_id_changes.json
│   │   ├── post_v1_productions_production_id_cleanup.json
│   │   ├── post_v1_productions_production_id_delete_for_good.json
│   │   ├── post_v1_productions_production_id_lock_brief.json
│   │   ├── post_v1_productions_production_id_produce.json
│   │   ├── post_v1_productions_production_id_producer.json
│   │   ├── post_v1_productions_production_id_restore.json
│   │   ├── post_v1_productions_production_id_review.json
│   │   ├── post_v1_productions_production_id_rights_review.json
│   │   ├── post_v1_productions_production_id_script.json
│   │   ├── post_v1_productions_production_id_stop.json
│   │   ├── post_v1_studio_benchmark.json
│   │   ├── post_v1_studio_benchmark_stop.json
│   │   └── unknown_route.json
│   ├── eval
│   │   ├── conftest_eval.py
│   │   ├── test_prompt_registry_evals.py
│   │   └── test_safety_evals.py
│   ├── fixtures
│   │   ├── backups
│   │   │   └── studio-2.4.0.json
│   │   ├── extractors
│   │   │   ├── java_sample.java
│   │   │   ├── javascript_sample.js
│   │   │   ├── python_sample.py
│   │   │   ├── rust_sample.rs
│   │   │   └── typescript_sample.ts
│   │   ├── installed
│   │   │   ├── backend-2.3.0.env
│   │   │   ├── backend-2.4.0.env
│   │   │   └── backend-2.4.0.secrets.json
│   │   ├── upgrade
│   │   │   ├── app.ts
│   │   │   └── docker_stand_in.py
│   │   └── settings_cases.json
│   ├── load
│   │   └── locustfile.py
│   ├── scripts
│   │   ├── test_alertmanager_start.py
│   │   ├── test_backup_dr_scripts.py
│   │   ├── test_build_context.py
│   │   ├── test_check_api_breaks.py
│   │   ├── test_check_coverage_thresholds.py
│   │   ├── test_check_env_validation.py
│   │   ├── test_check_file_sizes.py
│   │   ├── test_dev_tls_certs.py
│   │   ├── test_dora_metrics_summary.py
│   │   ├── test_export_agent_model_inventory.py
│   │   ├── test_force_stop_volume_safety.py
│   │   ├── test_generate_agent_service_keys.py
│   │   ├── test_generate_doc_index.py
│   │   ├── test_image_supply_chain.py
│   │   ├── test_migrate_object_store.py
│   │   ├── test_operator_route_auth_matrix_qualification.py
│   │   ├── test_paid_smoke.py
│   │   ├── test_perf_smoke.py
│   │   ├── test_phase17_release_hardening_evidence.py
│   │   ├── test_preload_desktop_images.py
│   │   ├── test_production_review_audit.py
│   │   ├── test_promotion_gate.py
│   │   ├── test_qualification_gate_summary.py
│   │   ├── test_release_workflow.py
│   │   ├── test_reliability_qualification.py
│   │   ├── test_sync_version.py
│   │   ├── test_verify_audit_export.py
│   │   ├── test_verify_backup_artifacts.py
│   │   ├── test_verify_release_evidence.py
│   │   └── test_verify_reliability_evidence.py
│   ├── security
│   │   ├── test_outgoing_headers.py
│   │   ├── test_route_access.py
│   │   └── test_state_mutation_auth.py
│   ├── services
│   │   ├── api_contract.py
│   │   ├── ci_skip_gate.py
│   │   ├── error_format.py
│   │   ├── live_orchestrator.py
│   │   ├── live_stack_auth.py
│   │   ├── test_activity_log.py
│   │   ├── test_agent_core_unit.py
│   │   ├── test_agent_integrations_tiered_routing.py
│   │   ├── test_agent_personas_registry.py
│   │   ├── test_api_answers.py
│   │   ├── test_api_contract.py
│   │   ├── test_api_gateway_auth_mode_unit.py
│   │   ├── test_api_gateway_helpers_unit.py
│   │   ├── test_api_gateway_live_stream_unit.py
│   │   ├── test_atomic_io_unit.py
│   │   ├── test_auth_modes.py
│   │   ├── test_auth_unit.py
│   │   ├── test_ci_skip_gate.py
│   │   ├── test_compose_network_security.py
│   │   ├── test_crypto_signing_unit.py
│   │   ├── test_dashboard_snapshot.py
│   │   ├── test_data_care.py
│   │   ├── test_database_access.py
│   │   ├── test_database_diagnostics_unit.py
│   │   ├── test_database_outage.py
│   │   ├── test_desktop_upgrade.py
│   │   ├── test_distributed_tracing.py
│   │   ├── test_durable_jobs.py
│   │   ├── test_envelope_schema_contract.py
│   │   ├── test_error_answers.py
│   │   ├── test_errors_unit.py
│   │   ├── test_factory_error_handler_unit.py
│   │   ├── test_gateway_productions.py
│   │   ├── test_hardened_api_keys.py
│   │   ├── test_health.py
│   │   ├── test_idea_to_master.py
│   │   ├── test_installer_overlay.py
│   │   ├── test_live_backup_integration.py
│   │   ├── test_live_job_recovery.py
│   │   ├── test_live_production_flow_integration.py
│   │   ├── test_live_sample_film.py
│   │   ├── test_llm_delegation_providers_rho.py
│   │   ├── test_llm_delegation_retry_unit.py
│   │   ├── test_llm_delegation_unit.py
│   │   ├── test_llm_pricing.py
│   │   ├── test_logging_config_unit.py
│   │   ├── test_migrations_unit.py
│   │   ├── test_object_store_unit.py
│   │   ├── test_observability_metrics_unit.py
│   │   ├── test_old_backup.py
│   │   ├── test_orchestrator_agent_key_mode.py
│   │   ├── test_orchestrator_endpoints_extra.py
│   │   ├── test_orchestrator_main_helpers_unit.py
│   │   ├── test_orchestrator_production_runtime_guards_unit.py
│   │   ├── test_orchestrator_runtime_ready_unit.py
│   │   ├── test_owner_password.py
│   │   ├── test_pii_guard.py
│   │   ├── test_production_foundations.py
│   │   ├── test_prompt_guard.py
│   │   ├── test_prompt_integrity_unit.py
│   │   ├── test_protocol_and_auth.py
│   │   ├── test_protocol_bus_consumer.py
│   │   ├── test_protocol_bus_dedup.py
│   │   ├── test_protocol_bus_emissions.py
│   │   ├── test_protocol_bus_mcp.py
│   │   ├── test_protocol_bus_producer_unit.py
│   │   ├── test_provider_retries.py
│   │   ├── test_qc_bug_fixes_unit.py
│   │   ├── test_reference_number.py
│   │   ├── test_regression_contracts.py
│   │   ├── test_render_c2pa.py
│   │   ├── test_render_cancel.py
│   │   ├── test_render_jobs.py
│   │   ├── test_repeats.py
│   │   ├── test_request_log.py
│   │   ├── test_safe_updates.py
│   │   ├── test_sample_mode.py
│   │   ├── test_slow_steps.py
│   │   ├── test_spend_after_send.py
│   │   ├── test_spend_cap_parallel.py
│   │   ├── test_stop_button.py
│   │   ├── test_storage_pool_unit.py
│   │   ├── test_storage_unit.py
│   │   ├── test_studio_approval_guard.py
│   │   ├── test_studio_backup.py
│   │   ├── test_studio_changes.py
│   │   ├── test_studio_creative_record.py
│   │   ├── test_studio_crew.py
│   │   ├── test_studio_episode.py
│   │   ├── test_studio_export.py
│   │   ├── test_studio_feature.py
│   │   ├── test_studio_foundation.py
│   │   ├── test_studio_generation.py
│   │   ├── test_studio_health.py
│   │   ├── test_studio_intake.py
│   │   ├── test_studio_knowledge.py
│   │   ├── test_studio_maintenance.py
│   │   ├── test_studio_narration.py
│   │   ├── test_studio_personas.py
│   │   ├── test_studio_productions.py
│   │   ├── test_studio_provenance.py
│   │   ├── test_studio_qc.py
│   │   ├── test_studio_render.py
│   │   ├── test_studio_review_fixes.py
│   │   ├── test_studio_roster_live.py
│   │   ├── test_studio_routing.py
│   │   ├── test_studio_script.py
│   │   ├── test_studio_shoot.py
│   │   ├── test_studio_sound.py
│   │   ├── test_studio_storage.py
│   │   ├── test_studio_sweep_fixes.py
│   │   ├── test_studio_text_spend.py
│   │   ├── test_studio_trash.py
│   │   ├── test_studio_workload.py
│   │   ├── test_system_maintenance_unit.py
│   │   └── test_tracing_wiring_unit.py
│   ├── shared_runtime
│   │   ├── test_agent_auth.py
│   │   ├── test_agent_keys.py
│   │   ├── test_body_limit.py
│   │   ├── test_config.py
│   │   ├── test_cut_off.py
│   │   ├── test_known_secrets.py
│   │   └── test_settings_catalog.py
│   ├── test_layers.py
│   └── test_old_names.py
├── .coverage
├── .dockerignore
├── .editorconfig
├── .env.enterprise.example
├── .env.example
├── .git
├── .git-blame-ignore-revs
├── .gitattributes
├── .gitignore
├── .gitleaks.toml
├── .pre-commit-config.yaml
├── .python-version
├── .trivyignore
├── AGENTS.md
├── CHANGELOG.md
├── CLA.md
├── CODE_OF_CONDUCT.md
├── conftest.py
├── CONTRIBUTING.md
├── file-size-exceptions.toml
├── LICENSE
├── Makefile
├── MIGRATION.md
├── pyproject.toml
├── README.md
├── requirements-dev.txt
├── SECURITY.md
├── start_app.bat
└── stop_app.bat
```
