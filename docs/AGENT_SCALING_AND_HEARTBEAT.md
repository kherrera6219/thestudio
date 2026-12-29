# Role Heartbeats and Workload

Document number: TS-4.08
Document version: 2.4
Last updated: 2026-12-29
Status: Canonical
Audience: Developers, Operators

How the 38 studio roles report what they are doing. The roles are not separate
processes: they all run inside the orchestrator, so their heartbeats are synthesized from
the steps that are running. theFactory's per-agent scaling (pod-worker replicas claiming
partitions) was removed with the software pipeline; its notes are archived at
`docs/archive/factory-era/AGENT_SCALING_AND_HEARTBEAT_FACTORY.md`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).

## The heartbeat loop

`heartbeat_service.agent_heartbeat_loop(app)` starts with the orchestrator and runs every
`AGENT_HEARTBEAT_INTERVAL_SECONDS` (default 5, minimum 2). Each pass:

1. Asks PostgreSQL which jobs run, and `studio/activity.snapshot()` which roles have a step running, and on which
   productions.
2. Builds one heartbeat per role (`_build_non_pod_heartbeat_payloads`) with its state,
   queue depth (number of productions), workload percentage and up to 25 production ids.
3. Writes them all into the agent heartbeat table, in one statement, when one of them changed or the
   last write is 15 seconds old, and updates the `studio_productions_active` gauge.
4. Emits an `agent.heartbeat` or `agent.state.changed` event envelope onto the Redis
   stream `STATE_STREAM` when the protocol validator and Redis are ready (see
   [PROTOCOL_ENVELOPES.md](PROTOCOL_ENVELOPES.md)).

Set `AGENT_AUTOFILL_NON_POD_HEARTBEATS=false` to turn synthesized heartbeats off. External
callers can still post a heartbeat to `POST /internal/agents/heartbeat`.

## Which roles are busy

A role is busy only while one of its steps runs. Every model call made as a role, and every
production step (generation jobs, narration, sound, edit, render, checks), is wrapped in
`studio/activity.py`, which keeps the running steps in memory with their production id. A
finished step still counts for 12 seconds so short calls are not missed between two
heartbeats. Each process also writes the step and roles of its jobs to `studio_jobs` when it
renews them (every 10 seconds), so work in another process shows too.

`studio/roster.runs_as()` says how each role's job gets done, and the Agents page shows it:

| How | Roles |
|---|---|
| Its own model calls | Producer, Director, Head Writer, Script Editor, Researcher, Production Designer, Art Reviewer, Storyboard Artist, Director of Photography, Mix Reviewer, Legal, Creative QC, Audience Analyst, Sound Effects |
| Covered by another role's call | Screenwriter, Dialogue and Hook Writer (Head Writer); Continuity and Safety (Creative QC) |
| A fixed studio step or a media model | All others |

A production whose last run stopped for a decision (`needs_decision`,
`shoot_needs_decision`, `shoot_stopped_at_cap`, `shoot_partial`) or that waits for
screening counts as **waiting on you**, not as work for the roles. The operations summary
lists those production ids, and the console shows them.

Roles whose build-out PR has not landed would show as offline; with `BUILD_PROGRESS` at 11
in `studio/roster.py`, all 38 are online.

## State and workload

| State | When |
|---|---|
| `ERROR` | The database is not ready, or the protocol bus is not ready for the Director, department heads and reviewers |
| `IDLE` | No step running |
| `VERIFYING` | Department reviewers (Script Editor, Art Reviewer, Continuity, Mix Reviewer), Creative QC, Technical QC and Legal with work |
| `RUNNING` | Producer, Director and department heads with work |
| `ACTIVE` | Everyone else with work |

The workload percentage starts from a base per state and adds a per-category amount per
production, capped at 100. It is an indicator for the Agents page, not a scheduler input.

## Staleness

`AGENT_HEARTBEAT_STALE_SECONDS` (default 45, minimum 10) is when a stored heartbeat counts
as stale. At import the module warns if it is under 3× the interval or under 20 s.

## Related

- [ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md#heartbeats-and-workload)
- `services/orchestrator/orchestrator/studio/activity.py`
- `services/orchestrator/orchestrator/studio/workload.py`
- `services/orchestrator/orchestrator/heartbeat_service.py`
