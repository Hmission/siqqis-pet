-- D-FORMAT:v1
-- 扇出子任务保全表 · lifecycle status 约束补齐 · 2026-04-29
-- 根因: fanout 子步骤保全会记录 entry/exit/paused 等执行生命周期状态，
-- 旧 fso_status_chk 只允许终态输出状态，导致 PG 写入被拒绝并退化到 JSONL。

BEGIN;

ALTER TABLE fanout_subtask_outputs
  DROP CONSTRAINT IF EXISTS fso_status_chk;

ALTER TABLE fanout_subtask_outputs
  ADD CONSTRAINT fso_status_chk
  CHECK (status IN (
    'success','completed','error','failed','skipped','unknown',
    'running','paused','blocked','entry','exit','partial',
    'fanout_complete','integrity_delivery_barrier','integrity_retry_requested'
  ));

COMMIT;
