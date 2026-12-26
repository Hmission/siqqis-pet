-- Course Open Platform Phase 22: settlement invoice and tax profile archive.

CREATE TABLE IF NOT EXISTS course_provider_tax_profiles (
    tax_profile_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    invoice_title TEXT NOT NULL DEFAULT '',
    tax_id TEXT NOT NULL DEFAULT '',
    bank_name TEXT NOT NULL DEFAULT '',
    bank_account TEXT NOT NULL DEFAULT '',
    registered_address TEXT NOT NULL DEFAULT '',
    contact_phone TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitted',
    submitted_by TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    review_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_course_provider_tax_profiles_provider
    ON course_provider_tax_profiles(provider_id, status, updated_at);

CREATE TABLE IF NOT EXISTS course_settlement_invoice_requests (
    invoice_request_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    batch_id TEXT NOT NULL REFERENCES course_provider_settlement_batches(batch_id),
    tax_profile_id TEXT NOT NULL REFERENCES course_provider_tax_profiles(tax_profile_id),
    invoice_type TEXT NOT NULL DEFAULT 'general_vat',
    amount_cents INTEGER NOT NULL DEFAULT 0,
    currency TEXT NOT NULL DEFAULT 'CNY',
    status TEXT NOT NULL DEFAULT 'submitted',
    requested_by TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    review_notes TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_course_settlement_invoice_requests_provider
    ON course_settlement_invoice_requests(provider_id, status, created_at);

CREATE INDEX IF NOT EXISTS idx_course_settlement_invoice_requests_batch
    ON course_settlement_invoice_requests(provider_id, batch_id, created_at);

CREATE TABLE IF NOT EXISTS course_settlement_invoice_attachments (
    attachment_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    invoice_request_id TEXT NOT NULL REFERENCES course_settlement_invoice_requests(invoice_request_id),
    attachment_type TEXT NOT NULL DEFAULT '',
    uri TEXT NOT NULL DEFAULT '',
    checksum TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    raw_payload_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_course_settlement_invoice_attachments_request
    ON course_settlement_invoice_attachments(provider_id, invoice_request_id, created_at);
