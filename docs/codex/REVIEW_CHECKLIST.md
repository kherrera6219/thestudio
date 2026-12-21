# PR Review Checklist — theStudio

Document number: TS-6.09
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical  
Audience: Authors, reviewers, and maintainers

Use this checklist for every pull request. The author fills it out; the reviewer verifies it.

---

## Author checklist

### Tests & CI
- [ ] `make lint` passes
- [ ] `make test` passes
- [ ] `make test-ui` passes
- [ ] `make test-ui-e2e` passes, or the waiver is recorded below
- [ ] `make validate` passes when the change touches schema/runtime-sensitive areas

### Code correctness
- [ ] Every touched file was read before it was changed
- [ ] The diff matches the task and does not introduce unrelated scope
- [ ] Edge cases and failure paths are handled explicitly

### Money, rights and provenance
- [ ] Every paid provider call is covered by a spend reservation, and a failed call releases it unless the provider charged
- [ ] Caps (per production and `STUDIO_MONTHLY_CAP_USD`) cannot be bypassed by the change
- [ ] Rights checks and Creative QC still fail closed outside dry runs
- [ ] Masters still carry the provenance manifest, the AI label and the C2PA signature when signing is on
- [ ] Tests never make paid provider calls

### Orchestrator / Runtime
- [ ] Production status moves follow `studio/production_records.py`
- [ ] New migrations are new `V0NN_*.sql` files; applied ones are untouched
- [ ] Internal write paths still respect auth and persistence boundaries

### Console / Frontend
- [ ] UI types match backend payloads (`npm run gen:api` after gateway route changes)
- [ ] No fictional roster, cost or production state is introduced
- [ ] Accessibility/status affordances remain intact where UI changed

### Security
- [ ] No new secrets in code or config
- [ ] Auth checks are not bypassed or weakened
- [ ] Replay/dedup/circuit-breaker controls remain intact where applicable

### Documentation
- [ ] Relevant docs reflect the behavior change
- [ ] `AGENTS.md` updated if architecture/topology/lifecycle changed
- [ ] No new doc-to-code contradiction introduced

---

## Reviewer checklist

- [ ] Diff is consistent with the stated intent
- [ ] Tests cover the changed code paths
- [ ] The Definition of Done in `docs/codex/DEFINITION_OF_DONE.md` is satisfied
- [ ] No conflict markers, dead code, or accidental debug scaffolding remain

---

## Waiver log

If any item above is waived, record it here with a reason.

| Item waived | Reason | Approved by |
|---|---|---|
| | | |

---

*Derived from `AGENTS.md §6` and `docs/codex/DEFINITION_OF_DONE.md`.*
