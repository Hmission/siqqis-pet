-- Course Open Platform Phase 17: provider settlement batch review and invoice export.

ALTER TABLE course_provider_settlement_events
    ADD COLUMN IF NOT EXISTS settlement_batch_id TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS course_provider_settlement_batches (
    batch_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    event_ids TEXT NOT NULL DEFAULT '[]',
    event_count INTEGER NOT NULL DEFAULT 0,
    gross_amount_cents INTEGER NOT NULL DEFAULT 0,
    refund_amount_cents INTEGER NOT NULL DEFAULT 0,
    net_amount_cents INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'CNY',
    status TEXT NOT NULL DEFAULT 'pending_review',
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    review_notes TEXT NOT NULL DEFAULT '',
    export_format TEXT NOT NULL DEFAULT '',
    export_payload_hash TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_course_provider_settlement_batches_provider
    ON course_provider_settlement_batches(provider_id, status, created_at);
