# theStudio Documentation Index

Document version: 2026.12.21
Last updated: 2026-12-21
Status: Canonical
Audience: All contributors

The map of theStudio's current documentation. theFactory-era documents are kept under
[archive/factory-era/](archive/factory-era/README.md) and older archives under
[archive/](archive/); run evidence lives in [evidence/](evidence/). None of those describe
the current app.

## Start here

| Document | What it is |
|---|---|
| [../README.md](../README.md) | What theStudio is, quick start |
| [00_PRODUCT_OVERVIEW.md](00_PRODUCT_OVERVIEW.md) | The product: brief to delivered video, roles, content rules |
| [HANDOFF_CURRENT.md](HANDOFF_CURRENT.md) | Where things stand and where to look first |
| [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) | What works, known gaps |
| [CURRENT_TODO.md](CURRENT_TODO.md) | Open work |
| [STUDIO_FOUNDATION.md](STUDIO_FOUNDATION.md) | How the studio was carved out of theFactory |
| [../AGENTS.md](../AGENTS.md) | Rules for AI coding agents working in this repo |

## Setup and use

| Document | What it is |
|---|---|
| [setup/README.md](setup/README.md) | Setup guide overview |
| [setup/01-prerequisites-and-clone.md](setup/01-prerequisites-and-clone.md) | Tools and clone |
| [setup/02-environment-and-secrets.md](setup/02-environment-and-secrets.md) | `.env`, secrets, provider keys |
| [setup/03-tls-certificates.md](setup/03-tls-certificates.md) | Local TLS for Redis, Postgres, object store |
| [setup/04-launch-and-verify-stack.md](setup/04-launch-and-verify-stack.md) | Start and check the stack |
| [setup/05-first-production.md](setup/05-first-production.md) | First dry run, then first paid production |
| [setup/06-windows-desktop-build-and-install.md](setup/06-windows-desktop-build-and-install.md) | Build and install the desktop app |
| [setup/07-verification-gates-and-troubleshooting.md](setup/07-verification-gates-and-troubleshooting.md) | Checks and fixes |
| [user/GETTING_STARTED.md](user/GETTING_STARTED.md) | First steps in the console |
| [user/OPERATOR_GUIDE.md](user/OPERATOR_GUIDE.md) | Productions, money and holds, screening, episodes, features |
| [ELECTRON_INSTALLER.md](ELECTRON_INSTALLER.md) | How the Windows app and installer work |

## Architecture and reference

| Document | What it is |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Services, domain layer, production end to end |
| [ARCHITECTURE_DATA_FLOWS.md](ARCHITECTURE_DATA_FLOWS.md) | Brief, run, spend, render, keys, identity, observability flows |
| [ARCHITECTURE_DIAGRAMS.md](ARCHITECTURE_DIAGRAMS.md) | All diagrams, generated from [diagrams/](diagrams/README.md) |
| [API_INTEGRATION_GUIDE.md](API_INTEGRATION_GUIDE.md) | Using the gateway API |
| [api/README.md](api/README.md) | OpenAPI contracts |
| [ROUTES_REFERENCE.md](ROUTES_REFERENCE.md) | Every gateway and orchestrator route |
| [SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md) | Environment variables |
| [ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md) | Orchestrator startup, background tasks, middleware |
| [STORAGE_LAYER.md](STORAGE_LAYER.md) | Database, migrations, storage modules |
| [MODELS_AND_DOMAIN_SCHEMA.md](MODELS_AND_DOMAIN_SCHEMA.md) | Brief, statuses, roster, request bodies |
| [SUPPORTING_MODULES.md](SUPPORTING_MODULES.md) | Orchestrator modules outside the studio layer |
| [LLM_DELEGATION.md](LLM_DELEGATION.md) | Text model calls |
| [LLM_SAFETY_AND_DOCUMENT_PARSER.md](LLM_SAFETY_AND_DOCUMENT_PARSER.md) | Outbound safety checks |
| [PROMPT_REGISTRY_AND_ASSETS.md](PROMPT_REGISTRY_AND_ASSETS.md) | Versioned prompts |
| [PROTOCOL_ENVELOPES.md](PROTOCOL_ENVELOPES.md) | Protocol bus messages |
| [SCHEMA_REGISTRY_AND_VERSIONING.md](SCHEMA_REGISTRY_AND_VERSIONING.md) | JSON schemas and versioning |
| [KNOWLEDGE_LAKE_AND_EMBEDDINGS.md](KNOWLEDGE_LAKE_AND_EMBEDDINGS.md) | Qdrant, Neo4j and embeddings (not used by studio code yet) |
| [OBJECT_STORE_MIGRATION.md](OBJECT_STORE_MIGRATION.md) | Object store and the MinIO to SeaweedFS move |
| [AGENT_SCALING_AND_HEARTBEAT.md](AGENT_SCALING_AND_HEARTBEAT.md) | Role heartbeats and workload |
| [AGENT_SERVICE_KEY_ISOLATION.md](AGENT_SERVICE_KEY_ISOLATION.md) | Per-role service keys |
| [ERROR_CODES.md](ERROR_CODES.md) | Error codes and HTTP mapping |
| [METRICS_SOURCE_MODULES.md](METRICS_SOURCE_MODULES.md) | Every metric and where it is defined |
| [TRACING.md](TRACING.md) | OpenTelemetry and Jaeger |

## Operations

| Document | What it is |
|---|---|
| [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) | Daily checks, stuck productions, recovery |
| [DEPLOYMENT_DR_PLAYBOOK.md](DEPLOYMENT_DR_PLAYBOOK.md) | Deploy, roll back, back up, restore |
| [OBSERVABILITY_STACK.md](OBSERVABILITY_STACK.md) | Metrics, alerts, traces, logs |
| [COMPOSE_ENVIRONMENT_PROFILES.md](COMPOSE_ENVIRONMENT_PROFILES.md) | Compose files, networks, dev/staging/prod |
| [runbooks/dr_validation_runbook.md](runbooks/dr_validation_runbook.md) | DR drill |
| [runbooks/optional_data_plane_incident_runbook.md](runbooks/optional_data_plane_incident_runbook.md) | Neo4j and object store alerts |
| [runbooks/protocol_bus_incident_runbook.md](runbooks/protocol_bus_incident_runbook.md) | Protocol bus incidents |
| [runbooks/qualification_matrix_runbook.md](runbooks/qualification_matrix_runbook.md) | Weekly qualification |

## Development and quality

| Document | What it is |
|---|---|
| [DEVELOPER_ONBOARDING_GUIDE.md](DEVELOPER_ONBOARDING_GUIDE.md) | First day as a contributor |
| [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) | Day-to-day development |
| [TESTING_QUALITY_GATES.md](TESTING_QUALITY_GATES.md) | Tests, coverage, CI |
| [codex/DEFINITION_OF_DONE.md](codex/DEFINITION_OF_DONE.md) | When a change is done |
| [codex/REVIEW_CHECKLIST.md](codex/REVIEW_CHECKLIST.md) | Review checklist |
| [DOCUMENTATION_STANDARDS.md](DOCUMENTATION_STANDARDS.md) | How docs are written and checked |
| [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md) | How diagrams are written and checked |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | Contribution rules |
| [../MIGRATION.md](../MIGRATION.md) | Breaking changes and how to migrate |
| [../CHANGELOG.md](../CHANGELOG.md) | Release history |

## Security, release and policy

| Document | What it is |
|---|---|
| [../SECURITY.md](../SECURITY.md) | Reporting vulnerabilities, security model |
| [ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md](ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md) | Why API keys plus OIDC |
| [SECURITY_COMPLIANCE_MODULE.md](SECURITY_COMPLIANCE_MODULE.md) | Security controls |
| [SECURITY_ALERT_REMEDIATION.md](SECURITY_ALERT_REMEDIATION.md) | Handling scanner alerts |
| [COMPLIANCE_EVIDENCE_MAPPING.md](COMPLIANCE_EVIDENCE_MAPPING.md) | Controls mapped to evidence |
| [DATA_CLASSIFICATION_POLICY.md](DATA_CLASSIFICATION_POLICY.md) | Data classes and handling |
| [RELEASE_TRUST_PROMOTION_GATE.md](RELEASE_TRUST_PROMOTION_GATE.md) | Release gate |
| [MODEL_PROMOTION_GOVERNANCE.md](MODEL_PROMOTION_GOVERNANCE.md) | Changing default models |
| [PRODUCTION_STANDARDS_REFERENCES.md](PRODUCTION_STANDARDS_REFERENCES.md) | External standards referenced |
| [PRIVACY_POLICY.md](PRIVACY_POLICY.md), [TERMS_OF_SERVICE.md](TERMS_OF_SERVICE.md), [ACCESSIBILITY_STATEMENT.md](ACCESSIBILITY_STATEMENT.md), [LICENSE_STRATEGY.md](LICENSE_STRATEGY.md) | Policies |

## Generated

| Document | What it is |
|---|---|
| `REPOSITORY_BUILD_MAP_<date>.md` | File-by-file map, generated by `python scripts/generate_build_map.py` |
| [openapi/](openapi/) | Exported OpenAPI specs (`python scripts/export_openapi.py`) |
