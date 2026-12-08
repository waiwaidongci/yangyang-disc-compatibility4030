-- Canonical content identity: identical probe records (regardless of line
-- order or upload name) share one checksum and therefore one batch id.
CREATE UNIQUE INDEX IF NOT EXISTS datasets_checksum_key ON datasets (checksum);
