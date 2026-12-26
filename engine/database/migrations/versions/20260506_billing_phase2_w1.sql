-- Billing Phase 2 W1 · wallet / ledger / budget / price_change_request 骨架
-- Apply: psql "$DATABASE_URL" -f database/migrations/versions/20260506_billing_phase2_w1.sql
-- 来源 SSOT：docs/platform/SIQQIS_UNIFIED_BILLING_SYSTEM_SSOT.md §11.7
-- 关联 SOP：docs/sop/BILLING_LEDGER_PHASE2_W1_SOP.md
--
-- 边界（必须遵守）：
--   ✅ 仅创建：billing_wallets / billing_ledger_entries / billing_budgets /
--             billing_price_change_requests
--   ❌ 不创建：billing_orders / billing_subscriptions / billing_invoices /
--             billing_credit_grants / billing_provider_settlements（Phase 3+）
--   ❌ W1 不开真实扣费；wallet.balance 仅由 ledger 派生回填。
--   ❌ W1 不引入新维度（仍归 governance），不引入 RLS。
--
-- 幂等：CREATE TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS。
-- 多租户：W1 仍不挂 RLS；后续 Phase 在 20260420_tenant_rls.sql 体系内补。

-- ── billing_wallets ───────────────────────────────────────────────────
-- 一个 billing_account 一个钱包；balance_micros 仅由 ledger 派生回填。
CREATE TABLE IF NOT EXISTS billing_wallets (
    wallet_id           TEXT PRIMARY KEY,
    account_id          TEXT NOT NULL REFERENCES billing_accounts(account_id) ON DELETE CASCADE,
    currency            TEXT NOT NULL DEFAULT 'CNY',
    balance_micros      BIGINT NOT NULL DEFAULT 0,
        -- 微元：1 元 = 1_000_000 micros · 避免浮点误差
    status              TEXT NOT NULL DEFAULT 'active',
        -- active / frozen / closed
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at          TEXT NOT NULL DEFAULT (NOW()::TEXT),
    CONSTRAINT uniq_billing_wallet_account_currency UNIQUE (account_id, currency)
);
CREATE INDEX IF NOT EXISTS idx_billing_wallets_status
    ON billing_wallets(status);

-- ── billing_ledger_entries ────────────────────────────────────────────
-- 不可变流水；只 INSERT，UNIQUE(idempotency_key) 阻止重复。
-- W1 不强制要求 wallet_id（admin 调账可仅写 account 级）。
CREATE TABLE IF NOT EXISTS billing_ledger_entries (
    ledger_entry_id     TEXT PRIMARY KEY,
    account_id          TEXT NOT NULL REFERENCES billing_accounts(account_id) ON DELETE RESTRICT,
    wallet_id           TEXT REFERENCES billing_wallets(wallet_id) ON DELETE SET NULL,
    entry_type          TEXT NOT NULL,
        -- topup / deduction / adjustment / refund / grant / fee
    direction           TEXT NOT NULL,
        -- credit (账户增加) / debit (账户减少)
    amount_micros       BIGINT NOT NULL,
        -- 始终为正；方向由 direction 字段决定
    currency            TEXT NOT NULL DEFAULT 'CNY',
    source_type         TEXT NOT NULL,
        -- usage_event / admin_adjustment / grant_redeem / refund / topup_intent
    source_id           TEXT NOT NULL,
        -- 上游事实主键：usage_event_id / admin_action_id / grant_id / refund_id / topup_id
    idempotency_key     TEXT NOT NULL,
    balance_after_micros BIGINT,
        -- 写入瞬时余额快照；非财务真相，仅观测
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TEXT NOT NULL DEFAULT (NOW()::TEXT),
    CONSTRAINT uniq_billing_ledger_idem UNIQUE (idempotency_key),
    CONSTRAINT chk_billing_ledger_amount_positive CHECK (amount_micros >= 0),
    CONSTRAINT chk_billing_ledger_direction CHECK (direction IN ('credit', 'debit'))
);
CREATE INDEX IF NOT EXISTS idx_billing_ledger_account_created
    ON billing_ledger_entries(account_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_billing_ledger_wallet_created
    ON billing_ledger_entries(wallet_id, created_at DESC)
    WHERE wallet_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_billing_ledger_source
    ON billing_ledger_entries(source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_billing_ledger_entry_type
    ON billing_ledger_entries(entry_type, created_at DESC);

-- ── billing_budgets ───────────────────────────────────────────────────
-- 预算阈值与行为；W1 仅记录与展示，不触发软停 / 硬停。
CREATE TABLE IF NOT EXISTS billing_budgets (
    budget_id           TEXT PRIMARY KEY,
    account_id          TEXT NOT NULL REFERENCES billing_accounts(account_id) ON DELETE CASCADE,
    scope               TEXT NOT NULL DEFAULT 'account',
        -- account / module / tenant
    scope_ref           TEXT,
        -- module_id 或 tenant_id 等
    period              TEXT NOT NULL DEFAULT 'monthly',
        -- daily / monthly / quarterly / annual / adhoc
    threshold_micros    BIGINT NOT NULL,
    currency            TEXT NOT NULL DEFAULT 'CNY',
    action              TEXT NOT NULL DEFAULT 'notify',
        -- notify / soft_block / hard_block · W1 全部按 notify 处理
    status              TEXT NOT NULL DEFAULT 'active',
        -- active / paused / expired
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at          TEXT NOT NULL DEFAULT (NOW()::TEXT),
    CONSTRAINT chk_billing_budget_threshold_nonneg CHECK (threshold_micros >= 0),
    CONSTRAINT chk_billing_budget_action CHECK (action IN ('notify', 'soft_block', 'hard_block'))
);
CREATE INDEX IF NOT EXISTS idx_billing_budgets_account_status
    ON billing_budgets(account_id, status);
CREATE INDEX IF NOT EXISTS idx_billing_budgets_scope
    ON billing_budgets(scope, scope_ref)
    WHERE scope_ref IS NOT NULL;

-- ── billing_price_change_requests ─────────────────────────────────────
-- 价格变更审批流单据；W1 仅记录，不自动 apply 到 billing_price_versions。
-- apply 由 Phase 2 W2 双签流程独立完成。
CREATE TABLE IF NOT EXISTS billing_price_change_requests (
    request_id          TEXT PRIMARY KEY,
    sku_id              TEXT NOT NULL REFERENCES billing_skus(sku_id) ON DELETE CASCADE,
    proposed_by         TEXT NOT NULL,
    proposed_unit_price_micros BIGINT NOT NULL,
    proposed_currency   TEXT NOT NULL DEFAULT 'CNY',
    proposed_pricing_model TEXT,
        -- 可选：fixed / token_pair / tiered / package · 未填表示沿用当前 SKU
    effective_from      TEXT,
    effective_to        TEXT,
    reason              TEXT,
    status              TEXT NOT NULL DEFAULT 'draft',
        -- draft / proposed / approved / rejected / applied / cancelled
    approver            TEXT,
    reviewed_at         TEXT,
    applied_price_version_id TEXT REFERENCES billing_price_versions(price_version_id) ON DELETE SET NULL,
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TEXT NOT NULL DEFAULT (NOW()::TEXT),
    updated_at          TEXT NOT NULL DEFAULT (NOW()::TEXT),
    CONSTRAINT chk_billing_price_change_status CHECK (
        status IN ('draft', 'proposed', 'approved', 'rejected', 'applied', 'cancelled')
    ),
    CONSTRAINT chk_billing_price_change_amount_nonneg CHECK (proposed_unit_price_micros >= 0)
);
CREATE INDEX IF NOT EXISTS idx_billing_price_change_sku_status
    ON billing_price_change_requests(sku_id, status);
CREATE INDEX IF NOT EXISTS idx_billing_price_change_proposed_by
    ON billing_price_change_requests(proposed_by, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_billing_price_change_status_created
    ON billing_price_change_requests(status, created_at DESC);

COMMENT ON TABLE billing_wallets IS
    'Phase 2 W1 · 钱包元数据 · balance_micros 仅由 ledger 派生回填，不直接写。';
COMMENT ON TABLE billing_ledger_entries IS
    'Phase 2 W1 · 不可变流水 · 只 INSERT · UNIQUE(idempotency_key) · W1 默认 SIQQIS_BILLING_LEDGER_WRITE_ENABLED=0 关闭写入。';
COMMENT ON TABLE billing_budgets IS
    'Phase 2 W1 · 预算阈值 · 仅记录不触发停服；soft_block / hard_block 留给 Phase 2 W2/W3。';
COMMENT ON TABLE billing_price_change_requests IS
    'Phase 2 W1 · 价格变更审批单据 · status=applied 由 Phase 2 W2 双签流程独立写入，W1 不自动 apply。';
