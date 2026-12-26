-- Course Open Platform persistent data domain.
-- Phase 3: Provider/Course/Package/Version/Review/Entitlement on PostgreSQL.

CREATE TABLE IF NOT EXISTS course_providers (
    provider_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    legal_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    compliance_level TEXT NOT NULL DEFAULT 'normal',
    vertical_profiles TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE TABLE IF NOT EXISTS course_catalog (
    course_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    title TEXT NOT NULL DEFAULT '',
    vertical_profile TEXT NOT NULL DEFAULT '',
    age_band TEXT NOT NULL DEFAULT '',
    runtime TEXT NOT NULL DEFAULT '',
    review_status TEXT NOT NULL DEFAULT 'draft',
    entitlement_scope TEXT NOT NULL DEFAULT 'course',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_course_catalog_provider ON course_catalog(provider_id);
CREATE INDEX IF NOT EXISTS idx_course_catalog_vertical ON course_catalog(vertical_profile);
CREATE INDEX IF NOT EXISTS idx_course_catalog_review_status ON course_catalog(review_status);

CREATE TABLE IF NOT EXISTS course_packages (
    package_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    course_ids TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE TABLE IF NOT EXISTS course_versions (
    version_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    version_no INTEGER NOT NULL DEFAULT 1,
    submitted_by TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitted',
    change_summary TEXT NOT NULL DEFAULT '',
    asset_refs TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    UNIQUE (course_id, version_no)
);
CREATE INDEX IF NOT EXISTS idx_course_versions_course ON course_versions(course_id, version_no);
CREATE INDEX IF NOT EXISTS idx_course_versions_status ON course_versions(status);

CREATE TABLE IF NOT EXISTS course_review_records (
    review_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    version_id TEXT NOT NULL REFERENCES course_versions(version_id),
    reviewer_id TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_course_review_records_course ON course_review_records(course_id, created_at);
CREATE INDEX IF NOT EXISTS idx_course_review_records_version ON course_review_records(version_id);

CREATE TABLE IF NOT EXISTS course_entitlements (
    entitlement_id TEXT PRIMARY KEY,
    subject_type TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'platform_grant',
    valid_from TEXT NOT NULL DEFAULT '',
    valid_until TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_course_entitlements_subject
    ON course_entitlements(subject_type, subject_id, status);
CREATE INDEX IF NOT EXISTS idx_course_entitlements_target
    ON course_entitlements(target_type, target_id, status);
