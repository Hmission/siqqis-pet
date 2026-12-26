-- 20260517_workflow_graph_jsonb
-- 根因：workflows.graph / workflow_instances.graph 列类型为 TEXT 且可空，
-- 导致 NULL 可入库、全链路静默吞掉、引擎收到空 graph 跑空执行。
-- 根因修复：转为 JSONB + NOT NULL + CHECK(对象) + DEFAULT。
-- 大王公理：原生能力要强，DB 层约束 > 应用层守卫。
--
-- D-FORMAT:v1
-- 验证: python -c "from database.storage_bridge import storage; wf=storage.load_workflow('workflow-1772559613788-plana-v2'); print(len((wf or {}).get('nodes', [])))"
--       输出应 > 0

-- ============================================================
-- 1. workflows.graph
-- ============================================================
-- Step 1a: 清理 NULL → 回填空对象（保证 SET NOT NULL 不失败）
UPDATE workflows
SET "graph" = '{"nodes":[],"edges":[]}'::jsonb
WHERE "graph" IS NULL OR btrim(COALESCE("graph"::text, '')) = '';

-- Step 1b: 改类型 + 加约束 + 加默认值（独立 ALTER，幂等友好）
ALTER TABLE workflows
  ALTER COLUMN "graph" TYPE JSONB
  USING btrim(COALESCE("graph"::text, '{}'))::jsonb;

ALTER TABLE workflows
  ALTER COLUMN "graph" SET NOT NULL;

ALTER TABLE workflows
  ALTER COLUMN "graph" SET DEFAULT '{"nodes":[],"edges":[]}'::jsonb;

-- Step 1c: CHECK 约束保证 graph 必须是 JSON 对象（非数组、非标量）
-- 幂等写法：先 DROP IF EXISTS 再 ADD（PostgreSQL 不支持 IF NOT EXISTS for CHECK）
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'workflows_graph_is_object' AND conrelid = 'workflows'::regclass
  ) THEN
    ALTER TABLE workflows
      ADD CONSTRAINT workflows_graph_is_object
      CHECK (jsonb_typeof("graph") = 'object');
  END IF;
END $$;

-- ============================================================
-- 2. workflow_instances.graph（同根因）
-- ============================================================
UPDATE workflow_instances
SET "graph" = '{"nodes":[],"edges":[]}'::jsonb
WHERE "graph" IS NULL OR btrim(COALESCE("graph"::text, '')) = '';

ALTER TABLE workflow_instances
  ALTER COLUMN "graph" TYPE JSONB
  USING btrim(COALESCE("graph"::text, '{}'))::jsonb;

ALTER TABLE workflow_instances
  ALTER COLUMN "graph" SET NOT NULL;

ALTER TABLE workflow_instances
  ALTER COLUMN "graph" SET DEFAULT '{"nodes":[],"edges":[]}'::jsonb;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'workflow_instances_graph_is_object' AND conrelid = 'workflow_instances'::regclass
  ) THEN
    ALTER TABLE workflow_instances
      ADD CONSTRAINT workflow_instances_graph_is_object
      CHECK (jsonb_typeof("graph") = 'object');
  END IF;
END $$;
