# Repository Build Map

Document version: 2026.12.29
Generated at: 2026-12-29T04:38:22+00:00
Repository root: `thestudio`

This map is generated from the current filesystem so it can be reproduced and reviewed as code.

## Inclusion Rules

- Includes all files and folders under the repository root except cache/vendor directories that are not part of the maintained application source tree.
- Excludes `.claude`, `.git`, `.pytest_cache`, `.pytest-tmp`, `.ruff_cache`, `.next`, `.venv`, `node_modules`, `playwright-report`, `test-results`, `__pycache__`, `dist`, `out`, and `output_extracted` directories.
- Paths are shown exactly as present at generation time.

## Summary

- Directories included: `111`
- Files included: `1264`

## Tree

```text
thestudio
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
│   │   ├── speed.yml
│   │   └── windows-installer.yml
│   ├── zap
│   │   └── api-scan.yaml
│   ├── CODEOWNERS
│   ├── dependabot.yml
│   └── PULL_REQUEST_TEMPLATE.md
├── apps
│   └── mission-control
│       ├── app
│       │   ├── (shell)
│       │   │   ├── agents
│       │   │   │   ├── crew-log.ts
│       │   │   │   ├── crew-table.tsx
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   ├── persona.tsx
│       │   │   │   ├── role-details.tsx
│       │   │   │   ├── services-panel.tsx
│       │   │   │   └── use-crew.ts
│       │   │   ├── alerts
│       │   │   │   ├── page.test.tsx
│       │   │   │   └── page.tsx
│       │   │   ├── audit
│       │   │   │   ├── entries.ts
│       │   │   │   ├── entry-list.tsx
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   └── use-activity.ts
│       │   │   ├── dashboard
│       │   │   │   └── page.tsx
│       │   │   ├── databases
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   ├── schema-panel.tsx
│       │   │   │   ├── stores-panel.tsx
│       │   │   │   └── stores.ts
│       │   │   ├── health
│       │   │   │   ├── page.test.tsx
│       │   │   │   └── page.tsx
│       │   │   ├── productions
│       │   │   │   ├── detail
│       │   │   │   │   ├── asset-library.tsx
│       │   │   │   │   ├── brief-panel.tsx
│       │   │   │   │   ├── camera-picker.tsx
│       │   │   │   │   ├── clip-choice.tsx
│       │   │   │   │   ├── comic.tsx
│       │   │   │   │   ├── creative-plan.tsx
│       │   │   │   │   ├── cuts.test.tsx
│       │   │   │   │   ├── cuts.tsx
│       │   │   │   │   ├── draft-film.tsx
│       │   │   │   │   ├── fix-plan.tsx
│       │   │   │   │   ├── fixing.test.tsx
│       │   │   │   │   ├── job-progress.tsx
│       │   │   │   │   ├── look-and-cast.test.tsx
│       │   │   │   │   ├── look-and-cast.tsx
│       │   │   │   │   ├── next-step.tsx
│       │   │   │   │   ├── own-picture-form.tsx
│       │   │   │   │   ├── page.test.tsx
│       │   │   │   │   ├── page.tsx
│       │   │   │   │   ├── producer-chat.tsx
│       │   │   │   │   ├── producer-update.tsx
│       │   │   │   │   ├── producing.test.tsx
│       │   │   │   │   ├── rejected-references.tsx
│       │   │   │   │   ├── retake-reason.tsx
│       │   │   │   │   ├── script-step.tsx
│       │   │   │   │   ├── shot-board.tsx
│       │   │   │   │   ├── shot-form.tsx
│       │   │   │   │   ├── shot-player.tsx
│       │   │   │   │   ├── side-panels.tsx
│       │   │   │   │   ├── situation.ts
│       │   │   │   │   ├── stage-bar.tsx
│       │   │   │   │   ├── storyboard.test.tsx
│       │   │   │   │   ├── storyboard.tsx
│       │   │   │   │   └── use-production.ts
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   └── trash-list.tsx
│       │   │   ├── protocol-bus
│       │   │   │   ├── bus-records.ts
│       │   │   │   ├── event-details.tsx
│       │   │   │   ├── event-table.tsx
│       │   │   │   ├── lane-activity.tsx
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   └── sparkline.tsx
│       │   │   ├── screening
│       │   │   │   ├── change-plan.tsx
│       │   │   │   ├── cut-player.tsx
│       │   │   │   ├── other-languages.test.tsx
│       │   │   │   ├── other-languages.tsx
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   ├── publishing.test.tsx
│       │   │   │   ├── publishing.tsx
│       │   │   │   ├── repair-form.tsx
│       │   │   │   ├── review-lists.tsx
│       │   │   │   ├── screening-production.tsx
│       │   │   │   ├── studio-notes.tsx
│       │   │   │   ├── timeline-editor.test.tsx
│       │   │   │   ├── timeline-editor.tsx
│       │   │   │   ├── timeline-preview.tsx
│       │   │   │   └── use-screening.ts
│       │   │   ├── settings
│       │   │   │   ├── appearance-panel.tsx
│       │   │   │   ├── backup-facts.tsx
│       │   │   │   ├── backup-panel.tsx
│       │   │   │   ├── data-care-panel.tsx
│       │   │   │   ├── key-form.tsx
│       │   │   │   ├── key-rows.ts
│       │   │   │   ├── keys-panel.tsx
│       │   │   │   ├── keys.test.tsx
│       │   │   │   ├── main-model-panel.tsx
│       │   │   │   ├── media-cleanup-panel.tsx
│       │   │   │   ├── notifications-panel.tsx
│       │   │   │   ├── page.test.tsx
│       │   │   │   ├── page.tsx
│       │   │   │   ├── second-copy.tsx
│       │   │   │   ├── settings-check-panel.tsx
│       │   │   │   ├── studio-providers-panel.tsx
│       │   │   │   ├── support-panel.tsx
│       │   │   │   ├── updates-panel.tsx
│       │   │   │   └── use-keys.ts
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
│       │   │   ├── export-for-editors.tsx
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
│       │   │   ├── shell-brand.tsx
│       │   │   ├── shell-footer.tsx
│       │   │   ├── shell-nav.tsx
│       │   │   ├── status.tsx
│       │   │   ├── step-problem.tsx
│       │   │   ├── stop-run.tsx
│       │   │   ├── technical-name.tsx
│       │   │   ├── video-actions.test.tsx
│       │   │   └── video-actions.tsx
│       │   ├── lib
│       │   │   ├── api
│       │   │   │   ├── casting.ts
│       │   │   │   ├── editing.ts
│       │   │   │   ├── maintenance.ts
│       │   │   │   ├── operations.ts
│       │   │   │   ├── productions.ts
│       │   │   │   └── request.ts
│       │   │   ├── server
│       │   │   │   ├── fixtures
│       │   │   │   │   └── vault-files.json
│       │   │   │   ├── vault
│       │   │   │   │   ├── hashicorp.ts
│       │   │   │   │   ├── key-checks.ts
│       │   │   │   │   ├── local-file.ts
│       │   │   │   │   ├── memory.ts
│       │   │   │   │   ├── models.ts
│       │   │   │   │   └── slots.ts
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
│       │   │   │   ├── vault.older-files.test.ts
│       │   │   │   ├── vault.preflight.test.ts
│       │   │   │   ├── vault.test.ts
│       │   │   │   └── vault.ts
│       │   │   ├── test
│       │   │   │   ├── event-source.ts
│       │   │   │   ├── fixtures.ts
│       │   │   │   ├── gateway.ts
│       │   │   │   ├── navigation.ts
│       │   │   │   ├── production-page.tsx
│       │   │   │   ├── server-only.ts
│       │   │   │   ├── settings-page.tsx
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
│       │   │   ├── languages.ts
│       │   │   ├── model-options.ts
│       │   │   ├── names.test.ts
│       │   │   ├── names.ts
│       │   │   ├── navigation.test.ts
│       │   │   ├── navigation.ts
│       │   │   ├── operator-auth-error.test.ts
│       │   │   ├── operator-auth-error.ts
│       │   │   ├── picture-file.ts
│       │   │   ├── producer.test.ts
│       │   │   ├── producer.ts
│       │   │   ├── reference.test.ts
│       │   │   ├── reference.ts
│       │   │   ├── security.ts
│       │   │   ├── service-names.ts
│       │   │   ├── settings-catalog.json
│       │   │   ├── settings-check.test.ts
│       │   │   ├── settings-check.ts
│       │   │   ├── studio.test.ts
│       │   │   ├── studio.ts
│       │   │   ├── theme.test.ts
│       │   │   ├── theme.ts
│       │   │   ├── timeline.ts
│       │   │   ├── types.ts
│       │   │   ├── use-dialog-focus.ts
│       │   │   ├── use-is-electron.ts
│       │   │   ├── use-last-refreshed.test.tsx
│       │   │   ├── use-last-refreshed.ts
│       │   │   ├── use-live-stream.ts
│       │   │   ├── use-load-data.ts
│       │   │   ├── use-productions.ts
│       │   │   ├── use-watch.ts
│       │   │   ├── video-files.test.ts
│       │   │   ├── video-files.ts
│       │   │   └── visible-rows.ts
│       │   ├── styles
│       │   │   ├── film-editing.css
│       │   │   ├── lists-and-tables.css
│       │   │   ├── notices-and-log.css
│       │   │   ├── overlays.css
│       │   │   ├── page-details.css
│       │   │   ├── panels-and-forms.css
│       │   │   ├── productions.css
│       │   │   ├── progress.css
│       │   │   ├── retakes.css
│       │   │   ├── shell.css
│       │   │   └── status.css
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
│       │   ├── accessibility.spec.ts
│       │   ├── electron.spec.ts
│       │   ├── film-studio.ts
│       │   ├── health.spec.ts
│       │   ├── keyboard-film.spec.ts
│       │   ├── live-film.spec.ts
│       │   ├── mission-control-extended.spec.ts
│       │   ├── mission-control.spec.ts
│       │   ├── screening-changes.spec.ts
│       │   ├── stub-gateway.mjs
│       │   ├── studio-mocks.ts
│       │   ├── studio-productions.spec.ts
│       │   └── test-helpers.ts
│       ├── electron
│       │   ├── test
│       │   │   ├── open-app.ts
│       │   │   ├── shell.ts
│       │   │   └── unzip.ts
│       │   ├── app-log.test.ts
│       │   ├── app-log.ts
│       │   ├── app-updates.ts
│       │   ├── autostart.ts
│       │   ├── backend-settings.ts
│       │   ├── backup-mirror.test.ts
│       │   ├── backup-mirror.ts
│       │   ├── c2pa-certs.test.ts
│       │   ├── c2pa-certs.ts
│       │   ├── desktop-state.ts
│       │   ├── diagnostics.test.ts
│       │   ├── diagnostics.ts
│       │   ├── docker.ts
│       │   ├── embedded-server.ts
│       │   ├── env-generator.test.ts
│       │   ├── env-generator.ts
│       │   ├── factory-stack.test.ts
│       │   ├── factory-stack.ts
│       │   ├── gateway.ts
│       │   ├── health-source.ts
│       │   ├── identity.ts
│       │   ├── image-manifest.test.ts
│       │   ├── image-manifest.ts
│       │   ├── images.ts
│       │   ├── installation.ts
│       │   ├── links.test.ts
│       │   ├── links.ts
│       │   ├── logs.ts
│       │   ├── main-start.test.ts
│       │   ├── main-window.ts
│       │   ├── main.test.ts
│       │   ├── main.ts
│       │   ├── maintenance.ts
│       │   ├── notices.ts
│       │   ├── notifier.test.ts
│       │   ├── notifier.ts
│       │   ├── page-requests.ts
│       │   ├── preload.test.ts
│       │   ├── preload.ts
│       │   ├── redact.test.ts
│       │   ├── redact.ts
│       │   ├── run-command.test.ts
│       │   ├── run-command.ts
│       │   ├── second-copy.ts
│       │   ├── secrets.test.ts
│       │   ├── secrets.ts
│       │   ├── service-health.test.ts
│       │   ├── service-health.ts
│       │   ├── service-passwords.test.ts
│       │   ├── service-passwords.ts
│       │   ├── services.ts
│       │   ├── settings-upgrade.test.ts
│       │   ├── settings-upgrade.ts
│       │   ├── setup-preload.ts
│       │   ├── setup-wizard.html
│       │   ├── stack-version.test.ts
│       │   ├── stack-version.ts
│       │   ├── starting-preload.ts
│       │   ├── starting.html
│       │   ├── status-window.ts
│       │   ├── support-file.test.ts
│       │   ├── support-file.ts
│       │   ├── support-log.ts
│       │   ├── support.ts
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
│       │   ├── upgrade-database.ts
│       │   ├── upgrade-files.ts
│       │   ├── upgrade-steps.ts
│       │   ├── upgrade-words.ts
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
│       ├── AGENTS.md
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
│   ├── promotion-policy.json
│   └── speed-baseline.json
├── docs
│   ├── api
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
│   │   ├── operator_route_oidc_matrix_history.jsonl
│   │   └── operator_route_oidc_matrix_latest.json
│   ├── images
│   │   ├── cast.png
│   │   ├── changes.png
│   │   ├── draft.png
│   │   ├── producer.png
│   │   ├── publishing.png
│   │   ├── shoot.png
│   │   └── storyboard.png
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
│   ├── OUTSIDE_PROOF.md
│   ├── PRIVACY_POLICY.md
│   ├── PRODUCTION_STANDARDS_REFERENCES.md
│   ├── PROMPT_REGISTRY_AND_ASSETS.md
│   ├── PROTOCOL_ENVELOPES.md
│   ├── README.md
│   ├── RELEASE_TRUST_PROMOTION_GATE.md
│   ├── REPOSITORY_BUILD_MAP_2026-12-29.md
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
│   ├── release_evidence.py
│   ├── release_plan.py
│   ├── reliability_qualification.ps1
│   ├── reliability_qualification.py
│   ├── restore_postgres.ps1
│   ├── rotate_secrets.sh
│   ├── run_automated_dr_drill.py
│   ├── show_zap_findings.py
│   ├── speed_stack.py
│   ├── speed_test.py
│   ├── statement_counter.py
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
│   │   │   │   ├── casting.py
│   │   │   │   ├── dailies.py
│   │   │   │   ├── editing.py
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
│   │   │   │   ├── V029_job_reference.sql
│   │   │   │   └── V030_large_library_indexes.sql
│   │   │   ├── routes
│   │   │   │   ├── productions
│   │   │   │   │   ├── __init__.py
│   │   │   │   │   ├── _jobs.py
│   │   │   │   │   ├── _shared.py
│   │   │   │   │   ├── boards.py
│   │   │   │   │   ├── briefing.py
│   │   │   │   │   ├── casting.py
│   │   │   │   │   ├── cutting.py
│   │   │   │   │   ├── dailies.py
│   │   │   │   │   ├── filming.py
│   │   │   │   │   ├── generation.py
│   │   │   │   │   ├── languages.py
│   │   │   │   │   ├── library.py
│   │   │   │   │   ├── publishing.py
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
│   │   │   │   │   ├── gemini_files.py
│   │   │   │   │   ├── ordering.py
│   │   │   │   │   ├── polling.py
│   │   │   │   │   ├── seedance.py
│   │   │   │   │   └── xai.py
│   │   │   │   ├── __init__.py
│   │   │   │   ├── activity.py
│   │   │   │   ├── art.py
│   │   │   │   ├── benchmark.py
│   │   │   │   ├── bible.py
│   │   │   │   ├── board.py
│   │   │   │   ├── brief.py
│   │   │   │   ├── changes.py
│   │   │   │   ├── comic.py
│   │   │   │   ├── cost.py
│   │   │   │   ├── creative_record.py
│   │   │   │   ├── dailies.py
│   │   │   │   ├── direction.py
│   │   │   │   ├── edit.py
│   │   │   │   ├── editor_xml.py
│   │   │   │   ├── episode.py
│   │   │   │   ├── feature.py
│   │   │   │   ├── final_review.py
│   │   │   │   ├── flow.py
│   │   │   │   ├── looks.py
│   │   │   │   ├── media_providers.py
│   │   │   │   ├── narration.py
│   │   │   │   ├── own_pictures.py
│   │   │   │   ├── personas.py
│   │   │   │   ├── platform_specs.py
│   │   │   │   ├── playbooks.py
│   │   │   │   ├── producer.py
│   │   │   │   ├── production_records.py
│   │   │   │   ├── production_tiers.py
│   │   │   │   ├── progress.py
│   │   │   │   ├── project_guidance.py
│   │   │   │   ├── provenance.py
│   │   │   │   ├── publishing.py
│   │   │   │   ├── qc.py
│   │   │   │   ├── retakes.py
│   │   │   │   ├── rights.py
│   │   │   │   ├── rights_memory.py
│   │   │   │   ├── roster.py
│   │   │   │   ├── routing.py
│   │   │   │   ├── sample_media.py
│   │   │   │   ├── sample_script.py
│   │   │   │   ├── script.py
│   │   │   │   ├── shoot.py
│   │   │   │   ├── shots.py
│   │   │   │   ├── sound.py
│   │   │   │   ├── spotting.py
│   │   │   │   ├── status_sheet.py
│   │   │   │   ├── storage_policy.py
│   │   │   │   ├── story_length.py
│   │   │   │   ├── timeline.py
│   │   │   │   ├── translate.py
│   │   │   │   ├── watching.py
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
│   │   │   ├── storage_backlog.py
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
│   │   │   ├── studio_clip_choice.py
│   │   │   ├── studio_comic.py
│   │   │   ├── studio_context.py
│   │   │   ├── studio_dailies.py
│   │   │   ├── studio_deletion.py
│   │   │   ├── studio_direction.py
│   │   │   ├── studio_editor_export.py
│   │   │   ├── studio_export.py
│   │   │   ├── studio_files.py
│   │   │   ├── studio_final.py
│   │   │   ├── studio_fix_plan.py
│   │   │   ├── studio_flow.py
│   │   │   ├── studio_frames.py
│   │   │   ├── studio_generation.py
│   │   │   ├── studio_health.py
│   │   │   ├── studio_intake.py
│   │   │   ├── studio_jobs.py
│   │   │   ├── studio_maintenance.py
│   │   │   ├── studio_media.py
│   │   │   ├── studio_narration.py
│   │   │   ├── studio_own_pictures.py
│   │   │   ├── studio_package.py
│   │   │   ├── studio_plan.py
│   │   │   ├── studio_publishing.py
│   │   │   ├── studio_qc.py
│   │   │   ├── studio_references.py
│   │   │   ├── studio_render.py
│   │   │   ├── studio_repair.py
│   │   │   ├── studio_restore_test.py
│   │   │   ├── studio_screening.py
│   │   │   ├── studio_shoot.py
│   │   │   ├── studio_shot_review.py
│   │   │   ├── studio_sound.py
│   │   │   ├── studio_storage.py
│   │   │   ├── studio_takes.py
│   │   │   ├── studio_text_spend.py
│   │   │   ├── studio_timeline.py
│   │   │   ├── studio_translate.py
│   │   │   ├── studio_viewing.py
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
│       │   ├── clip_sound.py
│       │   ├── color.py
│       │   ├── main.py
│       │   ├── measure.py
│       │   ├── sample_clip.py
│       │   ├── sidecars.py
│       │   ├── timeline.py
│       │   ├── tools.py
│       │   └── work.py
│       ├── Dockerfile
│       └── requirements.txt
├── shared_runtime
│   ├── api_models
│   │   ├── __init__.py
│   │   ├── casting.py
│   │   ├── common.py
│   │   ├── editing.py
│   │   ├── files.py
│   │   ├── operations.py
│   │   ├── productions.py
│   │   ├── reports.py
│   │   ├── sound.py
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
│   ├── http_pool.py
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
│   ├── trace_export.py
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
│   │   ├── get_v1_productions_production_id_export_editors.json
│   │   ├── get_v1_productions_production_id_masters.json
│   │   ├── get_v1_productions_production_id_masters_asset_id_provenance.json
│   │   ├── get_v1_productions_production_id_produce.json
│   │   ├── get_v1_productions_production_id_status_sheet.json
│   │   ├── get_v1_productions_production_id_timeline.json
│   │   ├── get_v1_stream_state.json
│   │   ├── get_v1_studio_benchmark.json
│   │   ├── get_v1_studio_looks.json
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
│   │   ├── post_v1_productions_production_id_cast.json
│   │   ├── post_v1_productions_production_id_changes.json
│   │   ├── post_v1_productions_production_id_cleanup.json
│   │   ├── post_v1_productions_production_id_delete_for_good.json
│   │   ├── post_v1_productions_production_id_draft.json
│   │   ├── post_v1_productions_production_id_edit_shot.json
│   │   ├── post_v1_productions_production_id_film_note.json
│   │   ├── post_v1_productions_production_id_fix_plan.json
│   │   ├── post_v1_productions_production_id_language.json
│   │   ├── post_v1_productions_production_id_lock_brief.json
│   │   ├── post_v1_productions_production_id_look.json
│   │   ├── post_v1_productions_production_id_own_picture.json
│   │   ├── post_v1_productions_production_id_produce.json
│   │   ├── post_v1_productions_production_id_producer.json
│   │   ├── post_v1_productions_production_id_publishing.json
│   │   ├── post_v1_productions_production_id_repair_shot.json
│   │   ├── post_v1_productions_production_id_restore.json
│   │   ├── post_v1_productions_production_id_review.json
│   │   ├── post_v1_productions_production_id_rights_review.json
│   │   ├── post_v1_productions_production_id_script.json
│   │   ├── post_v1_productions_production_id_series.json
│   │   ├── post_v1_productions_production_id_shots_shot_id_choice.json
│   │   ├── post_v1_productions_production_id_stop.json
│   │   ├── post_v1_productions_production_id_storyboard_generate.json
│   │   ├── post_v1_productions_production_id_timeline.json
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
│   │   ├── test_release_evidence.py
│   │   ├── test_release_workflow.py
│   │   ├── test_reliability_qualification.py
│   │   ├── test_speed_test.py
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
│   │   ├── conftest.py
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
│   │   ├── test_casting.py
│   │   ├── test_ci_skip_gate.py
│   │   ├── test_comic.py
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
│   │   ├── test_editing.py
│   │   ├── test_envelope_schema_contract.py
│   │   ├── test_error_answers.py
│   │   ├── test_errors_unit.py
│   │   ├── test_factory_error_handler_unit.py
│   │   ├── test_flow.py
│   │   ├── test_gateway_productions.py
│   │   ├── test_hardened_api_keys.py
│   │   ├── test_health.py
│   │   ├── test_idea_to_master.py
│   │   ├── test_idle_database_work.py
│   │   ├── test_installer_overlay.py
│   │   ├── test_languages.py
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
│   │   ├── test_publishing.py
│   │   ├── test_qc_bug_fixes_unit.py
│   │   ├── test_reference_number.py
│   │   ├── test_regression_contracts.py
│   │   ├── test_render_c2pa.py
│   │   ├── test_render_cancel.py
│   │   ├── test_render_jobs.py
│   │   ├── test_render_transitions.py
│   │   ├── test_repair.py
│   │   ├── test_repeats.py
│   │   ├── test_request_log.py
│   │   ├── test_retakes.py
│   │   ├── test_rights_memory.py
│   │   ├── test_safe_updates.py
│   │   ├── test_sample_mode.py
│   │   ├── test_seedance.py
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
│   │   ├── test_studio_dailies.py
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
│   │   ├── test_studio_progress.py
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
│   │   ├── test_timeline.py
│   │   ├── test_tracing_wiring_unit.py
│   │   └── test_watching.py
│   ├── shared_runtime
│   │   ├── test_agent_auth.py
│   │   ├── test_agent_keys.py
│   │   ├── test_body_limit.py
│   │   ├── test_config.py
│   │   ├── test_cut_off.py
│   │   ├── test_http_pool.py
│   │   ├── test_known_secrets.py
│   │   ├── test_settings_catalog.py
│   │   └── test_trace_export.py
│   ├── test_layers.py
│   └── test_old_names.py
├── .dockerignore
├── .editorconfig
├── .env.enterprise.example
├── .env.example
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
