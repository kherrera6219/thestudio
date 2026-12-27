# Release Trust and Promotion Gate

Document number: TS-6.10  
Document version: 2.4  
Last updated: 2026-12-27  
Status: Canonical  
Audience: Maintainers, release owners, and auditors

## Purpose

Define and enforce signed release-trust controls so theStudio promotions fail closed unless provenance attestation and policy checks pass.

## Controls Implemented

1. CI release-trust job in `.github/workflows/ci.yml`:
   - Runs after `lint-test`, `docker-build`, `sbom` and `model-inventory`.
   - Limited to `refs/heads/main` and semantic version tags (`refs/tags/v*`).
   - Builds and uploads `reports/release-manifest.json`.
   - Generates provenance attestation with `actions/attest-build-provenance@v2`.
   - Verifies attestation with `gh attestation verify`.
   - Signs the release manifest and SBOM blobs with `cosign sign-blob`.
   - Verifies the resulting cosign bundles before policy evaluation. cosign 3 puts the signature,
     the certificate and the transparency-log entry in one `*.sigstore.json` file.
   - Takes the machine-readable agent model inventory from the `model-inventory` job. That job
     runs on every pull request with only the orchestrator's packages, so a broken export shows
     before `main`. The job that signs installs no Python packages.
   - On a release tag, checks its signature with `scripts/verify_release_tag.sh` and uses the
     evidence of the qualification run that `release.yml` started for the same tag.
   - Summarizes qualification evidence against policy thresholds.
   - Evaluates promotion policy using `scripts/promotion_gate.py`.
   - Uploads release-trust evidence artifacts.

2. Promotion policy file:
   - `deploy/promotion-policy.json`
   - Enforces fail-closed behavior.
   - Requires successful CI status and attestation verification.
   - Requires production-approved model routes.
   - Requires qualification evidence to satisfy configured freshness and consecutive-pass thresholds.
   - Restricts promotion refs to `main` and semantic version tags.

3. Promotion policy evaluator:
   - `scripts/promotion_gate.py`
   - Writes machine-readable decision output (`promotion-decision.json`).
   - Returns non-zero on policy violations to block promotion.

4. Supporting gate inputs:
   - `scripts/export_agent_model_inventory.py`
   - `scripts/qualification_gate_summary.py`
   - `scripts/verify_release_evidence.py`
   - `.github/workflows/qualification.yml` (weekly qualification: schema validation, operator route auth matrix, qualification and DORA summaries)

Each release carries `release-evidence-<version>.json`, written by `scripts/release_evidence.py` just
before publishing: for each control, the checks of that very run with links to their logs, and the
fingerprints of the installer and of every image. The release stops when one of these checks is
missing or did not pass. GitHub attests the file, so `gh attestation verify` shows where it was made.
What no machine can show is listed in it, and in [OUTSIDE_PROOF.md](OUTSIDE_PROOF.md).

Film quality is not part of the gate (a benchmark run of the test briefs, `studio_benchmark.py`, is the closest equivalent and is not wired into the gate).

## Evidence Artifacts

- `release-manifest` artifact:
  - repository/ref/commit/run metadata
  - artifact hash inventory
- `attestation-verification.txt`:
  - attestation verification output
- `reports/cosign/*`:
  - release-manifest and SBOM bundles (`release-manifest.sigstore.json`, `sbom.sigstore.json`) and
    verification logs
- `promotion-decision.json`:
  - allow/deny decision and rejection reasons
- `agent-model-inventory.json`:
  - per-agent primary/fallback model lifecycle and production-approval status
- `qualification-gate-summary.json`:
  - suite freshness, pass windows, and threshold evaluation

## Local Validation

- Evaluate policy locally:
  - `make promotion-gate`
- Verify local release-trust evidence structure:
  - `make release-evidence-verify`
- Export model inventory locally:
  - `python scripts/export_agent_model_inventory.py`
- Rebuild qualification summary locally:
  - `make qualification-summary`
- Run release-trust script tests:
  - `python -m pytest tests/scripts/test_promotion_gate.py`

## Audit Integration

- `scripts/production_review_audit.py` includes `REL-001` (critical):
  - verifies attestation + promotion-gate workflow controls and policy file presence.

## Repository Administration Requirements

These controls are required for a production release but must be configured in GitHub repository settings rather than source code alone:

- branch protection on `main` and release branches/tags
- required status checks for CI, security, and release-trust jobs
- secret scanning and push protection enabled at the repository/org level
- private-key history cleanup and secret rotation completed for previously committed TLS materials
