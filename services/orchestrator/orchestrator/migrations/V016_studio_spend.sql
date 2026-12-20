-- V016: theStudio spend reservations (build-out PR 6).
-- Every generation job reserves its expected cost before it starts and settles
-- with the actual cost after. Open reservations count against the production's
-- cap and against the studio-wide monthly cap, so parallel jobs cannot
-- overspend either. Idempotent so both fresh and upgraded databases migrate.

CREATE TABLE IF NOT EXISTS studio_spend_reservations (
    reservation_id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(production_id) ON DELETE CASCADE,
    purpose TEXT NOT NULL DEFAULT 'generation',
    amount_usd NUMERIC(12, 4) NOT NULL,
    actual_usd NUMERIC(12, 4),
    status TEXT NOT NULL DEFAULT 'reserved',
    period TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    settled_at TIMESTAMPTZ,
    CONSTRAINT studio_spend_status_chk
        CHECK (status IN ('reserved', 'settled', 'released')),
    CONSTRAINT studio_spend_amount_nonneg_chk
        CHECK (amount_usd >= 0 AND (actual_usd IS NULL OR actual_usd >= 0))
);

CREATE INDEX IF NOT EXISTS studio_spend_production_idx
    ON studio_spend_reservations (production_id, status);
CREATE INDEX IF NOT EXISTS studio_spend_period_idx
    ON studio_spend_reservations (period, status);
