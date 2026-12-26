-- Course Open Platform Phase 7: Provider Console onboarding.

CREATE TABLE IF NOT EXISTS provider_onboarding_requests (
    request_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    legal_name TEXT NOT NULL DEFAULT '',
    contact_email TEXT NOT NULL DEFAULT '',
    desired_profiles TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'submitted',
    notes TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_provider_onboarding_status
    ON provider_onboarding_requests(status, submitted_at);
CREATE INDEX IF NOT EXISTS idx_provider_onboarding_provider
    ON provider_onboarding_requests(provider_id);
