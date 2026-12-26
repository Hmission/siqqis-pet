-- 用户头像 URL 字段（NBA-11-D）
-- 目的：支持"个人中心 · 头像上传"，前端导航栏与 /settings/account 共享同一数据源
-- 依赖：auth_users 表（20260418_auth_domain.sql）
--
-- 设计说明：
--  * avatar_url 存"相对路径"（如 /avatars/<user_id>_<ts>.png），不存二进制
--  * 文件放 data/uploads/avatars/，由 FastAPI 自建端点 GET /avatars/{name} 提供
--  * NULL 表示未上传——前端回落到首字符占位
--  * 本列不进入 RLS 敏感集合（头像 URL 不含机密），按 auth_users 现有 RLS 继承

BEGIN;

ALTER TABLE auth_users
    ADD COLUMN IF NOT EXISTS avatar_url TEXT;

COMMENT ON COLUMN auth_users.avatar_url IS
    '用户头像 URL（相对路径，形如 /avatars/<name>.png）。NULL 表示未上传。';

COMMIT;
