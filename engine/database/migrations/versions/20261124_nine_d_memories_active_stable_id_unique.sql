-- D-FORMAT:v1
-- W14: 存量 idx_ndm_stable_id 可能是非唯一索引；先审计活动重复，再原子替换。
-- 重复数据不静默删除；事务失败后由调用方按审计清单处置。

BEGIN;

DO $migration$
DECLARE
    duplicate_id TEXT;
BEGIN
    SELECT stable_id INTO duplicate_id
    FROM nine_d_memories
    WHERE deleted_at IS NULL AND stable_id <> ''
    GROUP BY stable_id
    HAVING count(*) > 1
    LIMIT 1;

    IF duplicate_id IS NOT NULL THEN
        RAISE EXCEPTION 'nine_d_memories 活动 stable_id 重复，拒绝建立唯一索引: %', duplicate_id;
    END IF;
END
$migration$;

DROP INDEX IF EXISTS idx_ndm_stable_id;

CREATE UNIQUE INDEX idx_ndm_stable_id
    ON nine_d_memories(stable_id)
    WHERE deleted_at IS NULL AND stable_id <> '';

COMMIT;
