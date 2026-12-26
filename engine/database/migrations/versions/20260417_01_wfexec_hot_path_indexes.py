# D-FORMAT:v1
"""
workflow_executions 热路径索引（2026-04-17）

本仓库未将 ``alembic`` 列为运行时硬依赖；索引的**权威应用方式**为：

1. **新库**: ``scripts/database/init_postgres.py`` 的 DDL 已包含下列 ``CREATE INDEX IF NOT EXISTS``。
2. **已有库**: ``python scripts/database/apply_wfexec_hot_indexes.py``（幂等）。

下列 SQL 与 ``init_postgres.py`` 保持同步（复制自该文件 ``workflow_executions`` 段之后）。

.. code-block:: sql

    CREATE INDEX IF NOT EXISTS idx_wfexec_created_at ON workflow_executions(created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_wfexec_status_created_at ON workflow_executions(status, created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_wfexec_input_source ON workflow_executions((input_data::jsonb ->> '_source'))
        WHERE input_data IS NOT NULL AND btrim(input_data) <> '';
"""
