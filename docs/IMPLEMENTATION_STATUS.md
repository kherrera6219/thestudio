# Implementation Status

Document number: TS-0.07
Document version: 2.10
Last updated: 2027-01-01
Status: Canonical
Audience: Operators, developers, maintainers, and auditors

The current state of theStudio. When an older document disagrees with this file, this file wins. theFactory's last status
snapshot is kept at
`docs/archive/factory-era/IMPLEMENTATION_STATUS_FACTORY_2026-12-16.md`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).

## Summary

theStudio is built out in code: all 13 build-out PRs and their four milestones are merged
on `main`, plus the work after them. **No film has been finished with paid models yet.** Two
real films are under way: paid models wrote their scripts and made their reference pictures and all of
their clips. The first film's clips were made twice; in both films the quality check sent most clips
back, and both stopped at their caps. The faults behind that have fixes (PRs #171 to #173, #177, #178
and #180 to #182). The newest of them, #178 and #180 to #182, have not worked on a paid film yet. Whole films from
idea to master have only been made with free stand-ins (`dry-run` placeholders and `sample` test
patterns).

| Milestone | What it covers | State |
|---|---|---|
| M1, first video | Brief, script, storyboard, shot engine, render, screening, QC (PRs 1 to 8) | In code; paid up to the clips, not yet to a finished film |
| M2, studio only | Factory pipeline, services, roster and flags removed (PRs 9, 10a to 10e) | Done |
| M3, episodes | Chapters, cutdowns, thumbnails, story bible, series reuse, storage policy (PRs 11, 12a, 12b) | In code |
| M4, features | Acts, per-act screenings, trailer, staged long renders (PR 13, #101) | In code |

## What works

| Area | State | Where |
|---|---|---|
| Producer intake and brief lock | Done, with runtime estimate and rights review at lock | `studio/brief.py`, `studio/producer.py`, `studio_intake.py` |
| Script, Script Editor review, storyboard, shot list re-estimate | Done | `studio/script.py`, `studio_writing.py` |
| Media providers: Gemini (Omni, Nano Banana, TTS, Lyria), xAI Grok Imagine, BytePlus Seedance, ElevenLabs sound | Adapters done. Gemini has made pictures and clips for two real films; xAI, Seedance and ElevenLabs are only tested with mocks | `studio/providers/`, `studio_generation.py` |
| Prompt rights checks, refusal rewrite | Done, fail closed unless `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS` | `studio/rights.py`, `studio_generation.py` |
| Shot engine, spend reservations (media and text calls), monthly cap | Done | `studio/shoot.py`, `studio_shoot.py`, `storage_spend.py`, `studio_text_spend.py` |
| Creative QC with redos | Done, fail closed unless `STUDIO_ALLOW_UNREVIEWED_QC` | `studio/qc.py`, `studio_qc.py` |
| Reviewers who watch the video with its sound (Gemini; other models get pictures) | Done; not yet on a paid film | `studio/watching.py`, `studio_dailies.py`, `studio_final.py` |
| The film as a comic, with notes per shot that the clip is filmed from | Done; no paid comic yet | `studio/comic.py`, `studio_comic.py` |
| Flow Master: how shots open and end, a look at every cut, free trims and fades | Done; not yet on a paid film | `studio/flow.py`, `studio_flow.py` |
| Legal reads new words once, and looks at the finished film | Done; not yet on a paid film | `studio/rights.py`, `studio/final_review.py`, `studio_final.py` |
| Draft of an unfinished film, comparing notes on it, the priced plan for rejected clips | Done | `studio_dailies.py`, `studio_fix_plan.py` |
| Repair orders for rejected clips, shots that go on from each other, the client's notes and choice for each clip | Done; no paid order yet | `studio/retakes.py`, `studio_takes.py`, `studio_frames.py`, `studio_clip_choice.py` |
| A longer film offered when the story does not fit | Done | `studio/story_length.py` |
| Agents that ask to watch a shot, the draft or the film | Done | `studio_viewing.py` |
| Editing and redrawing single shots, script rewrites from notes | Done | `studio_plan.py`, `studio/board.py` |
| Own pictures, cast of earlier films, ready-made looks | Done; Legal's model has not judged a real upload yet | `studio_own_pictures.py`, `studio/looks.py` |
| Timeline editor | Done | `studio/timeline.py`, `studio_timeline.py` |
| Export for Premiere Pro and DaVinci Resolve | Done; not opened in either program yet | `studio_editor_export.py`, `studio/editor_xml.py` |
| Changing one thing in a clip | Done; no paid order yet | `studio_repair.py` |
| Subtitles in 15 languages, dubbed narrator | Done; no paid run yet | `studio_translate.py`, `studio/translate.py` |
| Titles, descriptions and hashtags | Done; no live model asked yet | `studio_publishing.py`, `studio/publishing.py` |
| Narration and sound passes | Done. Finding the second of each sound in a clip is only tested with stand-ins for the model | `studio_narration.py`, `studio_sound.py`, `studio/sound.py`, `studio/spotting.py` |
| Render worker, masters, cutdowns, chapters, thumbnails | Done; FFmpeg on internal `render-net` | `services/render-worker/`, `studio_render.py`, `studio_package.py` |
| Provenance manifest, AI labels, C2PA signing | Done; the local test certificate is valid but not trusted by viewers | `studio/provenance.py`, `deploy/c2pa/` |
| Screening, review, approval, delivery | Done | `studio_screening.py`, console `/screening` |
| Screening notes to priced shot changes | Done; no paid run yet | `studio/changes.py`, `studio_changes.py`, `storage_changes.py` |
| Playing single shots, saving videos, opening them in another player | Done; opening in another player is in the desktop app only | console shot board and `/screening`, `apps/mission-control/electron/` |
| Episodes and series reuse | Done; the series is set in the console or the API | `studio/episode.py`, `studio/bible.py` |
| Features (acts, trailer) | Done | `studio/feature.py` |
| Console (web and Windows desktop) | Done | `apps/mission-control/` |
| Work that survives a restart, Stop and Carry on | Done | `job_keeper.py`, `job_stop.py`, `storage_jobs.py` |
| Trash, export, daily backups with a weekly restore test | Done | `studio_deletion.py`, `studio_export.py`, `studio_backup.py`, `studio_maintenance.py` |
| Activity log, Health page, support file | Done | `storage_audit.py`, `studio_health.py`, `apps/mission-control/electron/support-file.ts` |
| Studio metrics and alerts | Done | `orchestrator_metrics.py`, `deploy/monitoring/` |

## Known gaps and leftovers

- **No finished paid film yet.** The next step is to take one short film to a master, then a 65 second to 2 minute production with a spend cap. See
  [setup/05-first-production.md](setup/05-first-production.md).
- **The nightly speed test with 60 people fails** while a film is being shot: reads take up to about
  1.3 seconds instead of 0.75. With 20 people, on every change, it passes.
- **Repairing a rejected clip is not proven.** Whether Google's model changes a clip as asked, and
  whether characters stay apart, needs a paid clip.
- **The effect of the film playbooks has not been judged.** They and the status sheet are tested up to
  the prompt, not on the result.
- **Seedance's terms have not been read,** and its address and price are not confirmed by an order.
- **No platform uploads.** Publishing is by hand.
- What only a real PC, money or another person can show is in [OUTSIDE_PROOF.md](OUTSIDE_PROOF.md).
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

Python 3.15 (`python:3.15-slim-trixie`) and Node 26 (`node:26-alpine3.24`), both pinned by
digest. Python moved to 3.14 in PR #106 (2026-12-21) and to 3.15 on 2027-01-01, Node in PR #133 (2026-12-24). CI also runs `ruff format --check` and `mypy`.
