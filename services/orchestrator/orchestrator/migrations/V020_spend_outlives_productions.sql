-- V020: the spend record outlives the production it was for.
-- Deleting a production used to delete its reservations, and with them money that had
-- been spent this month. The row now stays with production_id empty; production_ref and
-- production_title say who the spend was for. Idempotent.

ALTER TABLE studio_spend_reservations ADD COLUMN IF NOT EXISTS production_ref TEXT;
ALTER TABLE studio_spend_reservations ADD COLUMN IF NOT EXISTS production_title TEXT;

UPDATE studio_spend_reservations r
SET production_ref = r.production_id,
    production_title = (
        SELECT p.title FROM productions p WHERE p.production_id = r.production_id
    )
WHERE r.production_ref IS NULL AND r.production_id IS NOT NULL;

-- The old key was not checked while a backup was being restored, so make sure it holds.
UPDATE studio_spend_reservations r
SET production_id = NULL
WHERE r.production_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM productions p WHERE p.production_id = r.production_id);

ALTER TABLE studio_spend_reservations
    DROP CONSTRAINT IF EXISTS studio_spend_reservations_production_id_fkey;
ALTER TABLE studio_spend_reservations
    ADD CONSTRAINT studio_spend_reservations_production_id_fkey
    FOREIGN KEY (production_id) REFERENCES productions(production_id) ON DELETE SET NULL;

CREATE OR REPLACE FUNCTION studio_spend_name_production() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.production_id IS NOT NULL AND NEW.production_ref IS NULL THEN
        NEW.production_ref := NEW.production_id;
        SELECT title INTO NEW.production_title
        FROM productions WHERE production_id = NEW.production_id;
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS studio_spend_name_production ON studio_spend_reservations;
CREATE TRIGGER studio_spend_name_production
    BEFORE INSERT ON studio_spend_reservations
    FOR EACH ROW EXECUTE FUNCTION studio_spend_name_production();

-- A production can be renamed after the spending; keep the name it had last.
CREATE OR REPLACE FUNCTION studio_spend_keep_title() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE studio_spend_reservations
    SET production_title = OLD.title
    WHERE production_id = OLD.production_id;
    RETURN OLD;
END $$;

DROP TRIGGER IF EXISTS studio_spend_keep_title ON productions;
CREATE TRIGGER studio_spend_keep_title
    BEFORE DELETE ON productions
    FOR EACH ROW EXECUTE FUNCTION studio_spend_keep_title();
