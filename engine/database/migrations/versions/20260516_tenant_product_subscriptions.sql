-- W4 · 租户产品订阅表（TENANT_PRODUCT_SUBSCRIPTION_SSOT）
-- 幂等：IF NOT EXISTS / OR REPLACE

CREATE TABLE IF NOT EXISTS auth_tenant_product_subscriptions (
    tenant_id TEXT NOT NULL REFERENCES auth_tenants(tenant_id) ON DELETE CASCADE,
    product_key TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT true,
    plan_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, product_key),
    CONSTRAINT atps_product_key_chk CHECK (product_key IN (
      'edu-center', 'creative-center', 'governance-center', 'platform'
    ))
);

CREATE INDEX IF NOT EXISTS idx_atps_tenant ON auth_tenant_product_subscriptions(tenant_id);

ALTER TABLE auth_tenant_product_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE auth_tenant_product_subscriptions FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation ON auth_tenant_product_subscriptions;
CREATE POLICY tenant_isolation ON auth_tenant_product_subscriptions
    USING (
        current_setting('app.rls_mode', true) IS DISTINCT FROM 'enforce'
        OR current_setting('app.current_tenant', true) = '*'
        OR tenant_id = current_setting('app.current_tenant', true)
    )
    WITH CHECK (
        current_setting('app.rls_mode', true) IS DISTINCT FROM 'enforce'
        OR current_setting('app.current_tenant', true) = '*'
        OR tenant_id = current_setting('app.current_tenant', true)
    );

-- 补充 archive 系列模块到 tme_module_id_chk（如果现有的 check 约束未包含它们）
-- 注: 20260424_tenant_module_entitlements.sql 的 CHECK 只包含部分 module_id
-- 这里不做 ALTER 以免破坏已有约束，新 module_id 由产品层管理
