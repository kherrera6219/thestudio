# Implementation Status

Document number: TS-0.07
Document version: 2.7
Last updated: 2026-12-26
Status: Canonical
Audience: Operators, developers, maintainers, and auditors

The current state of theStudio. When an older document or anything under
[archive/](archive/) disagrees with this file, this file wins. theFactory's last status
snapshot is kept at
[archive/factory-era/IMPLEMENTATION_STATUS_FACTORY_2026-12-16.md](archive/factory-era/IMPLEMENTATION_STATUS_FACTORY_2026-12-16.md).

## Summary

theStudio is built out in code: all 13 build-out PRs and their four milestones are merged
on `main`, plus the gap-closing work after them. It has **not yet made a production with
real, paid provider calls**. Every end-to-end run so far used the `dry-run` media provider,
which returns placeholder media at no cost.

| Milestone | What it covers | State |
|---|---|---|
| M1, first video | Brief, script, storyboard, shot engine, render, screening, QC (PRs 1 to 8) | In code; no paid run yet |
| M2, studio only | Factory pipeline, services, roster and flags removed (PRs 9, 10a to 10e) | Done |
| M3, episodes | Chapters, cutdowns, thumbnails, story bible, series reuse, storage policy (PRs 11, 12a, 12b) | In code |
| M4, features | Acts, per-act screenings, trailer, staged long renders (PR 13, #101) | In code |

## What works

| Area | State | Where |
|---|---|---|
| Producer intake and brief lock | Done, with runtime estimate and rights review at lock | `studio/brief.py`, `studio/producer.py`, `studio_intake.py` |
| Script, Script Editor review, storyboard, shot list re-estimate | Done | `studio/script.py`, `studio_writing.py` |
| Media providers: Gemini (Omni, Nano Banana, TTS, Lyria), xAI Grok Imagine, ElevenLabs sound | Adapters done; live calls only tested with mocks | `studio/providers/`, `studio_generation.py` |
| Prompt rights checks, refusal rewrite | Done, fail closed unless `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS` | `studio/rights.py`, `studio_generation.py` |
| Shot engine, spend reservations (media and text calls), monthly cap | Done | `studio/shoot.py`, `studio_shoot.py`, `storage_spend.py`, `studio_text_spend.py` |
| Creative QC with redos | Done, fail closed unless `STUDIO_ALLOW_UNREVIEWED_QC` | `studio/qc.py`, `studio_qc.py` |
| Narration and sound passes | Done | `studio_narration.py`, `studio_sound.py`, `studio/sound.py` |
| Render worker, masters, cutdowns, chapters, thumbnails | Done; FFmpeg on internal `render-net` | `services/render-worker/`, `studio_render.py`, `studio_package.py` |
| Provenance manifest, AI labels, C2PA signing | Done; the local test certificate is valid but not trusted by viewers | `studio/provenance.py`, `deploy/c2pa/` |
| Screening, review, approval, delivery | Done | `studio_screening.py`, console `/screening` |
| Screening notes to priced shot changes | Done; no paid run yet | `studio/changes.py`, `studio_changes.py`, `storage_changes.py` |
| Playing single shots, saving videos, opening them in another player | Done; opening in another player is in the desktop app only | console shot board and `/screening`, `apps/mission-control/electron/` |
| Episodes and series reuse | Done; series is set through the API only | `studio/episode.py`, `studio/bible.py` |
| Features (acts, trailer) | Done | `studio/feature.py` |
| Console (web and Windows desktop) | Done | `apps/mission-control/` |
| Studio metrics and alerts | Done | `orchestrator_metrics.py`, `deploy/monitoring/` |

## Known gaps and leftovers

- **No paid run yet.** The next step is a dry run on kevin's machine, then a real 65 second
  to 2 minute production with a spend cap. See [setup/05-first-production.md](setup/05-first-production.md).
- **The film playbooks have not been tried with a live model.** They and the status sheet are
  tested up to the prompt, not on the result.
- **Search is in PostgreSQL.** Playbooks use its full-text search. Story bible search is token matching on assets
  in PostgreSQL.
- **Names left from theFactory**, kept because saved data, installed apps or dashboards use
  them: `FACTORY_*` settings, the `factory.log` file name, the `factory_*` metrics, the
  `.thefactory` vault folder in the console container and the `hgr-network` network.
  `FactoryError` is also still in the code. All of them, with reasons, are in
  `tests/test_old_names.py`.
- **Mission tables** from theFactory remain in the database, empty; no migration drops them yet.
  What that needs is in [STORAGE_LAYER.md](STORAGE_LAYER.md).
- **Trivy shows "neutral" on PRs** because GitHub code scanning still holds configurations
  for services that were removed.

## Runtimes

Python 3.14 (`python:3.14-slim-trixie`) and Node 26 (`node:26-alpine3.24`), both pinned by
digest. Python moved in PR #106 (2026-12-21) and Node in PR #133 (2026-12-24). CI also runs `ruff format --check` and `mypy`.
