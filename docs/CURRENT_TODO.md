# Current TODO

Document number: TS-0.08
Document version: 2.10
Last updated: 2026-12-28
Status: Canonical
Audience: Maintainers, operators, and AI coding agents

The active list for theStudio. theFactory's last list is archived at
`docs/archive/factory-era/CURRENT_TODO_FACTORY_2026-12-19.md`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).
Current state is in [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## Now

- [ ] Finish the first real film: film the rejected clips again in vertical and take it to a master.
      Record cost and quality.
- [ ] Do a paid production of 65 s to 2 min with a spend cap.
- [ ] Update the installed desktop app to a version with titles and hashtags (PR #175).

## Next

- [ ] Try with paid models what was only tested with stand-ins: changing a clip, subtitles and
      dubbing, titles and hashtags, Seedance.
- [ ] Open an export in Premiere Pro and DaVinci Resolve.
- [ ] Read BytePlus's terms for Seedance before films made with it are published.
- [ ] Work through [OUTSIDE_PROOF.md](OUTSIDE_PROOF.md): new users, a screen reader, a lawyer.
- [ ] Rename the last theFactory names. They need a migration, because saved data and
      installed apps use them: `FACTORY_IMAGE_TAG`, `factory.log`, the `factory_*` metric
      names, the `mission-audit-artifacts` bucket name.
- [ ] Drop the leftover mission tables with a migration.
- [ ] Delete the stale Trivy code-scanning configurations for removed services.
- [ ] Check the playbooks and status sheet on the first real run: read the prompts and the
      guide ids in the log, and drop guides that do not help.
- [ ] Review the film playbooks by 2027-03-23; the advice on video models dates quickly.
- [ ] Feed lessons from finished productions into the knowledge lake.
- [ ] Get a C2PA certificate from a trusted issuer for published masters.
- [ ] Add media models to the model inventory the promotion gate reads.
- [ ] Rename the last factory agent ids inside the message bus and cost reports
      (`AGENT-03-BROKER`, `AGENT-04-ACCOUNTANT`, `AGENT-00-ORCHESTRATOR`).
- [ ] Add a Songwriter (lyrics and sung vocals) when music videos are next.

## Later

- [ ] Platform uploads (publishing is manual for now).
- [ ] Lip sync beyond what the video model's own audio gives.
- [ ] Migrate Postgres 16 to 17 or newer (needs a dump and restore).
