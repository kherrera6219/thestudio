# Knowledge Lake, Qdrant, Neo4j and Embeddings

Document number: TS-4.07
Document version: 2.1
Last updated: 2026-12-23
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

## Qdrant, Neo4j and embeddings

theStudio also inherited theFactory's Qdrant (vectors), Neo4j (graph) and an embedding client.
**No studio code reads or writes them today.** Both databases are started by Compose and
checked for readiness, and their client modules are kept, but the playbooks, story bible,
references and series reuse are in PostgreSQL. With 26 guides, full-text search is enough.
Milvus, theFactory's second vector store, was removed in build-out PR 10e.

### What runs

| Piece | Where | Used for now |
|---|---|---|
| Qdrant | service `qdrant`, host port 6434 | Readiness only (`/health`, `/readyz`, data plane page in the console) |
| Neo4j | service `neo4j`, host ports 7574 (HTTP) and 7787 (Bolt) | Readiness only; `Neo4jAdapterNotReady` alert |
| `qdrant_store.py` | orchestrator | `qdrant_ready`, plus unused `ensure_collection`, `upsert_knowledge`, `list_knowledge` |
| `neo4j_store.py` | orchestrator | `neo4j_ready`, plus unused writers and queries keyed by mission id |
| `knowledge_embeddings.py` | orchestrator | Embedding config and `vector_for_content`, used only by `qdrant_store` |

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `QDRANT_ENABLED`, `QDRANT_URL` | `true`, `http://qdrant:6333` | Turn the Qdrant probe on |
| `QDRANT_COLLECTION` | `mission_knowledge` | Collection name, left from theFactory |
| `QDRANT_VECTOR_SIZE` | 256 | Vector size |
| `NEO4J_ENABLED`, `NEO4J_URL` | `true`, `http://neo4j:7474` | Turn the Neo4j probe on |
| `KNOWLEDGE_EMBEDDING_PROVIDER` | `gemini` | `gemini`, `openai` or `deterministic` (hash vectors, no API call) |
| `KNOWLEDGE_EMBEDDING_MODEL` | empty | Empty picks `gemini-embedding-2` or `text-embedding-3-large` |

### Options

Two ways forward, tracked in [CURRENT_TODO.md](CURRENT_TODO.md):

- **Use them.** Semantic search over the story bible and past productions (Qdrant), and a
  continuity graph of characters, locations and episodes (Neo4j). The client modules
  would need studio-shaped keys (production and series ids instead of mission ids).
- **Remove them.** Drop the services, settings, alerts and client modules, which saves
  two containers and their memory on a desktop install.

Until one is chosen, leave both running: the console's data plane page and the
optional-adapter alerts expect them.
