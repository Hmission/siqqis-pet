-- K9 · 租户×模块能力授权（ADR-0034）
-- 幂等：IF NOT EXISTS / OR REPLACE

CREATE TABLE IF NOT EXISTS auth_tenant_module_entitlements (
    tenant_id TEXT NOT NULL REFERENCES auth_tenants(tenant_id) ON DELETE CASCADE,
    module_id TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT true,
    valid_from TIMESTAMPTZ,
    valid_until TIMESTAMPTZ,
    plan_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    quota_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    source TEXT NOT NULL DEFAULT 'admin',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by TEXT,
    PRIMARY KEY (tenant_id, module_id),
    CONSTRAINT tme_module_id_chk CHECK (module_id IN (
      'archive','archive.engine.control','archive.hierarchy',
      'archive.jobs.console','archive.projects','billing',
      'dashboard','lab','meiyu','meiyu.f_stage','pipeline.canvas',
      'review','scheduler','settings-siqqis','settings-security',
      'studio','videos'
    ))
);

CREATE INDEX IF NOT EXISTS idx_tme_tenant ON auth_tenant_module_entitlements(tenant_id);

ALTER TABLE auth_tenant_module_entitlements ENABLE ROW LEVEL SECURITY;
ALTER TABLE auth_tenant_module_entitlements FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation ON auth_tenant_module_entitlements;
CREATE POLICY tenant_isolation ON auth_tenant_module_entitlements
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
