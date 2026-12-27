-- V022: which work is running, in the database instead of one process's memory.
-- A job is held by a lease that its process renews; a job whose lease ran out belongs to
-- a process that is gone, and is closed as interrupted. job_id and token are the fence: a
-- process that lost its job starts no more paid work. Deleting a production deletes its
-- job history (the spend record outlives it, see V020). Idempotent.

CREATE TABLE IF NOT EXISTS studio_jobs (
    job_id TEXT PRIMARY KEY,
    -- Empty for work on the whole studio: a backup or a restore.
    production_id TEXT REFERENCES productions(production_id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    owner TEXT NOT NULL,
    token BIGSERIAL NOT NULL,
    lease_until TIMESTAMPTZ,
    stop_requested_at TIMESTAMPTZ,
    step TEXT,
    roles_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- What was asked for, never with keys.
    request_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    result_json JSONB,
    error TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    finished_at TIMESTAMPTZ,
    CONSTRAINT studio_jobs_status_chk
        CHECK (status IN ('running', 'finished', 'failed', 'interrupted', 'stopped')),
    CONSTRAINT studio_jobs_lease_chk
        CHECK (status <> 'running' OR lease_until IS NOT NULL)
);

-- One running job per production, and one backup or restore at a time.
CREATE UNIQUE INDEX IF NOT EXISTS studio_jobs_one_per_production_idx
    ON studio_jobs (production_id) WHERE status = 'running' AND production_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS studio_jobs_one_maintenance_idx
    ON studio_jobs ((TRUE)) WHERE status = 'running' AND production_id IS NULL;
CREATE INDEX IF NOT EXISTS studio_jobs_production_idx
    ON studio_jobs (production_id, started_at DESC);

-- Which job a reservation was made by. submission_tracked: this version promises to fill
-- submitted_at before anything is sent, so an empty submitted_at proves nothing was.
-- Older rows, and writing and review calls, make no such promise.
ALTER TABLE studio_spend_reservations ADD COLUMN IF NOT EXISTS job_id TEXT;
ALTER TABLE studio_spend_reservations
    ADD COLUMN IF NOT EXISTS submission_tracked BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS studio_spend_open_job_idx
    ON studio_spend_reservations (job_id) WHERE status = 'reserved';
