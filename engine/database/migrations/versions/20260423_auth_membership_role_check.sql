-- ADR-0031/0033: Tenant 成员角色扩展 + 约束（保留 legacy `user` 默认）
-- 应用：在目标 PG 上执行本文件或经你们现有 migration runner 接入。

ALTER TABLE auth_memberships DROP CONSTRAINT IF EXISTS auth_memberships_role_check;

ALTER TABLE auth_memberships ADD CONSTRAINT auth_memberships_role_check CHECK (
  role IN (
    'guest',
    'viewer',
    'editor',
    'pipeline_admin',
    'admin',
    'owner',
    'user'
  )
);
