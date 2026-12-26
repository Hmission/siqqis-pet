-- Course Open Platform Phase 21: settlement payout receipts and batch status sync.

ALTER TABLE course_provider_settlement_batches
    ADD COLUMN IF NOT EXISTS payout_status TEXT NOT NULL DEFAULT '';

ALTER TABLE course_provider_settlement_batches
    ADD COLUMN IF NOT EXISTS payout_ref TEXT NOT NULL DEFAULT '';

ALTER TABLE course_provider_settlement_batches
    ADD COLUMN IF NOT EXISTS payout_failure_reason TEXT NOT NULL DEFAULT '';

ALTER TABLE course_provider_settlement_batches
    ADD COLUMN IF NOT EXISTS payout_retry_advisory TEXT NOT NULL DEFAULT '';

ALTER TABLE course_provider_settlement_batches
    ADD COLUMN IF NOT EXISTS paid_at TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS course_settlement_payout_receipts (
    receipt_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    batch_id TEXT NOT NULL REFERENCES course_provider_settlement_batches(batch_id),
    payout_event_id TEXT NOT NULL DEFAULT '',
    payout_status TEXT NOT NULL DEFAULT '',
    payout_ref TEXT NOT NULL DEFAULT '',
    amount_cents INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'CNY',
    failure_reason TEXT NOT NULL DEFAULT '',
    retry_advisory TEXT NOT NULL DEFAULT '',
    raw_payload_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_course_settlement_payout_receipts_event
    ON course_settlement_payout_receipts(provider_id, payout_event_id);

CREATE INDEX IF NOT EXISTS idx_course_settlement_payout_receipts_batch
    ON course_settlement_payout_receipts(provider_id, batch_id, created_at);
