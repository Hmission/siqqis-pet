-- D-FORMAT:v1
-- 执行引擎独立化 V1 · Phase-1 §2 · 2026-04-22
-- 依据文档：docs/proposals/execution_engine_isolation_v1.md
-- 引入 execution_queue 作为执行引擎独立 worker 进程的任务源
-- 边界：调度引擎 (DispatchStateManager) 写入本表 · 执行引擎 (start_execution_worker.py) 消费
-- 幂等：所有语句 IF NOT EXISTS / ON CONFLICT，可重复执行

BEGIN;

CREATE TABLE IF NOT EXISTS execution_queue (
  execution_id         TEXT PRIMARY KEY,
  lane                 TEXT NOT NULL DEFAULT 'canvas',
  kind                 TEXT NOT NULL DEFAULT 'run',
  priority             INT  NOT NULL DEFAULT 100,
  payload              JSONB NOT NULL DEFAULT '{}'::jsonb,

  status               TEXT NOT NULL DEFAULT 'queued',
  claim_token          TEXT,
  claim_worker         TEXT,
  lease_expires_at     TIMESTAMPTZ,

  attempt_count        INT  NOT NULL DEFAULT 0,
  max_attempts         INT  NOT NULL DEFAULT 3,
  last_error           TEXT,
  enqueued_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at           TIMESTAMPTZ,
  finished_at          TIMESTAMPTZ,

  next_wakeup_at       TIMESTAMPTZ,
  wakeup_reason        TEXT,

  dispatch_task_id     TEXT,
  dispatch_sub_task_id TEXT,

  CONSTRAINT exqueue_status_chk
    CHECK (status IN ('queued','leased','done','failed','blocked','dlq')),
  CONSTRAINT exqueue_lane_chk
    CHECK (lane IN ('canvas','dispatch_retry','review_wakeup','final_synth'))
);

CREATE INDEX IF NOT EXISTS idx_exqueue_poll_canvas
  ON execution_queue (priority, enqueued_at)
  WHERE status = 'queued' AND lane = 'canvas';

CREATE INDEX IF NOT EXISTS idx_exqueue_poll_final_synth
  ON execution_queue (priority, enqueued_at)
  WHERE status = 'queued' AND lane = 'final_synth';

CREATE INDEX IF NOT EXISTS idx_exqueue_poll_review_wakeup
  ON execution_queue (priority, enqueued_at)
  WHERE status = 'queued' AND lane = 'review_wakeup';

CREATE INDEX IF NOT EXISTS idx_exqueue_poll_dispatch_retry
  ON execution_queue (priority, enqueued_at)
  WHERE status = 'queued' AND lane = 'dispatch_retry';

CREATE INDEX IF NOT EXISTS idx_exqueue_lease_expired
  ON execution_queue (lease_expires_at)
  WHERE status = 'leased';

CREATE INDEX IF NOT EXISTS idx_exqueue_wakeup
  ON execution_queue (next_wakeup_at)
  WHERE status = 'blocked' AND next_wakeup_at IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_exqueue_dispatch_task
  ON execution_queue (dispatch_task_id)
  WHERE dispatch_task_id IS NOT NULL;

-- 触发器：行状态变更时 NOTIFY execution_queue_wakeup，供 worker LISTEN 实时醒
CREATE OR REPLACE FUNCTION notify_execution_queue_change() RETURNS trigger AS $$
BEGIN
  IF (TG_OP = 'INSERT' AND NEW.status = 'queued') OR
     (TG_OP = 'UPDATE' AND NEW.status = 'queued' AND (OLD.status IS DISTINCT FROM 'queued')) THEN
    PERFORM pg_notify(
      'execution_queue_wakeup',
      json_build_object(
        'execution_id', NEW.execution_id,
        'lane', NEW.lane,
        'priority', NEW.priority,
        'wakeup_reason', NEW.wakeup_reason
      )::text
    );
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_execution_queue_notify ON execution_queue;
CREATE TRIGGER trg_execution_queue_notify
  AFTER INSERT OR UPDATE ON execution_queue
  FOR EACH ROW EXECUTE FUNCTION notify_execution_queue_change();

COMMIT;
