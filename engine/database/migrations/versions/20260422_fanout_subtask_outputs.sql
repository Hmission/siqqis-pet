-- D-FORMAT:v1
-- 扇出子任务保全/保鲜表 · 2026-04-22
-- 依据: docs/workflow_studio/TASK_PRESERVATION_GAP_POSTMORTEM_20260422.md §3 Wave S2
-- 边界: workflow_flatten_fanout._append_fanout_step_log 后置 Hook 写入 · longrun_cleanup 引用感知读
-- 幂等: IF NOT EXISTS

BEGIN;

CREATE TABLE IF NOT EXISTS fanout_subtask_outputs (
  execution_id       TEXT        NOT NULL,
  parent_namespace   TEXT        NOT NULL,
  subtask_idx        INT         NOT NULL,
  node_id            TEXT        NOT NULL,
  subtask_id         TEXT,
  status             TEXT        NOT NULL DEFAULT 'unknown',
  output_preview     TEXT,
  output_ref         TEXT,
  output_size        INT,
  duration_s         REAL,
  error              TEXT,
  completed_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (execution_id, parent_namespace, subtask_idx, node_id),
  CONSTRAINT fso_status_chk
    CHECK (status IN (
      'success','completed','error','failed','skipped','unknown',
      'running','paused','blocked','entry','exit','partial',
      'fanout_complete','integrity_delivery_barrier','integrity_retry_requested'
    ))
);

CREATE INDEX IF NOT EXISTS idx_fso_eid
  ON fanout_subtask_outputs(execution_id);

CREATE INDEX IF NOT EXISTS idx_fso_eid_ns
  ON fanout_subtask_outputs(execution_id, parent_namespace);

CREATE INDEX IF NOT EXISTS idx_fso_eid_status
  ON fanout_subtask_outputs(execution_id, status)
  WHERE status IN ('error','failed');

COMMIT;
