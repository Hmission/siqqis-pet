-- Course Open Platform Phase 4: publication and access gate.

ALTER TABLE course_catalog
    ADD COLUMN IF NOT EXISTS published_version_id TEXT DEFAULT '';

ALTER TABLE course_catalog
    ADD COLUMN IF NOT EXISTS published_at TEXT DEFAULT '';

ALTER TABLE course_catalog
    ADD COLUMN IF NOT EXISTS published_by TEXT DEFAULT '';

CREATE TABLE IF NOT EXISTS course_publication_events (
    event_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    version_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT 'published',
    actor_id TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_course_publication_events_course
    ON course_publication_events(course_id, created_at);
CREATE INDEX IF NOT EXISTS idx_course_publication_events_version
    ON course_publication_events(version_id);
