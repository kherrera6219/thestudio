-- V018: the knowledge lake's film playbooks.
-- A pack is published as immutable revisions; the pack row points at the active one.
-- Based on theFactory's knowledge packs, without its staging, scopes and vector mirrors:
-- a pack ships with the release and is reviewed in its pull request. Idempotent.

CREATE TABLE IF NOT EXISTS knowledge_packs (
    pack_id TEXT PRIMARY KEY,
    active_revision_id TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS knowledge_revisions (
    revision_id TEXT PRIMARY KEY,
    pack_id TEXT NOT NULL REFERENCES knowledge_packs(pack_id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    digest TEXT NOT NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS knowledge_documents (
    revision_id TEXT NOT NULL REFERENCES knowledge_revisions(revision_id) ON DELETE CASCADE,
    doc_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    -- An empty list means the document fits any role, type, look or tier.
    roles TEXT[] NOT NULL DEFAULT '{}',
    content_types TEXT[] NOT NULL DEFAULT '{}',
    visual_styles TEXT[] NOT NULL DEFAULT '{}',
    tiers TEXT[] NOT NULL DEFAULT '{}',
    search TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('english', title || ' ' || keywords), 'A')
        || setweight(to_tsvector('english', summary), 'B')
        || setweight(to_tsvector('english', body), 'D')
    ) STORED,
    PRIMARY KEY (revision_id, doc_id),
    CONSTRAINT knowledge_documents_kind_chk CHECK (kind IN ('core', 'guide'))
);
