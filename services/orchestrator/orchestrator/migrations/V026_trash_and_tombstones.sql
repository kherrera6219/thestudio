-- V026: the trash, and what is left of a production that was deleted for good.
-- deleted_at: in the trash since then; studio_deletion.py removes it for good later.
-- studio_deleted_productions holds one small row per removed production: the id never comes
-- back (a restored backup removes it again), and a removal that broke off is finished later.
-- Idempotent.

ALTER TABLE productions ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE productions ADD COLUMN IF NOT EXISTS deleted_by TEXT;

CREATE INDEX IF NOT EXISTS idx_productions_recent
ON productions (updated_at DESC, production_id DESC);
CREATE INDEX IF NOT EXISTS idx_productions_trash
ON productions (deleted_at DESC, production_id DESC) WHERE deleted_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_production_assets_uri ON production_assets (uri);

CREATE TABLE IF NOT EXISTS studio_deleted_productions (
    production_id TEXT PRIMARY KEY,
    deleted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    -- Empty while there may be files to delete.
    files_done_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_studio_deleted_open
ON studio_deleted_productions (deleted_at) WHERE files_done_at IS NULL;
