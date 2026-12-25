-- V019: writing and review calls count toward the spending caps.
-- Work outside any production (the benchmark) still counts toward the monthly
-- cap, so a reservation may have no production. Idempotent.

ALTER TABLE studio_spend_reservations ALTER COLUMN production_id DROP NOT NULL;
