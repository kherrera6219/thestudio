# Current TODO

Document number: TS-0.08
Document version: 2.4
Last updated: 2026-12-24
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
- [ ] Rename the remaining theFactory names (gateway OpenAPI title,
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
- [ ] Add media models to the model inventory the promotion gate reads; two defaults are
      preview models.
- [ ] Rename the last factory agent ids inside the message bus and cost reports
      (`AGENT-03-BROKER`, `AGENT-04-ACCOUNTANT`, `AGENT-00-ORCHESTRATOR`).
- [ ] Add a Songwriter (lyrics and sung vocals) when music videos are next.

## Later

- [ ] Platform uploads (publishing is manual for now).
- [ ] Lip sync beyond what Veo's own audio gives.
- [ ] Upgrade Redis 7.2 to 8 (Dependabot #121). Redis 8 opens the 7.2 data as it is, but 7.2 cannot
      open it afterwards.
- [ ] Migrate Postgres 16 to 17 or newer (needs a dump and restore), and replace Jaeger 1.x,
      which is out of support.
