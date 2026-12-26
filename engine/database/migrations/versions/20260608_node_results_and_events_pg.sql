-- D-FORMAT:v1
-- ADR-0193 Phase 3 · node_results + execution_events PG 表迁移
-- 替代 {eid}_final.json 的节点结果部分 + node_run_capsules.jsonl + events.jsonl
-- 依据文档：docs/adr/ADR-0193-execution-result-storage-unification.md
-- 幂等：IF NOT EXISTS / ON CONFLICT，可重复执行

BEGIN;

-- ============================================================
-- node_results — 替代 _final.json 节点结果 + node_run_capsules.jsonl
-- ============================================================
CREATE TABLE IF NOT EXISTS node_results (
    execution_id       TEXT NOT NULL,
    node_id            TEXT NOT NULL,
    namespace          TEXT NOT NULL DEFAULT '',
    attempt_seq        INT  NOT NULL DEFAULT 1,
    status             TEXT NOT NULL DEFAULT 'unknown',
    output_json        TEXT,
    output_preview     TEXT,
    error              TEXT,
    started_at         TEXT,
    completed_at       TEXT,
    duration_ms        INT,
    capsule_id         TEXT,

    PRIMARY KEY (execution_id, node_id, namespace, attempt_seq),
    CONSTRAINT nr_status_chk CHECK (
        status IN ('pending','running','success','error','skipped','blocked','timeout')
    )
);

CREATE INDEX IF NOT EXISTS idx_nr_execution
    ON node_results(execution_id, completed_at DESC);

CREATE INDEX IF NOT EXISTS idx_nr_status
    ON node_results(execution_id, status);

CREATE INDEX IF NOT EXISTS idx_nr_capsule
    ON node_results(capsule_id)
    WHERE capsule_id IS NOT NULL;

-- ============================================================
-- execution_events — 替代 events/events.jsonl
-- ============================================================
CREATE TABLE IF NOT EXISTS execution_events (
    event_id           TEXT PRIMARY KEY,
    execution_id       TEXT NOT NULL,
    event_type         TEXT NOT NULL,
    event_data         TEXT NOT NULL,
    occurred_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ee_execution
    ON execution_events(execution_id, occurred_at ASC);

CREATE INDEX IF NOT EXISTS idx_ee_type
    ON execution_events(execution_id, event_type);

COMMIT;
