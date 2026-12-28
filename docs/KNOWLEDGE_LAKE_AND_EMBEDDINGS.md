# Knowledge Lake

Document number: TS-4.07
Document version: 2.3
Last updated: 2026-12-28
Status: Canonical
Audience: Developers, operators

The knowledge lake holds what the studio's AI agents should know before they start. Today
that is the film playbooks, kept in PostgreSQL. What the crew has done on a production is not
in the lake: each agent reads that from the production's own records, on the status sheet.
Lessons from finished productions are planned and not built.

## Film playbooks

The files are in `services/orchestrator/orchestrator/knowledge/film/`: five **core playbooks**
(story, explainer, faceless channel, ad, music video) and 26 **how-to guides**, written in the
studio's own words with their sources listed in each file. The README there says how to change
them. `manifest.json` gives the pack's version, its review date and who each guide is for.

| | Core playbook | How-to guides |
|---|---|---|
| Who gets it | Every role that calls a model, except Legal; the Director of Photography gets guides only | The same roles, when a guide fits |
| How it arrives | Read from the release and added to the role's guidance (`studio/playbooks.py`, `core_lines`) | Searched in PostgreSQL for each model call on a production |
| How much | The sections that role works from (`CORE_SECTIONS`) | Up to three whole guides, 4,200 characters in all |
| If the database fails | Still there | Left out; the role works without them |

**Publishing.** At startup the orchestrator publishes the pack (`storage_knowledge.publish`,
tables from V018). A revision is named after the exact text, never changed, and one revision
is active. An older release makes its own revision active again. This follows theFactory's
knowledge packs, without the staging step: a pack is reviewed in its pull request.

**Search.** Role, project type, look and tier must match first. Then PostgreSQL full-text
search ranks by what the job needs (the task, vertical video, characters, open notes), and
less by words from the brief. The log names the guides each call was given.

## Status sheet

`studio_context.py` puts one page of facts ahead of the task in every model call made for a
production: stage, what was decided, what is done, open notes and what comes next. It is built
fresh from PostgreSQL (`studio/status_sheet.py`, `storage_productions.production_progress`) and
labelled as information, not instructions. Creative QC and the Art Reviewer are not shown their
own earlier verdicts. Legal gets no sheet and no guides. The production page and
`GET /v1/productions/{production_id}/status-sheet` show the same sheet.

## Watching what was filmed

Facts on a sheet do not show a picture. Every role that works on a production with clips is told which
shots, and which draft or finished film, it can watch. It asks for them by name when its job needs it,
and the task comes back once with frames (`studio_viewing.py`). That is one more model call, so nobody
gets the videos unasked.

## What was removed

theFactory kept knowledge in Qdrant (vectors), Neo4j (graph) and Milvus, filled through an
embedding client. No studio code ever read or wrote them. Milvus went in build-out PR 10e;
Qdrant, Neo4j and the embedding client on 2026-12-25, which saves two containers and their
memory on every PC. With 26 guides, PostgreSQL full-text search is enough.

Compose still lists the volumes `qdrant-data` and `neo4j-data`, only so that *Remove
everything* also deletes what an older version left behind.
