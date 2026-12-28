-- V027: the studio's own upkeep (studio_maintenance.py). One row for each task: when it last
-- ran and worked, what went wrong, and when it may run again. A process takes a task by moving
-- next_try_at, so two of them never run the same one. enabled and options_json hold what a
-- person chose. A restore leaves this table alone: when the last backup was made, and whether
-- media may be deleted, are facts about now. No row means never run, with default choices.
-- Idempotent.

CREATE TABLE IF NOT EXISTS studio_upkeep (
    task TEXT PRIMARY KEY,
    enabled BOOLEAN,
    options_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    last_started_at TIMESTAMPTZ,
    last_ok_at TIMESTAMPTZ,
    last_error TEXT,
    failed_at TIMESTAMPTZ,
    failures INTEGER NOT NULL DEFAULT 0,
    next_try_at TIMESTAMPTZ,
    result_json JSONB
);
