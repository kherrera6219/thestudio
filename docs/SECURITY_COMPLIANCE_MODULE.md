# Security and Compliance Controls

Document number: TS-7.02
Document version: 2.5
Last updated: 2026-12-28
Status: Canonical
Audience: Developers, security reviewers, and auditors

theFactory's `security_compliance.py` scanned generated **code** for secrets and dangerous
APIs before a mission could complete, and its sandbox ran that code in locked-down
containers. Both were removed with the software pipeline: theStudio generates media, not
code. theFactory's description is archived at
`docs/archive/factory-era/SECURITY_COMPLIANCE_MODULE.md`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).
This document lists the controls that gate a production instead.

## Content controls

| Control | Where | Behaviour |
|---|---|---|
| Brief rights review | `studio/rights.py`, `studio_intake.review_rights` | Legal and Clearances role checks the brief for real people, copyrighted characters, brands and lyrics. A blocking verdict stops the lock. The verdict is bound to a digest of the text it read |
| Script rights review | `studio_writing.py` | Same check on the script |
| Prompt rights check | `studio_generation.py` | Every shot prompt is checked before a paid call. Fails closed unless `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS` is set; dry runs are exempt. A blocked prompt returns 409 `rights_blocked` |
| Edited shots | `studio_plan.py` | New words of a shot are read by Legal before they are stored |
| Own pictures | `studio_own_pictures.py`, `studio/own_pictures.py` | The person confirms the rights; Legal's model looks for real people, known characters and brands. Fails closed: without an answer nothing is stored. Hidden data in the file, such as the place, is removed first. PNG, JPEG or WebP, 4 MB at most |
| Titles, descriptions and hashtags | `studio_publishing.py` | Legal's findings are shown and block nothing, because a person posts by hand |
| Provider refusals | `studio_generation.py` | A refused prompt is rewritten once, never resent as is; a second refusal escalates to a person (422) |
| Creative QC | `studio_qc.py`, `studio/qc.py` | Scores takes against the brief and orders repairs or new takes. A clip that was changed with **Fix something in shot…** is not reviewed again. Fails closed unless `STUDIO_ALLOW_UNREVIEWED_QC`; dry runs are exempt |
| Technical QC | `studio/platform_specs.check_master` | Resolution, frame rate, duration, loudness and captions per platform |
| Provenance | `studio/provenance.py`, render worker | Manifest, embedded `ai_generated` tag, and C2PA signing when a signer is configured (`deploy/c2pa/`) |
| Approval gate | `studio_render.record_review` | A master is delivered only after a person approves it in screening; a feature needs every act approved. The general edit route (`PATCH /internal/productions/{id}`) refuses delivery and every stored decision (`RESERVED_METADATA_KEYS`), and storage refuses `delivered` without the approving review and its log entry |

## Money controls

| Control | Where |
|---|---|
| Cost estimate at lock and shot-list re-estimate | `studio/cost.py`, `studio_writing.py` |
| Spend reservation before every paid call; production and monthly caps (`STUDIO_MONTHLY_CAP_USD`) | `storage_spend.py` |
| Release on failure unless the provider charged (`ProviderCharged`) | `studio_takes.py`, `studio_references.py`, `studio/media_providers.py` |

## Platform controls

| Control | Where |
|---|---|
| API key roles (`read`, `mutate`, `admin`, `internal`) and OIDC | `api_gateway/auth.py`, `orchestrator/auth.py`, [ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md](ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md) |
| Encrypted vault for provider keys | `apps/mission-control/app/lib/server/vault.ts`, `vault/` |
| PII redaction, secret scan and prompt-injection screen on text calls | [LLM_SAFETY_AND_DOCUMENT_PARSER.md](LLM_SAFETY_AND_DOCUMENT_PARSER.md) |
| Render worker on an internal-only network with its own key and input size limit | `deploy/docker-compose.yaml` (`render-net`), `services/render-worker/` |
| Non-root containers, `cap_drop: [ALL]`, `no-new-privileges` | [COMPOSE_ENVIRONMENT_PROFILES.md](COMPOSE_ENVIRONMENT_PROFILES.md) |
| Activity log: one entry per decision, saved with it; hash chain, sealed end, signed export. Proves the key, not the person | `storage_audit.py`, [STORAGE_LAYER.md](STORAGE_LAYER.md#storage_auditpy) |
| A log line for every request, also refused ones: route, status, key fingerprint, keyed hash of the address; no body, key or query value | `api_gateway/http_middleware.py`, [OBSERVABILITY_STACK.md](OBSERVABILITY_STACK.md#logs) |
| Append-only audit tables with retention | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md#audit-tables-and-retention) |

## Known gaps

- The activity log names keys. On one PC the console has one key, so it cannot tell two people
  apart. Someone with both the database owner's password and `APPROVAL_HMAC_SECRET` can rewrite
  the log; only the container logs or an export kept elsewhere show that.
- The production audit's security checks (`make audit`) cover configuration and CI, not
  the content controls above; those rely on unit tests and their coverage floors.
- The local C2PA certificate is valid but not trusted by viewers; published masters need a
  certificate from a trusted issuer.
