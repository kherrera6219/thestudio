# Data Classification Policy

Document number: TS-7.04
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Operators, developers, maintainers, and security reviewers

## What the code does today

theFactory tagged each mission with a `DataClassification` (`TIER_0_PUBLIC`,
`TIER_1_INTERNAL`, `TIER_2_SENSITIVE`, `TIER_3_REGULATED`) and blocked delivery of
regulated missions on failed security checks. That enforcement lived in the software
pipeline and was removed with it. The enum and the `data_classification` fields remain on
the leftover mission models (`orchestrator/models.py`, `api_gateway/schemas.py`) but
**nothing in theStudio sets or reads them**, and productions carry no classification.
theFactory's version of this policy is in
[archive/factory-era/DATA_CLASSIFICATION_POLICY.md](archive/factory-era/DATA_CLASSIFICATION_POLICY.md).

## How to treat theStudio's data

| Class | Data | Handling |
|---|---|---|
| Secret | Provider API keys, service keys, `.env`, TLS and C2PA private keys | Vault or secret store only; never in logs, chat, commits or prompts. The PII and secret scans redact key-shaped strings before text prompts leave |
| Internal | Briefs, Producer chat, scripts, reviews and notes, spend records, unreleased media | Access through the console or API keys only; back up with the database and object store |
| Public once released | Approved masters, thumbnails, provenance manifests | Published by a person; keep the provenance data and AI labels |

Regulated personal data (health, financial, children's data) has no place in theStudio:
the content rules forbid real people, and briefs should describe fictional characters. If
an organization needs formal tiers, they must be enforced outside the code (access
control on the host, provider choice, retention) until a production-level classification
is built.

## Related

- [PRIVACY_POLICY.md](PRIVACY_POLICY.md)
- [LLM_SAFETY_AND_DOCUMENT_PARSER.md](LLM_SAFETY_AND_DOCUMENT_PARSER.md)
- [../SECURITY.md](../SECURITY.md)
