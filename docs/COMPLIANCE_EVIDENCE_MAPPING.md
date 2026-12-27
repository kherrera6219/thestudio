# Compliance Evidence Mapping

Document number: TS-7.05  
Document version: 2.3  
Last updated: 2026-12-27  
Status: Canonical  
Audience: Maintainers, auditors, and compliance reviewers

This mapping links theStudio's controls to machine-checkable and document evidence for SOC 2 and CMMC-aligned audits.

| Control Domain | Framework | Control Intent | Evidence Artifact(s) |
| --- | --- | --- | --- |
| Access Control | SOC2 CC6 / CMMC AC | Enforce authenticated service mutation access | `services/orchestrator/orchestrator/auth.py`, `services/api-gateway/api_gateway/auth.py`, `docs/ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md` |
| Change Management | SOC2 CC8 / CMMC CM | Require validated release promotion gates | `.github/workflows/ci.yml`, `scripts/promotion_gate.py`, `deploy/promotion-policy.json`, `docs/RELEASE_TRUST_PROMOTION_GATE.md` |
| Vulnerability Mgmt | SOC2 CC7 / CMMC RA | Run automated dependency, SAST, image, secret scans | `.github/workflows/security.yml`, `reports/`, `docs/TESTING_QUALITY_GATES.md`, `docs/RELEASE_TRUST_PROMOTION_GATE.md` |
| Monitoring & Logging | SOC2 CC7 / CMMC AU | Preserve operational observability and alerting | `deploy/monitoring/**`, `docs/OBSERVABILITY_STACK.md`, `docs/OPERATIONS_RUNBOOK.md` |
| Data Integrity | SOC2 CC3 / CMMC SI | Deliver a master only after rights review, QC, provenance and human approval | `services/orchestrator/orchestrator/studio/rights.py`, `studio_qc.py`, `studio/provenance.py`, `studio_screening.py` (`record_review`), `docs/SECURITY_COMPLIANCE_MODULE.md` |
| Spend Control | SOC2 CC3 | Reserve spend before every paid call; enforce production and monthly caps | `services/orchestrator/orchestrator/storage_spend.py`, `studio/cost.py`, `docs/STORAGE_LAYER.md` |
| Secure Configuration | SOC2 CC5 / CMMC SC | Harden runtime containers and service channels | `deploy/docker-compose.yaml`, `deploy/redis/redis.conf`, `deploy/redis/redis.prod.conf` |
| Development Quality | SOC2 CC1 / CMMC RM | Maintain test/coverage quality gates | `Makefile`, `pyproject.toml`, `tests/**`, `scripts/check_coverage_thresholds.py` |

Evidence artifact generation:
- **Each release:** `release-evidence-<version>.json` names the checks that passed for each control in that run, with their logs, and the fingerprints of every file (`scripts/release_evidence.py`). A control without proof stops the release
- What needs a person: [OUTSIDE_PROOF.md](OUTSIDE_PROOF.md)
- Production control status: `python scripts/production_review_audit.py --json`
- Reliability evidence: `make reliability` writes `docs/evidence/reliability_qualification_baseline_*.json`; the speed test keeps its report with every CI run
- CI attestation artifacts: `reports/promotion-decision*.json`

theFactory's evidence was removed on 2026-12-26 because it describes software that theStudio no longer contains; see [DOCUMENTATION_INDEX.md](DOCUMENTATION_INDEX.md#documents-that-left-the-tree).
