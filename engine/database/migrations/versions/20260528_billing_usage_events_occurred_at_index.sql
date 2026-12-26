-- D-FORMAT:v1
-- Phase 2 W6 · 计费台 dashboard 查询性能补丁
-- 背景: dashboard 11 个查询中 7 个以 occurred_at 为主过滤条件,
--       但缺少 standalone occurred_at 索引, 全表扫描风险。
--       另外 tenant_id + occurred_at 范围查询（用户自助月用量）
--       需要复合索引避免 sequential scan。
--
-- SSOT: docs/platform/BILLING_CONSOLE_DESIGN_SSOT.md §10.10

-- 1. occurred_at 独立索引: 覆盖 dashboard 今日/7日 范围查询
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_billing_usage_events_occurred_at
    ON billing_usage_events(occurred_at);

-- 2. (tenant_id, occurred_at) 复合索引: 覆盖用户自助月用量 + 租户维度聚合
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_billing_usage_events_tenant_occurred
    ON billing_usage_events(tenant_id, occurred_at);
