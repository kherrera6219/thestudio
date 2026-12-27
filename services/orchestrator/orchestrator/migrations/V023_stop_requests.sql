-- V023: what a person asked when they pressed Stop (stop_requested_at is from V022).
-- stop_now: do not even wait for what was already sent. stop_open_orders: the media orders
-- that were still at a provider when Stop was pressed last. Idempotent.

ALTER TABLE studio_jobs ADD COLUMN IF NOT EXISTS stop_now BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE studio_jobs ADD COLUMN IF NOT EXISTS stop_requested_by TEXT;
ALTER TABLE studio_jobs ADD COLUMN IF NOT EXISTS stop_open_orders INTEGER;
