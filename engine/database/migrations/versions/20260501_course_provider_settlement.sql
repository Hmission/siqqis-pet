-- Course Open Platform Phase 16: provider commerce and settlement events.

ALTER TABLE course_entitlements
    ADD COLUMN IF NOT EXISTS source_ref TEXT NOT NULL DEFAULT '';

ALTER TABLE course_entitlements
    ADD COLUMN IF NOT EXISTS source_status TEXT NOT NULL DEFAULT '';

ALTER TABLE course_entitlements
    ADD COLUMN IF NOT EXISTS provider_id TEXT NOT NULL DEFAULT '';

ALTER TABLE course_entitlements
    ADD COLUMN IF NOT EXISTS amount_cents INTEGER NOT NULL DEFAULT 0;

ALTER TABLE course_entitlements
    ADD COLUMN IF NOT EXISTS currency TEXT NOT NULL DEFAULT 'CNY';

CREATE TABLE IF NOT EXISTS course_provider_settlement_events (
    settlement_event_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    entitlement_id TEXT NOT NULL DEFAULT '',
    subject_type TEXT NOT NULL DEFAULT '',
    subject_id TEXT NOT NULL DEFAULT '',
    event_type TEXT NOT NULL DEFAULT '',
    order_id TEXT NOT NULL DEFAULT '',
    payment_id TEXT NOT NULL DEFAULT '',
    amount_cents INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'CNY',
    status TEXT NOT NULL DEFAULT 'pending_settlement',
    source_ref TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_course_provider_settlement_provider
    ON course_provider_settlement_events(provider_id, status, created_at);

CREATE INDEX IF NOT EXISTS idx_course_provider_settlement_order
    ON course_provider_settlement_events(order_id, event_type);
