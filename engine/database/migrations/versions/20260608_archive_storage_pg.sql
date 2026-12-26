-- D-FORMAT:v1
-- ADR-0193 Phase 2 · archive_jobs + review_tasks PG 表迁移
-- 替代 archive_engine SQLite + archive_workflow/review_bridge SQLite
-- 依据文档：docs/adr/ADR-0193-execution-result-storage-unification.md
-- 幂等：IF NOT EXISTS / ON CONFLICT，可重复执行

BEGIN;

-- ============================================================
-- archive_jobs — 替代 data/archive/engine/archive_jobs.sqlite3
-- ============================================================
CREATE TABLE IF NOT EXISTS archive_jobs (
    id           TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    status       TEXT NOT NULL,
    job_type     TEXT NOT NULL,
    batch_id     TEXT,
    created_by   TEXT,
    log_lines    TEXT
);

CREATE INDEX IF NOT EXISTS idx_aj_batch
    ON archive_jobs(batch_id);

CREATE INDEX IF NOT EXISTS idx_aj_status
    ON archive_jobs(status);

-- ============================================================
-- review_tasks — 替代 data/archive/review_queue.sqlite3
-- ============================================================
CREATE TABLE IF NOT EXISTS review_tasks (
    review_task_id   TEXT PRIMARY KEY,
    status           TEXT NOT NULL,
    archive_task_id  TEXT,
    archive_batch_id TEXT,
    archive_page_no  INTEGER,
    archive_reason   TEXT,
    archive_conf     REAL,
    document_id      TEXT,
    page_id          TEXT,
    project_id       TEXT,
    project_name     TEXT,
    collection_name  TEXT,
    document_name    TEXT,
    created_at       TEXT,
    decided_at       TEXT,
    payload_json     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rt_status
    ON review_tasks(status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_rt_batch
    ON review_tasks(archive_batch_id);

CREATE INDEX IF NOT EXISTS idx_rt_project
    ON review_tasks(project_id);

COMMIT;
