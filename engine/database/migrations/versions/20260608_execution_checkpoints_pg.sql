-- D-FORMAT:v1
-- ADR-0193 Phase 1 · execution_checkpoints PG 表迁移
-- 替代 SqliteCheckpointer 的 SQLite data/checkpoints.db
-- 依据文档：docs/adr/ADR-0193-execution-result-storage-unification.md
-- 幂等：IF NOT EXISTS / ON CONFLICT，可重复执行

BEGIN;

CREATE TABLE IF NOT EXISTS execution_checkpoints (
    execution_id       TEXT PRIMARY KEY,
    checkpoint_json    TEXT NOT NULL,
    saved_at           TEXT NOT NULL,       -- ISO-8601
    schema_version     TEXT NOT NULL DEFAULT 'v1',
    checkpoint_tag     TEXT,
    lifecycle_state    TEXT NOT NULL DEFAULT 'running',

    CONSTRAINT ec_state_chk CHECK (
        lifecycle_state IN ('created','queued','running','paused','success','error','cancelled','timeout')
    )
);

CREATE INDEX IF NOT EXISTS idx_ec_state
    ON execution_checkpoints(lifecycle_state)
    WHERE lifecycle_state NOT IN ('success','error','cancelled','timeout');

CREATE INDEX IF NOT EXISTS idx_ec_tag
    ON execution_checkpoints(checkpoint_tag)
    WHERE checkpoint_tag IS NOT NULL;

COMMIT;
