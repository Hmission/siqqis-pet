-- D-FORMAT:v1
-- Phase-1 §7 · 新增 fanout_continue lane · Bug 9 修复
-- 依据：docs/proposals/execution_engine_isolation_v1.md §7.2 路径 B
--   child → parent 回传 seam · 子 execution 成功后 enqueue 一行 lane=fanout_continue
--   由 execution_queue_runner 的 fanout_continue 分支续跑 parent (跳过 fanout 重入)
-- 幂等：DROP / ADD CONSTRAINT · 可重跑 · 与 20260422_execution_queue.sql 松耦合

BEGIN;

-- 1) 放宽 lane check constraint · 允许新增 fanout_continue lane
ALTER TABLE execution_queue
  DROP CONSTRAINT IF EXISTS exqueue_lane_chk;

ALTER TABLE execution_queue
  ADD CONSTRAINT exqueue_lane_chk
    CHECK (lane IN (
      'canvas',
      'dispatch_retry',
      'review_wakeup',
      'final_synth',
      'fanout_continue'
    ));

-- 2) 新增该 lane 的 partial index · 与其他 lane 隔离轮询
CREATE INDEX IF NOT EXISTS idx_exqueue_poll_fanout_continue
  ON execution_queue (priority, enqueued_at)
  WHERE status = 'queued' AND lane = 'fanout_continue';

COMMIT;
