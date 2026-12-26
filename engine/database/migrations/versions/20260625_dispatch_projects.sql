-- D-FORMAT:v1
-- ADR-0234: 调度台 dispatch_projects 表
-- 从 NAS JSON 文件迁移到 PostgreSQL

CREATE TABLE IF NOT EXISTS dispatch_projects (
    task_id            TEXT PRIMARY KEY,
    project_name       TEXT,
    workflow_id        TEXT,
    workflow_name      TEXT,
    status             TEXT DEFAULT 'pending',
    project_type       TEXT,
    creative_task_type TEXT,
    dispatch_lane      TEXT DEFAULT 'standard_lane',
    source_channel     TEXT DEFAULT 'system',
    record_status      TEXT DEFAULT 'active',
    is_pinned          BOOLEAN DEFAULT FALSE,
    display_order      DOUBLE PRECISION,
    owner_user_id      TEXT,
    actor_user_id      TEXT,
    requested_by       TEXT,
    linked_execution_id       TEXT,
    linked_unified_task_id    TEXT,
    origin_task_id     TEXT,
    chain_correlation_id      TEXT,
    chain_stage        TEXT,
    blocking_reason_code      TEXT,
    resume_step_id     TEXT,
    last_chain_event   TEXT,
    last_chain_event_at       TIMESTAMPTZ,
    payload            JSONB DEFAULT '{}'::jsonb,
    execution_summary  JSONB DEFAULT '{}'::jsonb,
    review_summary     JSONB DEFAULT '{}'::jsonb,
    error_info         JSONB DEFAULT '{}'::jsonb,
    worker_id          TEXT,
    assigned_worker    TEXT,
    lane_reason        TEXT,
    created_at         TIMESTAMPTZ DEFAULT NOW(),
    updated_at         TIMESTAMPTZ DEFAULT NOW(),
    deleted_at         TIMESTAMPTZ
);

-- 高频查询索引
CREATE INDEX IF NOT EXISTS idx_dp_status        ON dispatch_projects (status);
CREATE INDEX IF NOT EXISTS idx_dp_workflow       ON dispatch_projects (workflow_id);
CREATE INDEX IF NOT EXISTS idx_dp_created        ON dispatch_projects (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_dp_owner          ON dispatch_projects (owner_user_id);
CREATE INDEX IF NOT EXISTS idx_dp_record_status  ON dispatch_projects (record_status);
CREATE INDEX IF NOT EXISTS idx_dp_project_type   ON dispatch_projects (project_type);
CREATE INDEX IF NOT EXISTS idx_dp_lane           ON dispatch_projects (dispatch_lane);
CREATE INDEX IF NOT EXISTS idx_dp_linked_exec    ON dispatch_projects (linked_execution_id);
CREATE INDEX IF NOT EXISTS idx_dp_updated        ON dispatch_projects (updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_dp_source_channel ON dispatch_projects (source_channel);
CREATE INDEX IF NOT EXISTS idx_dp_creative_type  ON dispatch_projects (creative_task_type);

-- 复合索引：常见组合查询
CREATE INDEX IF NOT EXISTS idx_dp_workflow_status ON dispatch_projects (workflow_id, status);
CREATE INDEX IF NOT EXISTS idx_dp_owner_created   ON dispatch_projects (owner_user_id, created_at DESC);
