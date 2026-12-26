-- V030: the indexes a large library needs. Without them the status sheet of a film looked
-- through every file of the studio once for each shot, and replacing or deleting a shot, a take
-- or a file did the same through the links between the tables. Idempotent.

CREATE INDEX IF NOT EXISTS idx_production_assets_shot
    ON production_assets (shot_id, kind, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_production_takes_production
    ON production_takes (production_id);
CREATE INDEX IF NOT EXISTS idx_production_takes_asset
    ON production_takes (asset_id);
