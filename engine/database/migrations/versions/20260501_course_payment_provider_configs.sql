-- Course Open Platform Phase 19: payment provider config center and channel routing.

CREATE TABLE IF NOT EXISTS course_payment_provider_configs (
    config_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    adapter_id TEXT NOT NULL DEFAULT '',
    channel_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    priority INTEGER NOT NULL DEFAULT 100,
    secret_version TEXT NOT NULL DEFAULT 'v1',
    secret_current TEXT NOT NULL DEFAULT '',
    secret_previous TEXT NOT NULL DEFAULT '',
    rotation_started_at TEXT NOT NULL DEFAULT '',
    rotation_expires_at TEXT NOT NULL DEFAULT '',
    signature_algorithm TEXT NOT NULL DEFAULT 'sha256_canonical_plus_secret',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_course_payment_provider_configs_provider_adapter
    ON course_payment_provider_configs(provider_id, adapter_id);

CREATE INDEX IF NOT EXISTS idx_course_payment_provider_configs_route
    ON course_payment_provider_configs(provider_id, status, priority);
