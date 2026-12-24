# Film playbooks

Written guidance for the crew, in the studio's own words, based on how people make AI films, ads,
explainers and music videos today. Last researched 2026-12-23; review by 2027-03-23, because
advice tied to a model goes out of date quickly.

- `core/`: one playbook per project type. Each role always gets its sections of the matching one.
- `guides/`: short how-to guides. The knowledge lake picks up to three that fit the job.
- `manifest.json`: what each file is for: roles, project types, looks, tiers and search words.

To change the guidance, edit the file, raise `version` in the manifest and merge. The orchestrator
publishes the new version the next time it starts. Keep a playbook's section headings, because
`studio/playbooks.py` uses them to decide who reads what. `## Sources` is for people and never
reaches a prompt. It says what kind of source each one is: many are tool makers writing about
their own product, so their advice was kept only where it made sense on its own or others agreed.
