-- Course Open Platform Phase 8: Provider Console role and menu isolation.

CREATE TABLE IF NOT EXISTS provider_console_users (
    console_user_id TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL DEFAULT '',
    provider_id TEXT NOT NULL REFERENCES course_providers(provider_id),
    role TEXT NOT NULL DEFAULT 'viewer',
    status TEXT NOT NULL DEFAULT 'active',
    menu_items TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    UNIQUE(actor_id, provider_id)
);
CREATE INDEX IF NOT EXISTS idx_provider_console_users_actor
    ON provider_console_users(actor_id, status);
CREATE INDEX IF NOT EXISTS idx_provider_console_users_provider
    ON provider_console_users(provider_id, role);
