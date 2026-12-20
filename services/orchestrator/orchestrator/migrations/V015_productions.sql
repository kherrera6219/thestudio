-- V015: theStudio production records (build-out PR 1).
-- A production is one video (short, episode or feature). It holds a locked
-- brief and cost approval, an ordered shot plan (scenes -> shots), the media
-- assets made for it, and every generation attempt ("take") per shot.
-- Idempotent so both fresh and upgraded databases migrate cleanly.

CREATE TABLE IF NOT EXISTS productions (
    production_id TEXT PRIMARY KEY,
    project_id TEXT,
    mission_id TEXT,
    title TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'short',
    status TEXT NOT NULL DEFAULT 'draft',
    target_runtime_s DOUBLE PRECISION,
    brief_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    brief_locked_at TIMESTAMPTZ,
    cost_estimate_usd NUMERIC(12, 4),
    cost_cap_usd NUMERIC(12, 4),
    cost_actual_usd NUMERIC(12, 4) NOT NULL DEFAULT 0,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL DEFAULT 'operator',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT productions_tier_chk
        CHECK (tier IN ('short', 'episode', 'feature')),
    CONSTRAINT productions_status_chk
        CHECK (status IN (
            'draft', 'brief_locked', 'in_production', 'in_review', 'delivered', 'cancelled'
        )),
    CONSTRAINT productions_cost_nonneg_chk
        CHECK (
            (cost_estimate_usd IS NULL OR cost_estimate_usd >= 0)
            AND (cost_cap_usd IS NULL OR cost_cap_usd >= 0)
            AND cost_actual_usd >= 0
        )
);

CREATE INDEX IF NOT EXISTS idx_productions_status_updated
ON productions (status, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_productions_project
ON productions (project_id, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_productions_mission
ON productions (mission_id);

CREATE TABLE IF NOT EXISTS production_scenes (
    scene_id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(production_id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    title TEXT NOT NULL,
    summary TEXT,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT production_scenes_order_uq UNIQUE (production_id, ordinal)
);

CREATE TABLE IF NOT EXISTS production_shots (
    shot_id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(production_id) ON DELETE CASCADE,
    scene_id TEXT NOT NULL REFERENCES production_scenes(scene_id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    description TEXT NOT NULL,
    duration_s DOUBLE PRECISION NOT NULL,
    style TEXT NOT NULL DEFAULT 'stylized',
    location TEXT,
    camera TEXT,
    dialogue TEXT,
    characters_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'planned',
    selected_take_id TEXT,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT production_shots_order_uq UNIQUE (scene_id, ordinal),
    CONSTRAINT production_shots_duration_chk CHECK (duration_s > 0),
    CONSTRAINT production_shots_status_chk
        CHECK (status IN ('planned', 'generating', 'generated', 'approved', 'rejected'))
);

CREATE INDEX IF NOT EXISTS idx_production_shots_production
ON production_shots (production_id, scene_id, ordinal);

CREATE TABLE IF NOT EXISTS production_assets (
    asset_id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(production_id) ON DELETE CASCADE,
    shot_id TEXT REFERENCES production_shots(shot_id) ON DELETE SET NULL,
    kind TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'clip',
    uri TEXT NOT NULL,
    content_digest TEXT,
    mime_type TEXT,
    duration_s DOUBLE PRECISION,
    width INTEGER,
    height INTEGER,
    provider TEXT,
    model TEXT,
    cost_usd NUMERIC(12, 4) NOT NULL DEFAULT 0,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT production_assets_kind_chk
        CHECK (kind IN ('image', 'video', 'voice', 'music', 'sfx', 'caption', 'master')),
    CONSTRAINT production_assets_cost_chk CHECK (cost_usd >= 0)
);

CREATE INDEX IF NOT EXISTS idx_production_assets_production
ON production_assets (production_id, kind, created_at DESC);

CREATE TABLE IF NOT EXISTS production_takes (
    take_id TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(production_id) ON DELETE CASCADE,
    shot_id TEXT NOT NULL REFERENCES production_shots(shot_id) ON DELETE CASCADE,
    take_number INTEGER NOT NULL,
    asset_id TEXT REFERENCES production_assets(asset_id) ON DELETE SET NULL,
    provider TEXT,
    model TEXT,
    prompt TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    score DOUBLE PRECISION,
    review_notes TEXT,
    cost_usd NUMERIC(12, 4) NOT NULL DEFAULT 0,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT production_takes_number_uq UNIQUE (shot_id, take_number),
    CONSTRAINT production_takes_status_chk
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'rejected', 'selected')),
    CONSTRAINT production_takes_cost_chk CHECK (cost_usd >= 0)
);

CREATE INDEX IF NOT EXISTS idx_production_takes_shot
ON production_takes (shot_id, take_number);
