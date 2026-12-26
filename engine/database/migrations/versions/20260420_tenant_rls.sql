-- 20260420 tenant_rls: tenant_id NOT NULL + Row-Level Security 全量启用
--
-- 依赖：20260418_auth_domain.sql 已应用（auth_tenants 等表已存在且 workflow*
-- 表已 ADD COLUMN tenant_id TEXT 为 nullable）。
--
-- 本迁移动作：
--   1. 确保存在一个“遗产”默认租户 __legacy__（承接所有历史无主数据）
--   2. 回填 workflows/workflow_instances/workflow_executions 的 tenant_id
--   3. 将上述三表 tenant_id 升为 NOT NULL 并加外键
--   4. 所有 auth_* 子表（除 auth_tenants/auth_users 本身）+ workflow* 表启用 RLS
--   5. 策略：`tenant_id = current_setting('app.current_tenant', true)`；
--      迁移/脚本账号可通过 BYPASSRLS role 或设置 app.current_tenant='*' 例外
--   6. 提供一个 shadow 模式开关 app.rls_mode = 'shadow' | 'enforce'
--      shadow：策略返回 TRUE，但同时写 auth_audit_events 记录“如果 enforce
--      会被拦”的访问（便于上线前 7 天观察）。enforce：正常拦截。

BEGIN;

-- 1) legacy 租户（承接历史数据，不对外暴露）
-- 列名与 20260418_auth_domain.sql 一致：display_name / created_at（TEXT）
INSERT INTO auth_tenants (tenant_id, slug, display_name, plan, status, owner_user_id, created_at)
VALUES (
    '__legacy__',
    '__legacy__',
    'Legacy (pre-multitenant)',
    'legacy',
    'archived',
    NULL,
    NOW()::TEXT
)
ON CONFLICT (tenant_id) DO NOTHING;

-- 2) 回填
UPDATE workflows            SET tenant_id = '__legacy__' WHERE tenant_id IS NULL;
UPDATE workflow_instances   SET tenant_id = '__legacy__' WHERE tenant_id IS NULL;
UPDATE workflow_executions  SET tenant_id = '__legacy__' WHERE tenant_id IS NULL;

-- 3) NOT NULL + 外键
ALTER TABLE workflows           ALTER COLUMN tenant_id SET NOT NULL;
ALTER TABLE workflow_instances  ALTER COLUMN tenant_id SET NOT NULL;
ALTER TABLE workflow_executions ALTER COLUMN tenant_id SET NOT NULL;

ALTER TABLE workflows
    DROP CONSTRAINT IF EXISTS workflows_tenant_fk,
    ADD  CONSTRAINT workflows_tenant_fk FOREIGN KEY (tenant_id)
         REFERENCES auth_tenants(tenant_id) ON DELETE RESTRICT;

ALTER TABLE workflow_instances
    DROP CONSTRAINT IF EXISTS workflow_instances_tenant_fk,
    ADD  CONSTRAINT workflow_instances_tenant_fk FOREIGN KEY (tenant_id)
         REFERENCES auth_tenants(tenant_id) ON DELETE RESTRICT;

ALTER TABLE workflow_executions
    DROP CONSTRAINT IF EXISTS workflow_executions_tenant_fk,
    ADD  CONSTRAINT workflow_executions_tenant_fk FOREIGN KEY (tenant_id)
         REFERENCES auth_tenants(tenant_id) ON DELETE RESTRICT;

-- 4) 启用 RLS（幂等；已经 ENABLE 的再次执行无副作用）
--    策略名均为 tenant_isolation；删除再建以保证可重入升级。
--
--    三类表按 schema 分别处理（2026-04-19 修正：原循环把所有表都当有 tenant_id
--    字段，实际 auth_sessions 用 active_tenant_id，而 auth_refresh_tokens /
--    auth_mfa_factors 无 tenant 字段，只能经 user_id 继承隔离）：
--      a) 以 tenant_id 直接隔离（主流）
--      b) auth_sessions 用 active_tenant_id 隔离
--      c) auth_refresh_tokens / auth_mfa_factors 通过 user_id 继承 user-level
--         访问控制，不在此处加 table-level RLS（避免假字段 bug）

-- (4a) 主流表：tenant_id 字段直接隔离
DO $$
DECLARE
    t TEXT;
    tables TEXT[] := ARRAY[
        'auth_memberships',
        'auth_invitations',
        'auth_quotas',
        'auth_usage_counters',
        'auth_audit_events',
        'workflows',
        'workflow_instances',
        'workflow_executions'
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
                -- 2026-04-19 修正：shadow 模式下 WITH CHECK 也要豁免（原版本仅 USING
                -- 有此条件，导致 shadow 模式读 pass 写拦，语义不一致）
                current_setting('app.rls_mode', true) IS DISTINCT FROM 'enforce'
                OR current_setting('app.current_tenant', true) = '*'
                OR tenant_id = current_setting('app.current_tenant', true)
            )
        $f$, t);
    END LOOP;
END
$$;

-- (4b) auth_sessions: 用 active_tenant_id 隔离
ALTER TABLE auth_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE auth_sessions FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON auth_sessions;
CREATE POLICY tenant_isolation ON auth_sessions
    USING (
        current_setting('app.rls_mode', true) IS DISTINCT FROM 'enforce'
        OR current_setting('app.current_tenant', true) = '*'
        OR active_tenant_id IS NULL
        OR active_tenant_id = current_setting('app.current_tenant', true)
    )
    WITH CHECK (
        -- 2026-04-19 修正：shadow 豁免同上
        current_setting('app.rls_mode', true) IS DISTINCT FROM 'enforce'
        OR current_setting('app.current_tenant', true) = '*'
        OR active_tenant_id IS NULL
        OR active_tenant_id = current_setting('app.current_tenant', true)
    );

-- 5) 迁移/运维用的 BYPASSRLS 角色（如果已存在则跳过）
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_migrator') THEN
        CREATE ROLE app_migrator BYPASSRLS;
    END IF;
EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'skip creating app_migrator: need superuser';
END
$$;

-- 6) 审计影子记录表：RLS 策略命中但被拦（enforce）或本应被拦（shadow）时写入
CREATE TABLE IF NOT EXISTS auth_rls_denials (
    id BIGSERIAL PRIMARY KEY,
    occurred_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    mode TEXT NOT NULL,
    tenant_expected TEXT,
    tenant_actual TEXT,
    table_name TEXT,
    query_sample TEXT
);

-- 7) Refresh token 设备绑定 + reuse detection 字段
ALTER TABLE auth_refresh_tokens
    ADD COLUMN IF NOT EXISTS device_fingerprint TEXT,
    ADD COLUMN IF NOT EXISTS user_agent TEXT,
    ADD COLUMN IF NOT EXISTS ip_address TEXT,
    ADD COLUMN IF NOT EXISTS reuse_detected_at TEXT,
    ADD COLUMN IF NOT EXISTS parent_hash TEXT;

CREATE INDEX IF NOT EXISTS idx_auth_refresh_device
    ON auth_refresh_tokens(session_id, device_fingerprint);

-- 8) 密码历史（近 5 次）
CREATE TABLE IF NOT EXISTS auth_password_history (
    id BIGSERIAL PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES auth_users(user_id) ON DELETE CASCADE,
    password_hash TEXT NOT NULL,
    hash_algo TEXT DEFAULT 'argon2id',
    created_at TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_auth_pwd_history_user_created
    ON auth_password_history(user_id, created_at DESC);

-- 9) 审计哈希链（tamper-evident）+ 严重度
ALTER TABLE auth_audit_events
    ADD COLUMN IF NOT EXISTS severity TEXT DEFAULT 'info',
    ADD COLUMN IF NOT EXISTS prev_hash TEXT,
    ADD COLUMN IF NOT EXISTS row_hash TEXT,
    ADD COLUMN IF NOT EXISTS chain_seq BIGINT;
CREATE INDEX IF NOT EXISTS idx_auth_audit_chain_seq
    ON auth_audit_events(chain_seq);
CREATE INDEX IF NOT EXISTS idx_auth_audit_severity_time
    ON auth_audit_events(severity, occurred_at DESC);

-- 10) 登录尝试滑动窗口（IP + identifier 双维度 —— 追加 log 表，与 20260418
--     的 auth_login_attempts 计数器并存：计数器用于快速 fail-fast 判定，
--     log 表用于风控滑动窗口 + 审计回溯）
CREATE TABLE IF NOT EXISTS auth_login_attempt_log (
    id BIGSERIAL PRIMARY KEY,
    occurred_at TEXT NOT NULL DEFAULT (NOW()::TEXT),
    identifier TEXT,
    ip_address TEXT,
    user_agent TEXT,
    success BOOLEAN DEFAULT FALSE,
    failure_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_auth_login_log_ident_time
    ON auth_login_attempt_log(identifier, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_auth_login_log_ip_time
    ON auth_login_attempt_log(ip_address, occurred_at DESC);

-- 11) 邀请 token 扩充（/invite + /invite/accept）
ALTER TABLE auth_invitations
    ADD COLUMN IF NOT EXISTS invited_by TEXT,
    ADD COLUMN IF NOT EXISTS accepted_by_user_id TEXT,
    ADD COLUMN IF NOT EXISTS revoked_at TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS uq_auth_invitations_token_hash
    ON auth_invitations(token_hash);

-- 12) 租户软删除
ALTER TABLE auth_tenants
    ADD COLUMN IF NOT EXISTS deleted_at TEXT,
    ADD COLUMN IF NOT EXISTS gc_scheduled_at TEXT;

COMMIT;
