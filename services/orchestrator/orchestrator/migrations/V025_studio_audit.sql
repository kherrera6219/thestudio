-- V025: the activity log. One row for each decision about money, films, keys and backups,
-- written in the same transaction as the decision (storage_audit.py).
-- Each hash covers the row and the hash before it; studio_audit_head holds the newest one,
-- sealed with a secret that is not in the database. production_id has no foreign key: the
-- log outlives the production. Rows are only ever added. ENABLE ALWAYS also stops a session
-- that switched ordinary triggers off (a restore does). An owner of the tables can still
-- drop the triggers; the seal is what shows that. Idempotent.

CREATE TABLE IF NOT EXISTS studio_audit (
    seq BIGINT PRIMARY KEY,
    at TIMESTAMPTZ NOT NULL,
    actor TEXT NOT NULL,
    key_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    production_id TEXT,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS studio_audit_production_idx ON studio_audit (production_id, seq DESC);
CREATE INDEX IF NOT EXISTS studio_audit_action_idx ON studio_audit (action, seq DESC);

CREATE TABLE IF NOT EXISTS studio_audit_head (
    only_row BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (only_row),
    seq BIGINT NOT NULL,
    hash TEXT NOT NULL,
    -- Which secret the seal was made with, as its public name.
    seal_id TEXT NOT NULL,
    seal TEXT NOT NULL
);

CREATE OR REPLACE FUNCTION studio_audit_refuse() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the activity log only grows: % on % is refused', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'insufficient_privilege';
END $$;

CREATE OR REPLACE FUNCTION studio_audit_head_forward() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.seq <= OLD.seq THEN
        RAISE EXCEPTION 'the activity log only grows: its end cannot move back'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS studio_audit_append_only ON studio_audit;
CREATE TRIGGER studio_audit_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON studio_audit
    FOR EACH STATEMENT EXECUTE FUNCTION studio_audit_refuse();
ALTER TABLE studio_audit ENABLE ALWAYS TRIGGER studio_audit_append_only;

DROP TRIGGER IF EXISTS studio_audit_head_stays ON studio_audit_head;
CREATE TRIGGER studio_audit_head_stays
    BEFORE DELETE OR TRUNCATE ON studio_audit_head
    FOR EACH STATEMENT EXECUTE FUNCTION studio_audit_refuse();
ALTER TABLE studio_audit_head ENABLE ALWAYS TRIGGER studio_audit_head_stays;

DROP TRIGGER IF EXISTS studio_audit_head_forward ON studio_audit_head;
CREATE TRIGGER studio_audit_head_forward
    BEFORE UPDATE ON studio_audit_head
    FOR EACH ROW EXECUTE FUNCTION studio_audit_head_forward();
ALTER TABLE studio_audit_head ENABLE ALWAYS TRIGGER studio_audit_head_forward;
