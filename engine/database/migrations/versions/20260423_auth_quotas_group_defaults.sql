-- 用户组配额维度默认值（可按租户覆盖）
-- 依赖：auth_quotas 表（20260418）、auth_tenants

BEGIN;

-- 2026-04-19 修正：migration 4 seed 需绕过 auth_quotas 的 RLS WITH CHECK 策略
-- （auth_quotas 在 20260420 启用 RLS）。本连接临时置 current_tenant='*'，仅在
-- 本事务生效，COMMIT 后自动清除。生产环境下 migration 应由 app_migrator（BYPASSRLS）
-- 身份执行，但 superuser 缺省时需回退到 GUC。
SET LOCAL app.current_tenant = '*';
SET LOCAL app.rls_mode = 'shadow';

INSERT INTO auth_quotas (tenant_id, dimension, quota_limit, window_seconds)
SELECT t.tenant_id, 'groups_per_tenant', 20, 86400
FROM auth_tenants t
WHERE t.deleted_at IS NULL OR t.deleted_at = ''
ON CONFLICT (tenant_id, dimension) DO NOTHING;

INSERT INTO auth_quotas (tenant_id, dimension, quota_limit, window_seconds)
SELECT t.tenant_id, 'members_per_group', 100, 86400
FROM auth_tenants t
WHERE t.deleted_at IS NULL OR t.deleted_at = ''
ON CONFLICT (tenant_id, dimension) DO NOTHING;

COMMIT;
