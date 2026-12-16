-- Apply as the telemetry table owner before deploying to DML-only fleet roles.
-- Existing activity-only rows remain readable; no historical payload is invented.
ALTER TABLE mac_brainstem_events
    ADD COLUMN IF NOT EXISTS payload jsonb NOT NULL DEFAULT '{}'::jsonb;
