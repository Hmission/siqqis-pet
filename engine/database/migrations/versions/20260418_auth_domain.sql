-- Auth domain + multi-tenant tables (OneTakeMVP)
-- Apply: psql "$DATABASE_URL" -f database/migrations/versions/20260418_auth_domain.sql
-- Idempotent: IF NOT EXISTS

CREATE EXTENSION IF NOT EXISTS citext;

-- ── Auth: tenants & users ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS auth_tenants (
    tenant_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL DEFAULT '',
    plan TEXT DEFAULT 'standard',
    status TEXT NOT NULL DEFAULT 'active',
    license_key_hash TEXT,
    owner_user_id TEXT,
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_auth_tenants_owner ON auth_tenants(owner_user_id);
CREATE INDEX IF NOT EXISTS idx_auth_tenants_status ON auth_tenants(status);

CREATE TABLE IF NOT EXISTS auth_users (
    user_id TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    email CITEXT NOT NULL UNIQUE,
    email_verified_at TEXT,
    phone TEXT,
    password_hash TEXT NOT NULL,
    password_algo TEXT NOT NULL DEFAULT 'sha256',
    password_updated_at TEXT,
    display_name TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    hardware_fingerprint TEXT,
    license_key_hash TEXT,
    license_bound_at TEXT,
    license_status TEXT DEFAULT 'unbound',
    platform_role TEXT DEFAULT 'user',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_auth_users_username ON auth_users(username);
CREATE INDEX IF NOT EXISTS idx_auth_users_status ON auth_users(status);

CREATE TABLE IF NOT EXISTS auth_memberships (
    tenant_id TEXT NOT NULL REFERENCES auth_tenants(tenant_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES auth_users(user_id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'user',
    projects_json TEXT DEFAULT '[]',
    joined_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    invited_by TEXT,
    PRIMARY KEY (tenant_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_auth_memberships_user ON auth_memberships(user_id);

CREATE TABLE IF NOT EXISTS auth_role_defs (
    name TEXT PRIMARY KEY,
    permissions_json TEXT NOT NULL DEFAULT '{}',
    scope TEXT NOT NULL DEFAULT 'tenant'
);

CREATE UNLOGGED TABLE IF NOT EXISTS auth_sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES auth_users(user_id) ON DELETE CASCADE,
    active_tenant_id TEXT REFERENCES auth_tenants(tenant_id) ON DELETE SET NULL,
    issued_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    expires_at TEXT NOT NULL,
    ip TEXT,
    user_agent TEXT,
    device_id TEXT,
    auth_source TEXT,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_user ON auth_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires ON auth_sessions(expires_at);

CREATE TABLE IF NOT EXISTS auth_refresh_tokens (
    token_hash TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    user_id TEXT NOT NULL REFERENCES auth_users(user_id) ON DELETE CASCADE,
    issued_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    expires_at TEXT NOT NULL,
    rotated_to TEXT,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_auth_refresh_session ON auth_refresh_tokens(session_id);

CREATE TABLE IF NOT EXISTS auth_mfa_factors (
    factor_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES auth_users(user_id) ON DELETE CASCADE,
    factor_type TEXT NOT NULL,
    secret_enc TEXT,
    verified_at TEXT,
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_auth_mfa_user ON auth_mfa_factors(user_id);

CREATE TABLE IF NOT EXISTS auth_invitations (
    invite_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES auth_tenants(tenant_id) ON DELETE CASCADE,
    email CITEXT NOT NULL,
    role TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    accepted_at TEXT,
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_auth_invites_tenant ON auth_invitations(tenant_id);

CREATE TABLE IF NOT EXISTS auth_quotas (
    id SERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES auth_tenants(tenant_id) ON DELETE CASCADE,
    dimension TEXT NOT NULL,
    quota_limit BIGINT NOT NULL DEFAULT 0,
    window_seconds INTEGER NOT NULL DEFAULT 86400,
    UNIQUE (tenant_id, dimension)
);

CREATE TABLE IF NOT EXISTS auth_usage_counters (
    id BIGSERIAL PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES auth_tenants(tenant_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL DEFAULT '',
    dimension TEXT NOT NULL,
    window_key TEXT NOT NULL,
    value BIGINT NOT NULL DEFAULT 0,
    UNIQUE (tenant_id, user_id, dimension, window_key)
);
CREATE INDEX IF NOT EXISTS idx_auth_usage_tenant_dim ON auth_usage_counters(tenant_id, dimension);

CREATE TABLE IF NOT EXISTS auth_audit_events (
    event_id TEXT PRIMARY KEY,
    tenant_id TEXT,
    user_id TEXT,
    action TEXT NOT NULL,
    target TEXT,
    ip TEXT,
    user_agent TEXT,
    payload_json TEXT,
    occurred_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_auth_audit_occurred ON auth_audit_events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_auth_audit_tenant ON auth_audit_events(tenant_id);

CREATE TABLE IF NOT EXISTS auth_login_attempts (
    identifier TEXT PRIMARY KEY,
    fail_count INTEGER NOT NULL DEFAULT 0,
    first_attempt TEXT,
    last_attempt TEXT,
    locked_until TEXT,
    ip TEXT,
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

-- Optional RLS: default off via session GUC app.rls_mode (future)
-- ALTER TABLE auth_memberships ENABLE ROW LEVEL SECURITY;

-- Workflow domain: nullable tenant for isolation (backfill in migration script)
ALTER TABLE workflows ADD COLUMN IF NOT EXISTS tenant_id TEXT;
CREATE INDEX IF NOT EXISTS idx_workflows_tenant_id ON workflows(tenant_id);

ALTER TABLE workflow_instances ADD COLUMN IF NOT EXISTS tenant_id TEXT;
CREATE INDEX IF NOT EXISTS idx_wf_inst_tenant ON workflow_instances(tenant_id);

ALTER TABLE workflow_executions ADD COLUMN IF NOT EXISTS tenant_id TEXT;
CREATE INDEX IF NOT EXISTS idx_wf_exec_tenant ON workflow_executions(tenant_id);
