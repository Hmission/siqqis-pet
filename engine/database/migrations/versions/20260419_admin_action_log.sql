-- V11-I · admin_action_log：管理员运维动作独立审计表
-- Apply: psql "$DATABASE_URL" -f database/migrations/versions/20260419_admin_action_log.sql
-- Idempotent: IF NOT EXISTS
--
-- 背景：
--   V11-F 引入 GET /audit-events/verify-chain（审计链校验），V11-H 引入
--   DELETE /api/dazhi/_cache_stats（运维清缓存）。这两类"元动作"不适合写回
--   auth_audit_events：
--     * verify-chain 自己写自己 = 递归；校验历史会被后续新事件的哈希链变更干扰
--     * dazhi cache_clear 是基础设施动作，跟"用户身份事件"语义不同层次
--   因此另开一张解耦表 admin_action_log，只装"admin 亲手触发的运维/元动作"，
--   不参与 auth_audit_events 的 tamper-evident 哈希链。
--
-- 设计说明：
--   * 不做哈希链——这张表本身的可信度依赖 PG 权限 + 备份；如果以后需要
--     链式保护，可以在同一张表上加 prev_hash/row_hash/chain_seq 列（保持
--     向后兼容），而不是另起一张
--   * details_json 用 TEXT 存 JSON，跟 auth_audit_events.payload_json 保持风格一致
--     （MVP 阶段不用 JSONB，避免 bridge 查询抖动）
--   * action 点分命名：audit.verify_chain / dazhi.cache_clear / ...
--   * ok/error 冗余字段：让"失败的 admin 动作"也能被一眼看出
--     （查询层 WHERE ok=false 直接出失败列表）

BEGIN;

CREATE TABLE IF NOT EXISTS admin_action_log (
    id              BIGSERIAL PRIMARY KEY,
    actor_user_id   TEXT NOT NULL,
    actor_role      TEXT,
    action          TEXT NOT NULL,
    target          TEXT,
    ip              TEXT,
    user_agent      TEXT,
    details_json    TEXT,
    ok              BOOLEAN NOT NULL DEFAULT TRUE,
    error           TEXT,
    occurred_at     TEXT NOT NULL DEFAULT (NOW()::TEXT)
);

CREATE INDEX IF NOT EXISTS idx_admin_action_log_occurred
    ON admin_action_log (occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_admin_action_log_action
    ON admin_action_log (action);
CREATE INDEX IF NOT EXISTS idx_admin_action_log_actor
    ON admin_action_log (actor_user_id);

COMMENT ON TABLE admin_action_log IS
    'admin 运维/元动作审计（独立于 auth_audit_events 的哈希链）';
COMMENT ON COLUMN admin_action_log.action IS
    '点分命名，如 audit.verify_chain / dazhi.cache_clear';
COMMENT ON COLUMN admin_action_log.details_json IS
    '按 action 各自 schema 的 JSON 字符串（TEXT 存）';
COMMENT ON COLUMN admin_action_log.ok IS
    '动作是否成功完成；失败时 error 记文案';

COMMIT;
