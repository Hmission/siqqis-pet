-- Course Open Platform Phase 15: runtime statement ingest metadata.

ALTER TABLE course_learning_events
    ADD COLUMN IF NOT EXISTS standard_protocol TEXT NOT NULL DEFAULT '';

ALTER TABLE course_learning_events
    ADD COLUMN IF NOT EXISTS statement_id TEXT NOT NULL DEFAULT '';

ALTER TABLE course_learning_events
    ADD COLUMN IF NOT EXISTS raw_statement_hash TEXT NOT NULL DEFAULT '';

ALTER TABLE course_learning_events
    ADD COLUMN IF NOT EXISTS ingest_status TEXT NOT NULL DEFAULT '';

ALTER TABLE course_learning_events
    ADD COLUMN IF NOT EXISTS ingest_notes TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_course_learning_events_statement
    ON course_learning_events(course_id, statement_id);
