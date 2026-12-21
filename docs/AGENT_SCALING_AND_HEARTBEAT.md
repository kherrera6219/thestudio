# Role Heartbeats and Workload

Document number: TS-4.08
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Developers, Operators

How the 38 studio roles report what they are doing. The roles are not separate
processes: they all run inside the orchestrator, so their heartbeats are synthesized from
production state. theFactory's per-agent scaling (pod-worker replicas claiming
partitions) was removed with the software pipeline; its notes are archived at
[archive/factory-era/AGENT_SCALING_AND_HEARTBEAT_FACTORY.md](archive/factory-era/AGENT_SCALING_AND_HEARTBEAT_FACTORY.md).

## The heartbeat loop

`heartbeat_service.agent_heartbeat_loop(app)` starts with the orchestrator and runs every
`AGENT_HEARTBEAT_INTERVAL_SECONDS` (default 5, minimum 2). Each pass:

1. Reads open productions from storage and updates the `studio_productions_active` gauge.
2. Asks `studio/workload.work_by_role(productions)` which roles are busy on which
   productions.
3. Builds one heartbeat per role (`_build_non_pod_heartbeat_payloads`) with its state,
   queue depth (number of productions), workload percentage and up to 25 production ids,
   and upserts it into the agent heartbeat table.
4. Emits an `agent.heartbeat` or `agent.state.changed` event envelope onto the Redis
   stream `STATE_STREAM` when the protocol validator and Redis are ready (see
   [PROTOCOL_ENVELOPES.md](PROTOCOL_ENVELOPES.md)).

Set `AGENT_AUTOFILL_NON_POD_HEARTBEATS=false` to turn synthesized heartbeats off. External
callers can still post a heartbeat to `POST /internal/agents/heartbeat`.

## Which roles are busy

`studio/workload.py` maps a production's status to the roles that work on it:

| Production status | Busy roles |
|---|---|
| `draft` | Producer, Legal, Line Producer, Audience |
| `brief_locked` | Producer, Director, Line Producer, Legal, Storyboard, Archivist, Audience, and the Story department |
| `in_production` | Director, Line Producer, Legal, Voice, Composer, Sound Effects, Creative QC, Safety, Version Keeper, Render Wrangler, and the Art and Camera departments |
| `in_review` | Producer, Director, Post Supervisor, Mix Reviewer, Editor, Colorist, Titles, Technical QC, Creative QC, Packager, Version Keeper |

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
| `IDLE` | No productions |
| `VERIFYING` | Department reviewers (Script Editor, Art Reviewer, Continuity, Mix Reviewer) with work |
| `RUNNING` | Producer, Director and department heads with work |
| `ACTIVE` | Everyone else with work |

The workload percentage starts from a base per state and adds a per-category amount per
production, capped at 100. It is an indicator for the Agents page, not a scheduler input.

## Staleness

`AGENT_HEARTBEAT_STALE_SECONDS` (default 45, minimum 10) is when a stored heartbeat counts
as stale. At import the module warns if it is under 3× the interval or under 20 s.

## Related

- [ORCHESTRATOR_MAIN.md](ORCHESTRATOR_MAIN.md#heartbeats-and-workload)
- `services/orchestrator/orchestrator/studio/workload.py`
- `services/orchestrator/orchestrator/heartbeat_service.py`
