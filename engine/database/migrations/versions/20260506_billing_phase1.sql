-- Billing Phase 1 · 只计量不扣费 · usage event + 价格契约元数据
-- Apply: psql "$DATABASE_URL" -f database/migrations/versions/20260506_billing_phase1.sql
-- 来源 SSOT：docs/platform/SIQQIS_UNIFIED_BILLING_SYSTEM_SSOT.md
-- 关联 SOP：docs/sop/BILLING_METERING_PHASE1_SOP.md
--
-- 边界（必须遵守）：
--   ✅ 仅创建：billing_accounts / billing_skus / billing_price_versions / billing_usage_events
--   ❌ 不创建：billing_wallets / billing_ledger_entries / billing_invoices / billing_settlements
--   ❌ Phase 1 不能伪装真实扣费已完成；所有金额字段只承载契约元数据，不写入扣款。
--
-- 幂等：CREATE TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS。
-- 多租户：本批次 Phase 1 不挂 RLS；后续 Phase 在 20260420_tenant_rls.sql 体系内补。

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ── billing_accounts ──────────────────────────────────────────────────
-- 商业身份与 tenant 一对一；Phase 1 默认 metering_only，不开真实扣费。
CREATE TABLE IF NOT EXISTS billing_accounts (
    account_id      TEXT PRIMARY KEY,
    tenant_id       TEXT NOT NULL UNIQUE REFERENCES auth_tenants(tenant_id) ON DELETE CASCADE,
    display_name    TEXT NOT NULL DEFAULT '',
    billing_mode    TEXT NOT NULL DEFAULT 'metering_only',
        -- metering_only / postpaid / prepaid · Phase 1 仅 metering_only 生效
    currency        TEXT NOT NULL DEFAULT 'CNY',
    status          TEXT NOT NULL DEFAULT 'metering_only',
        -- metering_only / active / suspended / closed
    payer_ref       TEXT,
        -- 学校/家长/企业等 payer，可为空（Phase 1 学生不能为 payer）
    contact_email   TEXT,
    meta_json       JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at      TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at      TEXT NOT NULL DEFAULT (NOW()::TEXT),
    deleted_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_billing_accounts_status
    ON billing_accounts(status);
CREATE INDEX IF NOT EXISTS idx_billing_accounts_billing_mode
    ON billing_accounts(billing_mode);

-- ── billing_skus ──────────────────────────────────────────────────────
-- 商品/服务定义；Phase 1 不直接驱动扣费，只描述"这个事件可计费"。
CREATE TABLE IF NOT EXISTS billing_skus (
    sku_id          TEXT PRIMARY KEY,
    sku_code        TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL,
    service_type    TEXT NOT NULL,
        -- llm_inference / image_gen / video_gen / tts / business_event / storage / api_call
    module_id       TEXT NOT NULL DEFAULT 'platform',
        -- creative / archive / course / dispatch / gateway / workflow / platform
    unit            TEXT NOT NULL DEFAULT 'call',
        -- token_pair / token_input / token_output / call / second / page / image
    pricing_model   TEXT NOT NULL DEFAULT 'fixed',
        -- fixed / token_pair / tiered / package
    status          TEXT NOT NULL DEFAULT 'draft',
        -- draft / active / archived
    meta_json       JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at      TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at      TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_billing_skus_service_type
    ON billing_skus(service_type);
CREATE INDEX IF NOT EXISTS idx_billing_skus_module_id
    ON billing_skus(module_id);
CREATE INDEX IF NOT EXISTS idx_billing_skus_status
    ON billing_skus(status);

-- ── billing_price_versions ────────────────────────────────────────────
-- 价格历史；Phase 1 只读，不参与计算。一个 SKU 同一时间只有一条 active。
CREATE TABLE IF NOT EXISTS billing_price_versions (
    price_version_id    TEXT PRIMARY KEY,
    sku_id              TEXT NOT NULL REFERENCES billing_skus(sku_id) ON DELETE CASCADE,
    price_input_cents   NUMERIC(18, 6) NOT NULL DEFAULT 0,
    price_output_cents  NUMERIC(18, 6) NOT NULL DEFAULT 0,
    price_per_call_cents NUMERIC(18, 6) NOT NULL DEFAULT 0,
    currency            TEXT NOT NULL DEFAULT 'CNY',
    effective_from      TEXT NOT NULL DEFAULT (NOW()::TEXT),
    effective_until     TEXT,
    status              TEXT NOT NULL DEFAULT 'active',
        -- draft / active / superseded / archived
    meta_json           JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TEXT NOT NULL DEFAULT (NOW()::TEXT)
);
CREATE INDEX IF NOT EXISTS idx_billing_price_versions_sku
    ON billing_price_versions(sku_id);
CREATE INDEX IF NOT EXISTS idx_billing_price_versions_active
    ON billing_price_versions(sku_id, status)
    WHERE status = 'active';

-- ── billing_usage_events ──────────────────────────────────────────────
-- Phase 1 唯一事实源；幂等键 idempotency_key UNIQUE 阻止重复写入。
-- 字段约束：
--   - tenant_id 允许 NULL（Phase 1 接受 tenant_unknown，由日报单列）。
--   - usage_breakdown 只存结构化指标（tokens/seconds/pages 等），不存原文。
--   - raw_payload_hash 只存 sha256，不存正文 prompt / 学生敏感数据 / 支付密钥。
CREATE TABLE IF NOT EXISTS billing_usage_events (
    usage_event_id      TEXT PRIMARY KEY,
    idempotency_key     TEXT NOT NULL,
    tenant_id           TEXT,
    account_id          TEXT REFERENCES billing_accounts(account_id) ON DELETE SET NULL,
    user_id             TEXT,
    module_id           TEXT NOT NULL,
        -- creative / archive / course / dispatch / gateway / workflow / developer_api
    service_type        TEXT NOT NULL,
        -- llm_inference / image_gen / video_gen / tts / business_event / storage / api_call
    event_type          TEXT NOT NULL,
        -- model_inference / request_template_call / creative_llm_design /
        -- archive_external_llm / archive_page_processing /
        -- course_order_event / payment_webhook / course_launch /
        -- workflow_execution / developer_api_call
    provider_id         TEXT,
    model_id            TEXT,
    sku_id              TEXT REFERENCES billing_skus(sku_id) ON DELETE SET NULL,
    subject_ref         TEXT,
        -- task_id / project_id / order_id / course_id / execution_id 等业务主键
    usage_quantity      NUMERIC(20, 6) NOT NULL DEFAULT 1,
    usage_unit          TEXT NOT NULL DEFAULT 'call',
        -- 与 sku.unit 一致语义；Phase 1 不强制对齐
    usage_breakdown     JSONB NOT NULL DEFAULT '{}'::JSONB,
        -- {"tokens_input":..,"tokens_output":..,"tokens_total":..,"missing_usage":bool,...}
    request_id          TEXT,
    trace_id            TEXT,
    raw_payload_hash    TEXT,
    occurred_at         TEXT NOT NULL DEFAULT (NOW()::TEXT),
    reported_at         TEXT NOT NULL DEFAULT (NOW()::TEXT),
    status              TEXT NOT NULL DEFAULT 'accepted',
        -- accepted / skipped / failed / voided
    source              TEXT,
        -- 接入点标识：api_gateway.dispatch_gateway_request / creative._call_creative_design_llm 等
    notes               TEXT,
    CONSTRAINT uniq_billing_usage_event_idem UNIQUE (idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_billing_usage_events_tenant_module_occurred
    ON billing_usage_events(tenant_id, module_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_billing_usage_events_event_type
    ON billing_usage_events(event_type, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_billing_usage_events_provider_model
    ON billing_usage_events(provider_id, model_id, occurred_at DESC)
    WHERE provider_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_billing_usage_events_subject_ref
    ON billing_usage_events(subject_ref)
    WHERE subject_ref IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_billing_usage_events_request_id
    ON billing_usage_events(request_id)
    WHERE request_id IS NOT NULL;

COMMENT ON TABLE billing_accounts IS
    'Phase 1 · 商业账户元数据 · 与 tenant 一对一 · billing_mode=metering_only 时不真实扣费。';
COMMENT ON TABLE billing_skus IS
    'Phase 1 · 商品/服务定义 · status=draft|active 由 admin 控制 · 与 usage_event 弱关联。';
COMMENT ON TABLE billing_price_versions IS
    'Phase 1 · 价格契约历史 · status=active 唯一窗口由后续 Phase 2 计价器消费。';
COMMENT ON TABLE billing_usage_events IS
    'Phase 1 唯一事实源 · 幂等键 idempotency_key UNIQUE · 不存 prompt 正文 / 支付密钥。';
