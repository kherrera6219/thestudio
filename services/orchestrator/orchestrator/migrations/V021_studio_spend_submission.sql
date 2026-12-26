-- V021: when a paid generation job was sent, to whom, and the provider's id for it.
-- submitted_at is committed just before the billable request goes out, so a job
-- that is cancelled or lost after that counts as spent. Empty on rows from
-- before this version, on writing and review calls, and on jobs never sent.
-- Idempotent.

ALTER TABLE studio_spend_reservations ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMPTZ;
ALTER TABLE studio_spend_reservations ADD COLUMN IF NOT EXISTS provider TEXT;
ALTER TABLE studio_spend_reservations ADD COLUMN IF NOT EXISTS provider_job_id TEXT;
