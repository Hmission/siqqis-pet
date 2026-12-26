-- D-FORMAT:v1
-- fanout_subtask_outputs · fso_status_chk 补 submitted · 2026-05-16
--
-- 根因: execution_log_node_status.py (W6 SSOT) 明确列出 "submitted" 为
--   execution_log[].status 的合法值（异步视频节点提交阶段）。
--   20260429 migration 补齐 lifecycle statuses 时未对照 W6 SSOT 全量交叉验证，
--   遗漏 "submitted"，导致 PG UPSERT 被 fso_status_chk 约束拒绝后静默降级到 JSONL。
--
-- 修法: 重建约束，与 execution_log_node_status.py 枚举完全对齐。
-- SSOT: services/execution_log_node_status.py + 本 migration（两处同步维护）
-- ¬补丁: 约束 SSOT 在 migration；Python 层无需改动。

BEGIN;

ALTER TABLE fanout_subtask_outputs
  DROP CONSTRAINT IF EXISTS fso_status_chk;

ALTER TABLE fanout_subtask_outputs
  ADD CONSTRAINT fso_status_chk
  CHECK (status IN (
    -- 终态输出状态（原始集合）
    'success','completed','error','failed','skipped','unknown',
    -- 生命周期中间状态（20260429 补齐）
    'running','paused','blocked','entry','exit','partial',
    'fanout_complete','integrity_delivery_barrier','integrity_retry_requested',
    -- 异步提交状态（本次补齐 · W6 SSOT: execution_log_node_status.py）
    'submitted',
    -- 其他 W6 中间状态
    'retry','waiting','timeout'
  ));

COMMIT;
