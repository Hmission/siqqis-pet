-- Course Open Platform Phase 10: provider course asset intake and review queue.

CREATE TABLE IF NOT EXISTS course_asset_manifests (
    asset_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    version_id TEXT NOT NULL REFERENCES course_versions(version_id),
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    asset_type TEXT NOT NULL DEFAULT 'lesson_manifest',
    uri TEXT NOT NULL DEFAULT '',
    checksum TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending_review',
    asset_metadata TEXT NOT NULL DEFAULT '{}',
    submitted_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_course_asset_manifests_course
    ON course_asset_manifests(course_id, status);
CREATE INDEX IF NOT EXISTS idx_course_asset_manifests_provider
    ON course_asset_manifests(provider_id, status);
CREATE INDEX IF NOT EXISTS idx_course_asset_manifests_version
    ON course_asset_manifests(version_id, status);
