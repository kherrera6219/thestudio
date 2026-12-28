# Qualification Matrix Runbook

Document number: TS-5.09
Document version: 2.2
Last updated: 2026-12-26
Status: Canonical
Audience: Maintainers, release engineers, and on-call responders

## Purpose

The weekly qualification that release promotion reads. theFactory's matrix also covered
dedicated-agent canaries, LangGraph prototypes and mission artifact checks; those were
removed with the software pipeline (its runbook is archived in
`docs/archive/factory-era/runbooks/`
in git history ([how to read it](../DOCUMENTATION_INDEX.md#documents-that-left-the-tree))).

## What runs

`.github/workflows/qualification.yml`, weekly and on demand:

1. Generate dev TLS certificates and a CI `.env`.
2. Start `redis`, `postgres`, `object-store`, `render-worker`,
   `orchestrator` and `api-gateway`, and wait for readiness (`scripts/wait_for_stack_ready.sh`).
3. **Operator route auth matrix** across `api_key`, `hybrid` and `oidc`:
   `python scripts/operator_route_auth_matrix_qualification.py --execute`.
4. **Qualification summary** against `deploy/promotion-policy.json`:
   `python scripts/qualification_gate_summary.py --policy-file deploy/promotion-policy.json --output-file docs/evidence/qualification_gate_summary_latest.json`.
5. **DORA summary**: `python scripts/dora_metrics_summary.py --output-file docs/evidence/dora_metrics_latest.json`.
6. Upload the evidence (even when a step fails) and tear the stack down.

The live production flow test runs separately in `.github/workflows/live-stack-gate.yml`.

## Run it locally

```bash
make oidc-matrix                # auth matrix (dry run unless the script gets --execute)
make qualification-summary
make dora-metrics
```

Only pass `--execute` against a disposable stack.

## Evidence

- `docs/evidence/operator_route_oidc_matrix_latest.json` and `_history.jsonl`
- `docs/evidence/qualification_gate_summary_latest.json`
- `docs/evidence/dora_metrics_latest.json`

## When it fails

- **Auth matrix:** a route accepted a caller it should refuse, or refused a valid one.
  Treat it as a release blocker; compare against the auth table in
  [../ROUTES_REFERENCE.md](../ROUTES_REFERENCE.md).
- **Qualification summary:** evidence is missing or older than the policy allows. Rerun
  the suite; do not promote until it passes.
- **Stack never ready:** the readiness script dumps container state; start with the
  orchestrator log (migrations and startup guardrails).
