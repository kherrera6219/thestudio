# theStudio Documentation Index

Document number: TS-0.02
Document version: 2.1
Last updated: 2026-12-26
Status: Canonical
Audience: All contributors

The map of theStudio's current documentation. Documents about theFactory,
the software this repository came from, are [no longer in the tree](#documents-that-left-the-tree).
[evidence/](evidence/) holds the results that the release checks read.

## How to use this index

Every current document has a number, `TS-<section>.<nn>`, and a version, `<major>.<minor>`,
in its header. The table of contents below is generated from those headers by
`python scripts/generate_doc_index.py`, and `scripts/validate_documentation.py` fails when it
is out of date, when two documents share a number, or when a version has no entry in
[DOCUMENT_HISTORY.md](DOCUMENT_HISTORY.md). The rules are in
[DOCUMENTATION_STANDARDS.md](DOCUMENTATION_STANDARDS.md#numbering-and-version-control).

New to theStudio? Read TS-0.01 (README), TS-0.05 (product overview), TS-1.01 to TS-1.06
(setup through the first production), then TS-2.01 (architecture).

| Section | Covers |
|---|---|
| 0 | Overview, status and change records |
| 1 | Setup and use |
| 2 | Architecture |
| 3 | API and reference |
| 4 | Service internals |
| 5 | Operations and runbooks |
| 6 | Development and quality |
| 7 | Security and compliance |
| 8 | Policies and legal |

## Table of contents

<!-- BEGIN GENERATED INDEX: run `python scripts/generate_doc_index.py` -->

### 0. Overview, status and change records

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-0.01 | [theStudio](../README.md) | 4.3 | 2027-01-01 | Canonical |
| TS-0.02 | [theStudio Documentation Index](DOCUMENTATION_INDEX.md) | 2.1 | 2026-12-26 | Canonical |
| TS-0.03 | [Document History](DOCUMENT_HISTORY.md) | 2.1 | 2026-12-26 | Canonical |
| TS-0.04 | [theStudio Docs](README.md) | 2.5 | 2026-12-29 | Canonical |
| TS-0.05 | [Product Overview](00_PRODUCT_OVERVIEW.md) | 2.4 | 2026-12-29 | Canonical |
| TS-0.06 | [Current Handoff](HANDOFF_CURRENT.md) | 2.5 | 2026-12-29 | Canonical |
| TS-0.07 | [Implementation Status](IMPLEMENTATION_STATUS.md) | 2.10 | 2027-01-01 | Canonical |
| TS-0.08 | [Current TODO](CURRENT_TODO.md) | 2.11 | 2026-12-29 | Canonical |
| TS-0.09 | [theStudio Foundation](STUDIO_FOUNDATION.md) | 2.22 | 2026-12-29 | Canonical |
| TS-0.10 | [Changelog](../CHANGELOG.md) | 2.31 | 2027-01-01 | Canonical |
| TS-0.11 | [Migration Guide](../MIGRATION.md) | 2.0 | 2026-12-21 | Canonical |

### 1. Setup and use

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-1.01 | [theStudio Setup Guide](setup/README.md) | 2.3 | 2027-01-01 | Canonical |
| TS-1.02 | [Step 01 — Prerequisites and Clone](setup/01-prerequisites-and-clone.md) | 2.2 | 2027-01-01 | Canonical |
| TS-1.03 | [Step 02 — Environment and Secrets](setup/02-environment-and-secrets.md) | 2.7 | 2026-12-29 | Canonical |
| TS-1.04 | [Step 03 — TLS Certificates](setup/03-tls-certificates.md) | 2.2 | 2026-12-26 | Canonical |
| TS-1.05 | [Step 04 — Launch and Verify the Stack](setup/04-launch-and-verify-stack.md) | 2.5 | 2026-12-29 | Canonical |
| TS-1.06 | [Step 05 — First Production](setup/05-first-production.md) | 2.9 | 2026-12-29 | Canonical |
| TS-1.07 | [Step 06 — Windows Desktop App](setup/06-windows-desktop-build-and-install.md) | 2.4 | 2026-12-26 | Canonical |
| TS-1.08 | [Step 07 — Checks and Troubleshooting](setup/07-verification-gates-and-troubleshooting.md) | 2.2 | 2026-12-26 | Canonical |
| TS-1.09 | [Getting Started with the theStudio Console](user/GETTING_STARTED.md) | 2.10 | 2027-01-01 | Canonical |
| TS-1.10 | [theStudio Operator Guide](user/OPERATOR_GUIDE.md) | 2.14 | 2026-12-29 | Canonical |
| TS-1.11 | [Windows Installer and Desktop App](ELECTRON_INSTALLER.md) | 2.11 | 2026-12-26 | Canonical |
| TS-1.12 | [theStudio Console](../apps/mission-control/README.md) | 2.6 | 2026-12-28 | Canonical |
| TS-1.13 | [Console Design System](DESIGN_SYSTEM.md) | 1.3 | 2026-12-28 | Canonical |
| TS-1.14 | [Windows Release Checklist](WINDOWS_RELEASE_CHECKLIST.md) | 2.0 | 2026-12-26 | Canonical |

### 2. Architecture

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-2.01 | [Architecture — theStudio](ARCHITECTURE.md) | 2.21 | 2026-12-29 | Canonical |
| TS-2.02 | [Architecture Data Flows](ARCHITECTURE_DATA_FLOWS.md) | 2.7 | 2026-12-28 | Canonical |
| TS-2.03 | [Architecture Diagrams](ARCHITECTURE_DIAGRAMS.md) | 2.6 | 2026-12-29 | Canonical |
| TS-2.04 | [theStudio Diagrams](diagrams/README.md) | 2.0 | 2026-12-21 | Canonical |

### 3. API and reference

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-3.01 | [API Integration Guide](API_INTEGRATION_GUIDE.md) | 2.6 | 2026-12-29 | Canonical |
| TS-3.02 | [API Reference](api/README.md) | 2.3 | 2026-12-26 | Canonical |
| TS-3.03 | [API Routes Reference](ROUTES_REFERENCE.md) | 2.18 | 2026-12-29 | Canonical |
| TS-3.04 | [Settings Reference](SETTINGS_REFERENCE.md) | 3.3 | 2026-12-28 | Canonical |
| TS-3.05 | [theStudio — Error Codes](ERROR_CODES.md) | 2.5 | 2026-12-26 | Canonical |
| TS-3.06 | [Domain Models Reference](MODELS_AND_DOMAIN_SCHEMA.md) | 2.5 | 2026-12-29 | Canonical |
| TS-3.07 | [Schema Registry and Versioning](SCHEMA_REGISTRY_AND_VERSIONING.md) | 2.2 | 2026-12-26 | Canonical (Governance) |
| TS-3.08 | [Protocol Envelopes](PROTOCOL_ENVELOPES.md) | 2.2 | 2026-12-26 | Canonical |

### 4. Service internals

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-4.01 | [Orchestrator Service — `main.py` Reference](ORCHESTRATOR_MAIN.md) | 2.14 | 2026-12-28 | Canonical |
| TS-4.02 | [Storage Layer Reference](STORAGE_LAYER.md) | 2.11 | 2026-12-26 | Canonical |
| TS-4.03 | [Supporting Modules Reference](SUPPORTING_MODULES.md) | 2.16 | 2026-12-28 | Canonical |
| TS-4.04 | [LLM Delegation Layer](LLM_DELEGATION.md) | 2.5 | 2026-12-28 | Canonical |
| TS-4.05 | [LLM Safety Checks](LLM_SAFETY_AND_DOCUMENT_PARSER.md) | 2.1 | 2026-12-28 | Canonical |
| TS-4.06 | [Prompt Registry and Prompt Assets](PROMPT_REGISTRY_AND_ASSETS.md) | 2.3 | 2026-12-23 | Canonical |
| TS-4.07 | [Knowledge Lake](KNOWLEDGE_LAKE_AND_EMBEDDINGS.md) | 2.3 | 2026-12-28 | Canonical |
| TS-4.08 | [Role Heartbeats and Workload](AGENT_SCALING_AND_HEARTBEAT.md) | 2.4 | 2026-12-29 | Canonical |
| TS-4.09 | [Role Service Keys](AGENT_SERVICE_KEY_ISOLATION.md) | 2.2 | 2026-12-28 | Canonical |
| TS-4.10 | [Metrics Source Modules Reference](METRICS_SOURCE_MODULES.md) | 2.2 | 2026-12-26 | Canonical |
| TS-4.11 | [OpenTelemetry Tracing](TRACING.md) | 2.3 | 2026-12-26 | Canonical |

### 5. Operations and runbooks

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-5.01 | [Operations Runbook](OPERATIONS_RUNBOOK.md) | 2.8 | 2026-12-26 | Canonical |
| TS-5.02 | [Deployment, Backup & Disaster Recovery Playbook](DEPLOYMENT_DR_PLAYBOOK.md) | 2.6 | 2026-12-26 | Canonical |
| TS-5.03 | [Observability Stack](OBSERVABILITY_STACK.md) | 2.8 | 2027-01-01 | Canonical |
| TS-5.04 | [Compose Environment Profiles](COMPOSE_ENVIRONMENT_PROFILES.md) | 2.6 | 2026-12-27 | Canonical |
| TS-5.05 | [Object store: MinIO → SeaweedFS](OBJECT_STORE_MIGRATION.md) | 2.4 | 2027-01-01 | Implemented (compose default); local data migration is an operator step |
| TS-5.06 | [Disaster Recovery Validation Runbook](runbooks/dr_validation_runbook.md) | 2.4 | 2026-12-26 | Canonical |
| TS-5.07 | [Incident Runbook: Object Storage](runbooks/optional_data_plane_incident_runbook.md) | 2.3 | 2026-12-26 | Canonical |
| TS-5.08 | [Incident Runbook — Protocol Bus](runbooks/protocol_bus_incident_runbook.md) | 2.1 | 2026-12-26 | Canonical |
| TS-5.09 | [Qualification Matrix Runbook](runbooks/qualification_matrix_runbook.md) | 2.2 | 2026-12-26 | Canonical |
| TS-5.10 | [C2PA signer](../deploy/c2pa/README.md) | 2.2 | 2026-12-25 | Canonical |
| TS-5.11 | [Paid Smoke Runbook](runbooks/paid_smoke_runbook.md) | 2.4 | 2026-12-29 | Canonical |

### 6. Development and quality

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-6.01 | [Contributing to theStudio](../CONTRIBUTING.md) | 2.3 | 2027-01-01 | Canonical |
| TS-6.02 | [AGENTS.md — theStudio](../AGENTS.md) | 2.20 | 2027-01-01 | Canonical |
| TS-6.03 | [Developer Guide](DEVELOPER_GUIDE.md) | 2.1 | 2026-12-26 | Canonical |
| TS-6.04 | [Developer Onboarding Guide](DEVELOPER_ONBOARDING_GUIDE.md) | 2.3 | 2027-01-01 | Canonical |
| TS-6.05 | [Testing & Quality Gates](TESTING_QUALITY_GATES.md) | 2.10 | 2026-12-28 | Canonical |
| TS-6.06 | [Documentation Standards](DOCUMENTATION_STANDARDS.md) | 2.1 | 2026-12-26 | Canonical |
| TS-6.07 | [Diagram Standards](DIAGRAM_STANDARDS.md) | 2.0 | 2026-12-21 | Canonical |
| TS-6.08 | [Definition of Done — theStudio](codex/DEFINITION_OF_DONE.md) | 2.1 | 2026-12-26 | Canonical |
| TS-6.09 | [PR Review Checklist — theStudio](codex/REVIEW_CHECKLIST.md) | 2.0 | 2026-12-21 | Canonical |
| TS-6.10 | [Release Trust and Promotion Gate](RELEASE_TRUST_PROMOTION_GATE.md) | 2.4 | 2026-12-27 | Canonical |
| TS-6.11 | [Model Promotion Governance](MODEL_PROMOTION_GOVERNANCE.md) | 2.4 | 2026-12-29 | Canonical |

### 7. Security and compliance

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-7.01 | [Security Policy](../SECURITY.md) | 2.6 | 2026-12-26 | Canonical |
| TS-7.02 | [Security and Compliance Controls](SECURITY_COMPLIANCE_MODULE.md) | 2.5 | 2026-12-28 | Canonical |
| TS-7.03 | [ADR - Security Model: API Keys vs JWT/OIDC (2026-03-04)](ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md) | 2.0 | 2026-12-21 | Accepted |
| TS-7.04 | [Data Classification Policy](DATA_CLASSIFICATION_POLICY.md) | 2.2 | 2026-12-26 | Canonical |
| TS-7.05 | [Compliance Evidence Mapping](COMPLIANCE_EVIDENCE_MAPPING.md) | 2.3 | 2026-12-27 | Canonical |
| TS-7.06 | [Security alert remediation (2026-08-21)](SECURITY_ALERT_REMEDIATION.md) | 2.0 | 2026-12-21 | Historical |
| TS-7.07 | [Production Standards References](PRODUCTION_STANDARDS_REFERENCES.md) | 2.2 | 2026-12-25 | Canonical |
| TS-7.09 | [Outside Proof](OUTSIDE_PROOF.md) | 1.0 | 2026-12-27 | Canonical |

### 8. Policies and legal

| No. | Document | Version | Last updated | Status |
|---|---|---|---|---|
| TS-8.01 | [Privacy Policy — theStudio](PRIVACY_POLICY.md) | 2.10 | 2026-12-29 | Draft; legal review required |
| TS-8.02 | [Terms of Service — theStudio](TERMS_OF_SERVICE.md) | 2.1 | 2026-12-28 | Draft; legal review required |
| TS-8.03 | [Accessibility Statement — theStudio Console](ACCESSIBILITY_STATEMENT.md) | 2.3 | 2026-12-26 | Draft; accessibility review required |
| TS-8.04 | [License Strategy](LICENSE_STRATEGY.md) | 2.1 | 2026-12-25 | Canonical |
| TS-8.05 | [Contributor License Agreement (CLA)](../CLA.md) | 2.0 | 2026-12-21 | Canonical |
| TS-8.06 | [Code of Conduct](../CODE_OF_CONDUCT.md) | 2.0 | 2026-12-21 | Canonical |

### Generated (unnumbered)

- [REPOSITORY_BUILD_MAP_2026-12-29.md](REPOSITORY_BUILD_MAP_2026-12-29.md)

<!-- END GENERATED INDEX -->

Also generated, not numbered: the OpenAPI specs in [openapi/](openapi/)
(`python scripts/export_openapi.py`).

## Documents that left the tree

On 2026-12-26 `docs/archive/` (361 files) and theFactory's results in `docs/evidence/` (129
files) were removed: none describes the current app. They stay in git history. The last commit
on `main` that has them all is `c9bfe0d` (2.4.0). To read them:

```bash
git ls-tree -r --name-only c9bfe0d docs/archive docs/evidence   # what there was
git show c9bfe0d:docs/archive/factory-era/README.md             # one document
git restore --source c9bfe0d --worktree docs/archive            # all, into this folder
```
