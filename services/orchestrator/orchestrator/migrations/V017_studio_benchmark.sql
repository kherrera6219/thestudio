-- V017: theStudio benchmark runs (build-out PR 8).
-- The fixed test briefs are written and scored on every change, so model and
-- prompt swaps can be compared run to run. Idempotent.

CREATE TABLE IF NOT EXISTS studio_benchmark_runs (
    run_id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    average_score NUMERIC(6, 2),
    results_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    models_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS studio_benchmark_created_idx
    ON studio_benchmark_runs (created_at DESC);
