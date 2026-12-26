-- K10 · 成员授权周期（ADR-0035）

ALTER TABLE auth_memberships
  ADD COLUMN IF NOT EXISTS valid_from TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS valid_until TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS plan_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
  ADD COLUMN IF NOT EXISTS lifecycle_state TEXT NOT NULL DEFAULT 'active';

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'auth_memberships_lifecycle_state_chk'
  ) THEN
    ALTER TABLE auth_memberships
      ADD CONSTRAINT auth_memberships_lifecycle_state_chk
      CHECK (lifecycle_state IN ('active','pending','expired','suspended'));
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_auth_memberships_valid_until
  ON auth_memberships (tenant_id, valid_until)
  WHERE valid_until IS NOT NULL;
