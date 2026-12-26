-- Course Open Platform Phase 19: payment webhook signature version audit field.

ALTER TABLE course_payment_webhook_receipts
    ADD COLUMN IF NOT EXISTS signature_version TEXT NOT NULL DEFAULT '';
