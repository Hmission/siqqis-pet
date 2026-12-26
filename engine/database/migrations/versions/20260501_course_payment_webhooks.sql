-- Course Open Platform Phase 18: payment webhook receipts and idempotency.

CREATE TABLE IF NOT EXISTS course_payment_webhook_receipts (
    receipt_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    adapter_id TEXT NOT NULL DEFAULT '',
    webhook_event_id TEXT NOT NULL DEFAULT '',
    event_type TEXT NOT NULL DEFAULT '',
    course_id TEXT NOT NULL DEFAULT '',
    subject_type TEXT NOT NULL DEFAULT '',
    subject_id TEXT NOT NULL DEFAULT '',
    order_id TEXT NOT NULL DEFAULT '',
    payment_id TEXT NOT NULL DEFAULT '',
    amount_cents INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'CNY',
    signature_status TEXT NOT NULL DEFAULT '',
    processing_status TEXT NOT NULL DEFAULT '',
    failure_reason TEXT NOT NULL DEFAULT '',
    raw_payload_hash TEXT NOT NULL DEFAULT '',
    commerce_event_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_course_payment_webhook_receipts_event
    ON course_payment_webhook_receipts(provider_id, webhook_event_id);

CREATE TABLE IF NOT EXISTS course_payment_webhook_idempotency (
    idempotency_key TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL DEFAULT '',
    webhook_event_id TEXT NOT NULL DEFAULT '',
    receipt_id TEXT NOT NULL DEFAULT '',
    processing_status TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
