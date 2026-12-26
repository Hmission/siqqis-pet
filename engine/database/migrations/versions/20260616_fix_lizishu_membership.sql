-- Phase 0: Fix lizishu membership — move to onetake-main with editor role
-- Idempotent: safe to run multiple times
-- Apply: psql "$DATABASE_URL" -f database/migrations/versions/20260616_fix_lizishu_membership.sql
--
-- Note: `default_tenant_id` is NOT a database column on auth_users.
-- It is a Python User object attribute persisted via user_manager.update_user().
-- Run the Python script for the full fix: scripts/ops/fix_lizishu_membership.py --apply

BEGIN;

SET LOCAL app.current_tenant = '*';
SET LOCAL app.rls_mode = 'shadow';

-- 1. Remove any non-onetake-main memberships for lizishu
DELETE FROM auth_memberships
WHERE user_id = (SELECT user_id FROM auth_users WHERE email = 'lizishu@zensign.cn')
  AND tenant_id != 'onetake-main';

-- 2. Upsert membership in onetake-main with editor role
INSERT INTO auth_memberships (tenant_id, user_id, role, joined_at)
VALUES (
  'onetake-main',
  (SELECT user_id FROM auth_users WHERE email = 'lizishu@zensign.cn'),
  'editor',
  NOW()::TEXT
)
ON CONFLICT (tenant_id, user_id) DO UPDATE SET role = 'editor';

-- 3. Delete orphan personal tenant for lizishu (if exists and has no remaining members)
DELETE FROM auth_tenants
WHERE slug LIKE 'lizishu-personal%'
  AND tenant_id NOT IN (SELECT DISTINCT tenant_id FROM auth_memberships);

COMMIT;
