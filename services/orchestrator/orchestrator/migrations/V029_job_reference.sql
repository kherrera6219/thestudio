-- V029: a job remembers the reference number of the request that started it, so that every log
-- line it writes, also after a restart of the studio, carries the same number as the request.
-- Older jobs have none. Idempotent.

ALTER TABLE studio_jobs ADD COLUMN IF NOT EXISTS request_id TEXT;
