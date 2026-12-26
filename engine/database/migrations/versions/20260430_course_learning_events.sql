-- Course Open Platform Phase 6: xAPI Lite learning events.

CREATE TABLE IF NOT EXISTS course_learning_events (
    event_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    launch_session_id TEXT NOT NULL DEFAULT '',
    subject_type TEXT NOT NULL DEFAULT '',
    subject_id TEXT NOT NULL DEFAULT '',
    actor_id TEXT NOT NULL DEFAULT '',
    verb TEXT NOT NULL DEFAULT '',
    object_type TEXT NOT NULL DEFAULT '',
    object_id TEXT NOT NULL DEFAULT '',
    score DOUBLE PRECISION,
    progress DOUBLE PRECISION,
    source_runtime TEXT NOT NULL DEFAULT '',
    trusted_source BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'active',
    occurred_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_course_learning_events_course
    ON course_learning_events(course_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_course_learning_events_subject
    ON course_learning_events(subject_type, subject_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_course_learning_events_launch
    ON course_learning_events(launch_session_id);

CREATE TABLE IF NOT EXISTS course_learning_progress (
    progress_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    subject_type TEXT NOT NULL DEFAULT '',
    subject_id TEXT NOT NULL DEFAULT '',
    progress DOUBLE PRECISION NOT NULL DEFAULT 0,
    score DOUBLE PRECISION,
    last_event_id TEXT NOT NULL DEFAULT '',
    last_verb TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    UNIQUE(course_id, subject_type, subject_id)
);
CREATE INDEX IF NOT EXISTS idx_course_learning_progress_course
    ON course_learning_progress(course_id, progress);
