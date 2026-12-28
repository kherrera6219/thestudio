-- V028: a request that is sent twice is carried out once (idempotency.py).
-- One row for each Idempotency-Key, per caller and operation: the fingerprint of what was
-- asked, and the answer, kept for 24 hours. While the first request runs its process renews a
-- short lease; token is the fence for one that lost it. spent says that a paid call may have
-- gone out, so nobody carries the request out again by itself. A restore leaves this table
-- alone: what was asked and paid today are facts about now. Idempotent.

CREATE TABLE IF NOT EXISTS studio_idempotency (
    -- A hash of the caller, the operation and the key.
    request_id TEXT PRIMARY KEY,
    operation TEXT NOT NULL,
    actor TEXT NOT NULL,
    production_id TEXT,
    fingerprint TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    token BIGSERIAL NOT NULL,
    lease_until TIMESTAMPTZ,
    spent BOOLEAN NOT NULL DEFAULT FALSE,
    http_status INTEGER,
    -- Empty when it was too long to keep, or its production was deleted for good.
    answer TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT studio_idempotency_status_chk CHECK (status IN ('running', 'done')),
    CONSTRAINT studio_idempotency_done_chk CHECK (status <> 'done' OR http_status IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_studio_idempotency_created ON studio_idempotency (created_at);
CREATE INDEX IF NOT EXISTS idx_studio_idempotency_production
ON studio_idempotency (production_id) WHERE production_id IS NOT NULL;
