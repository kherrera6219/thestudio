# Definition of Done — theStudio

Document number: TS-6.08
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical  
Audience: Developers, reviewers, and maintainers

A change is done only when every applicable item below is satisfied for the modified scope.

---

## 1. Tests

- [ ] `make test` passes with no failures and no coverage regressions (line ≥80%, branch ≥70%, mixed ≥80%)
- [ ] `make test-ui` passes (TypeScript lint + Vitest)
- [ ] `make test-ui-e2e` passes (Playwright), or the waiver is recorded below
- [ ] `make validate` passes when the change touches docs, schemas, APIs, runtime, or release-sensitive paths
- [ ] New behavior is covered by tests
- [ ] No new `pytest.mark.skip` or `pytest.mark.xfail` is added without a linked issue
- [ ] Test names describe what they verify, not how they verify it

## 2. Documentation

- [ ] Relevant `docs/` files reflect the changed behavior
- [ ] `AGENTS.md` is updated if runtime model, topology, lifecycle, or architecture changed
- [ ] Inline docstrings/comments match the current code path
- [ ] No new contradiction is introduced between docs and code
- [ ] OpenAPI snapshots are regenerated or `python scripts/export_openapi.py --check` passes when routes or schemas change

## 3. Money, Rights and Provenance

- [ ] Paid provider calls are reserved against the production and monthly caps before they are made
- [ ] Spend, rights, QC and provenance changes have tests at or above their coverage floors
- [ ] Rights checks and Creative QC fail closed outside dry runs
- [ ] No test makes a paid provider call

## 4. API Contract

- [ ] External API contracts are unchanged unless explicitly approved
- [ ] New response fields are additive and optional unless guaranteed by all supported backends
- [ ] Console types (`apps/mission-control/app/lib/types.ts` and the generated `types/api.gen.ts`) match the backend payloads

## 5. Runtime Topology

- [ ] Runtime/topology assertions remain accurate for the shipped default topology
- [ ] No UI or docs imply the 38 studio roles are separate processes; they run inside the orchestrator
- [ ] theStudio stays isolated from theFactory: its own ports, Compose project and network, app id and image names
- [ ] Heartbeat/runtime metadata remains accurate and tested when changed

## 6. Security

- [ ] No secrets or credentials are added to code, docs, or config
- [ ] Auth-gated routes still enforce the intended dependency or role boundary
- [ ] Replay detection, deduplication, and circuit-breaker controls are not regressed

## 7. Scope

- [ ] The change does not widen scope beyond the assigned task without approval
- [ ] Out-of-scope gaps found during work are documented separately, not silently bundled in
- [ ] User-visible or operationally significant changes are documented where operators will see them

---

*Source: `AGENTS.md §6`. Update both files together if the standard changes.*
