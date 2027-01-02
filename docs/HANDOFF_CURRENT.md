# Current Handoff

Document number: TS-0.06
Document version: 2.6
Last updated: 2027-01-02
Status: Canonical
Audience: Maintainers, operators, and AI coding agents

## Start here

theStudio is an AI movie studio: you bring an idea to the Producer, approve a brief and a
budget, and a roster of 38 AI roles writes, shoots, scores, edits and renders the video.
It began as a copy of theFactory (a software agent factory) and is now a separate
project. Nothing syncs back to theFactory.

- What it is: [00_PRODUCT_OVERVIEW.md](00_PRODUCT_OVERVIEW.md)
- What works and what doesn't: [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
- What to do next: [CURRENT_TODO.md](CURRENT_TODO.md)
- How it is built: [ARCHITECTURE.md](ARCHITECTURE.md)
- Setting it up: [setup/README.md](setup/README.md)
- Rules for coding agents: [../AGENTS.md](../AGENTS.md)

## Where things stand (2026-12-29)

- The 13-PR build-out (#57 to #100) and the gap work after it (#101 to #105) are merged.
- PR #106 (merged 2026-12-21) moved the runtimes to Python 3.14 and Node 24 and tightened lint and typing.
- Since then (#122 to #132): every idle crew role got a job, film playbooks and a status sheet
  feed the agents, the Windows app installs with its own keys, the console has a new design
  that opens dark, the Producer talks an idea through with you, screening notes become priced
  shot changes, and videos can be played, saved and opened in another player.
- PR #133 moved the console to Node 26 and brought the dependencies up to date. Redis 8
  followed: it opens existing 7.2 data as it is, but 7.2 cannot open that data afterwards.
- PRs #136 to #145 and #167 to #170 made the studio dependable: spending caps that hold, work that
  survives a restart, Stop, encrypted keys, an activity log, trash, export, backups that test
  themselves, clear errors, a Health page, updates that go back by themselves, and evidence with
  every release.
- PRs #171 to #173 fixed what the first real film showed: refused video orders, the wrong shape,
  false safety stops and music in single clips. They added the next-step buttons, progress, the draft
  and the priced plan for rejected clips.
- PR #174 added storyboard and timeline editing, own pictures, cast and series, looks, changing a
  clip, Seedance, other languages and the export for editors. PR #175 added titles, descriptions and
  hashtags.
- PR #177 repairs rejected clips instead of filming them from nothing, makes shots go on from each
  other, and takes the client's notes and choice for every clip.
- PRs #178 and #180 to #182 came from the second real film. The reviewers watch the video itself, Legal
  reads once and then looks at the finished film, the film is shown as a comic before filming, the
  Flow Master plans and checks how shots join, clips are 10 to 15 seconds long, and sound effects
  are placed at the second they are seen. None of it has worked on a paid film yet.
- The documentation has been rewritten for theStudio; theFactory-era documents are in
  `docs/archive/factory-era/` in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).
- Two real films have paid clips. Most were rejected, both films stopped at their caps and none is
  finished yet. What is
  proven is in [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md); the first-run guide is
  [setup/05-first-production.md](setup/05-first-production.md).

## Running it side by side with theFactory

theStudio uses its own ports (theFactory's plus 100: console 3200, gateway 8200,
orchestrator 8201, MCP 8202, dashboard 8280 (optional), data services +100), its own Compose project
(`thestudio`, or `thestudio-app` from the desktop installer), its own images
(`thestudio-*`), its own app id (`com.thestudio.console`) and its own Docker network
(`thestudio_hgr-network`). Both stacks can run on one machine.

## Testing

```bash
LIVE_GATEWAY_URL=http://127.0.0.1:1 LIVE_ORCHESTRATOR_URL=http://127.0.0.1:1 pytest -n 4
```

Storage tests need PostgreSQL 16: the fixture starts one with `initdb` when not run as
root, or set `STUDIO_PG_TEST_DSN` in `key=value` form. Console checks: `npm run lint`,
`npm test` and `npm run build` in `apps/mission-control`. After changing gateway routes run
`npm run gen:api` there. Documentation checks: `python scripts/validate_documentation.py`
and `python scripts/production_review_audit.py`.

theFactory's last handoff is archived at
`docs/archive/factory-era/HANDOFF_FACTORY_2026-12-19.md`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).
