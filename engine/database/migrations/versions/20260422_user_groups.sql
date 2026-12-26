-- 20260422 用户组（租户内班级/团队，最多两层嵌套）+ auth_memberships 状态列
-- 依赖：20260418_auth_domain.sql、20260420_tenant_rls.sql

BEGIN;

-- ── auth_memberships 生命周期 ─────────────────────────────────────
ALTER TABLE auth_memberships
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active';
ALTER TABLE auth_memberships
    ADD COLUMN IF NOT EXISTS left_at TEXT;

COMMENT ON COLUMN auth_memberships.status IS 'active|pending|suspended|left';

-- ── auth_groups ────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS auth_groups (
    group_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES auth_tenants(tenant_id) ON DELETE CASCADE,
    parent_group_id TEXT REFERENCES auth_groups(group_id) ON DELETE SET NULL,
    slug TEXT NOT NULL,
    display_name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'class',
    description TEXT,
    visibility TEXT NOT NULL DEFAULT 'private',
    created_by TEXT REFERENCES auth_users(user_id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    deleted_at TEXT,
    CONSTRAINT uq_auth_groups_tenant_slug UNIQUE (tenant_id, slug),
    CONSTRAINT chk_auth_groups_no_self_parent CHECK (
        parent_group_id IS NULL OR parent_group_id <> group_id
    )
);

CREATE INDEX IF NOT EXISTS idx_auth_groups_tenant
    ON auth_groups(tenant_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_auth_groups_parent
    ON auth_groups(parent_group_id);

CREATE OR REPLACE FUNCTION auth_groups_depth_guard() RETURNS TRIGGER AS $$
BEGIN
    IF NEW.parent_group_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM auth_groups g
        WHERE g.group_id = NEW.parent_group_id
          AND g.parent_group_id IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'group nesting depth exceeded (max 2 levels)';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_auth_groups_depth ON auth_groups;
CREATE TRIGGER trg_auth_groups_depth
    BEFORE INSERT OR UPDATE ON auth_groups
    FOR EACH ROW
    EXECUTE PROCEDURE auth_groups_depth_guard();

-- ── auth_group_members ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS auth_group_members (
    group_id TEXT NOT NULL REFERENCES auth_groups(group_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES auth_users(user_id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',
    joined_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    added_by TEXT REFERENCES auth_users(user_id) ON DELETE SET NULL,
    PRIMARY KEY (group_id, user_id),
    CONSTRAINT fk_auth_group_members_membership
        FOREIGN KEY (tenant_id, user_id)
        REFERENCES auth_memberships(tenant_id, user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_auth_group_members_tenant_user
    ON auth_group_members(tenant_id, user_id);

-- ── auth_group_resources（预留 P2）────────────────────────────────
CREATE TABLE IF NOT EXISTS auth_group_resources (
    group_id TEXT NOT NULL REFERENCES auth_groups(group_id) ON DELETE CASCADE,
    tenant_id TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    access_level TEXT NOT NULL DEFAULT 'read',
    granted_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    granted_by TEXT REFERENCES auth_users(user_id) ON DELETE SET NULL,
    PRIMARY KEY (group_id, resource_type, resource_id)
);

CREATE INDEX IF NOT EXISTS idx_auth_group_resources_tenant
    ON auth_group_resources(tenant_id);

-- ── 邀请可选绑定组 ─────────────────────────────────────────────────
ALTER TABLE auth_invitations
    ADD COLUMN IF NOT EXISTS group_id TEXT REFERENCES auth_groups(group_id) ON DELETE SET NULL;

-- ── RLS（与 20260420 同范式）──────────────────────────────────────
DO $$
DECLARE
    t TEXT;
    tables TEXT[] := ARRAY[
        'auth_groups',
        'auth_group_members',
        'auth_group_resources'
    ];
BEGIN
    FOREACH t IN ARRAY tables LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format($f$
            CREATE POLICY tenant_isolation ON %I
            USING (
                current_setting('app.rls_mode', true) IS DISTINCT FROM 'enforce'
                OR current_setting('app.current_tenant', true) = '*'
                OR tenant_id = current_setting('app.current_tenant', true)
            )
            WITH CHECK (
                -- 2026-04-19 修正：shadow 模式 WITH CHECK 豁免（与 20260420 对齐）
                current_setting('app.rls_mode', true) IS DISTINCT FROM 'enforce'
                OR current_setting('app.current_tenant', true) = '*'
                OR tenant_id = current_setting('app.current_tenant', true)
            )
        $f$, t);
    END LOOP;
END
$$;

COMMIT;
