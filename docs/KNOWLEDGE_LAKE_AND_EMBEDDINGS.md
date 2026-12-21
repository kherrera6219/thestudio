# Qdrant, Neo4j and Embeddings

Document number: TS-4.07
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Developers, operators

theStudio inherited theFactory's "knowledge lake": Qdrant for vectors, Neo4j for a graph,
and an embedding client. **No studio code reads or writes them today.** Both databases
are started by Compose and checked for readiness, and their client modules are kept, but
the story bible, references and series reuse are stored in PostgreSQL and searched by
token matching (`studio/bible.py`). Milvus, theFactory's second vector store, was removed
in build-out PR 10e.

## What runs

| Piece | Where | Used for now |
|---|---|---|
| Qdrant | service `qdrant`, host port 6434 | Readiness only (`/health`, `/readyz`, data plane page in the console) |
| Neo4j | service `neo4j`, host ports 7574 (HTTP) and 7787 (Bolt) | Readiness only; `Neo4jAdapterNotReady` alert |
| `qdrant_store.py` | orchestrator | `qdrant_ready`, plus unused `ensure_collection`, `upsert_knowledge`, `list_knowledge` |
| `neo4j_store.py` | orchestrator | `neo4j_ready`, plus unused writers and queries keyed by mission id |
| `knowledge_embeddings.py` | orchestrator | Embedding config and `vector_for_content`, used only by `qdrant_store` |

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `QDRANT_ENABLED`, `QDRANT_URL` | `true`, `http://qdrant:6333` | Turn the Qdrant probe on |
| `QDRANT_COLLECTION` | `mission_knowledge` | Collection name, left from theFactory |
| `QDRANT_VECTOR_SIZE` | 256 | Vector size |
| `NEO4J_ENABLED`, `NEO4J_URL` | `true`, `http://neo4j:7474` | Turn the Neo4j probe on |
| `KNOWLEDGE_EMBEDDING_PROVIDER` | `gemini` | `gemini`, `openai` or `deterministic` (hash vectors, no API call) |
| `KNOWLEDGE_EMBEDDING_MODEL` | empty | Empty picks `gemini-embedding-2` or `text-embedding-3-large` |

## Options

Two ways forward, tracked in [CURRENT_TODO.md](CURRENT_TODO.md):

- **Use them.** Semantic search over the story bible and past productions (Qdrant), and a
  continuity graph of characters, locations and episodes (Neo4j). The client modules
  would need studio-shaped keys (production and series ids instead of mission ids).
- **Remove them.** Drop the services, settings, alerts and client modules, which saves
  two containers and their memory on a desktop install.

Until one is chosen, leave both running: the console's data plane page and the
optional-adapter alerts expect them.
