# Current TODO

Document number: TS-0.08
Document version: 2.2
Last updated: 2026-12-23
Status: Canonical
Audience: Maintainers, operators, and AI coding agents

The active list for theStudio. theFactory's last list is archived at
[archive/factory-era/CURRENT_TODO_FACTORY_2026-12-19.md](archive/factory-era/CURRENT_TODO_FACTORY_2026-12-19.md).
Current state is in [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## Now

- [ ] Enter the Gemini key (and optionally xAI and ElevenLabs) in the console vault.
- [ ] Do a dry-run production end to end on the installed desktop app.
- [ ] Do the first paid production (65 s to 2 min) with a spend cap, and record cost and
      quality.

## Next

- [ ] Let the console set `brief.series` so episodes can join a series without the API.
- [ ] Rename the remaining theFactory names (gateway OpenAPI title, tray labels,
      `FACTORY_IMAGE_TAG`, `factory.log`, alert and dashboard files, `thefactory_common`,
      `FactoryError`, the `factory_*` metric names, the `mission-audit-artifacts` bucket
      name, `.env.example` comments).
- [ ] Drop the leftover mission tables with a migration.
- [ ] Delete the stale Trivy code-scanning configurations for removed services.
- [ ] Check the playbooks and status sheet on the first real run: read the prompts and the
      guide ids in the log, and drop guides that do not help.
- [ ] Review the film playbooks by 2027-03-23; the advice on video models dates quickly.
- [ ] Feed lessons from finished productions into the knowledge lake.
- [ ] Decide whether to use Qdrant and Neo4j (bible search, continuity graph) or remove them.
- [ ] Get a C2PA certificate from a trusted issuer for published masters.
- [ ] Set `PGBOUNCER_HOST_PORT=5534` in `.env.example`.
- [ ] Add media models to the model inventory the promotion gate reads; two defaults are
      preview models.
- [ ] Rename the last factory agent ids inside the message bus and cost reports
      (`AGENT-03-BROKER`, `AGENT-04-ACCOUNTANT`, `AGENT-00-ORCHESTRATOR`).
- [ ] Add a Songwriter (lyrics and sung vocals) when music videos are next.

## Later

- [ ] Platform uploads (publishing is manual for now).
- [ ] Lip sync beyond what Veo's own audio gives.
- [ ] Data migrations for Postgres 16 to 17+ and Redis 7.2 to 8, and replace Jaeger 1.x.
