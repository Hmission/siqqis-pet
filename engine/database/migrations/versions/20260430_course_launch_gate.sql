-- Course Open Platform Phase 5: runtime launch gate.

CREATE TABLE IF NOT EXISTS developer_apps (
    app_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    display_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    auth_type TEXT NOT NULL DEFAULT 'mock_lti_1_3',
    launch_base_url TEXT NOT NULL DEFAULT '',
    scopes TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_developer_apps_provider
    ON developer_apps(provider_id, status);

CREATE TABLE IF NOT EXISTS course_runtime_configs (
    runtime_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    app_id TEXT NOT NULL REFERENCES developer_apps(app_id),
    runtime_type TEXT NOT NULL DEFAULT 'native_onetake_lesson',
    launch_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    config TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_course_runtime_configs_course
    ON course_runtime_configs(course_id, status);

CREATE TABLE IF NOT EXISTS course_launch_events (
    launch_event_id TEXT PRIMARY KEY,
    course_id TEXT NOT NULL REFERENCES course_catalog(course_id),
    runtime_id TEXT NOT NULL DEFAULT '',
    subject_type TEXT NOT NULL DEFAULT '',
    subject_id TEXT NOT NULL DEFAULT '',
    actor_id TEXT NOT NULL DEFAULT '',
    allowed BOOLEAN NOT NULL DEFAULT FALSE,
    reason TEXT NOT NULL DEFAULT '',
    launch_session_id TEXT NOT NULL DEFAULT '',
    launch_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_course_launch_events_course
    ON course_launch_events(course_id, created_at);
CREATE INDEX IF NOT EXISTS idx_course_launch_events_subject
    ON course_launch_events(subject_type, subject_id, created_at);
