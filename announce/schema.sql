-- announce-service schema (database: solar)
-- Idempotent initialization

CREATE TABLE IF NOT EXISTS announce_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_announced_at TIMESTAMPTZ,
    last_power_w INTEGER,
    last_announcement_text TEXT
);

INSERT INTO announce_state (id)
VALUES (1)
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS announce_log (
    id BIGSERIAL PRIMARY KEY,
    announced_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    local_time_text TEXT,
    power_w INTEGER,
    power_delta_w INTEGER,
    inverters_online INTEGER,
    inverters_total INTEGER,
    energy_today_kwh NUMERIC(12, 3),
    tone TEXT,
    generated_text TEXT NOT NULL,
    llm_model TEXT,
    speech_published BOOLEAN NOT NULL DEFAULT false,
    error TEXT
);

CREATE INDEX IF NOT EXISTS idx_announce_log_announced_at
    ON announce_log (announced_at DESC);