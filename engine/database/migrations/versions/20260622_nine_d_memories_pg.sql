-- D-FORMAT:v1
-- ADR-0240 · 9D 记忆独立存储层 PG 表迁移
-- 对标 Qoder UpdateMemory/SearchMemory，PG-first + JSON-fallback
-- 依据文档：docs/platform/NINE_D_MEMORY_INDEPENDENT_STORE_SSOT.md
-- 幂等：IF NOT EXISTS / ON CONFLICT，可重复执行

BEGIN;

CREATE TABLE IF NOT EXISTS nine_d_memories (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    content         TEXT NOT NULL,
    category        TEXT NOT NULL DEFAULT '',
    dimension       TEXT NOT NULL DEFAULT '',
    keywords        TEXT NOT NULL DEFAULT '',
    usage_scenario  TEXT NOT NULL DEFAULT '',
    scope           TEXT NOT NULL DEFAULT 'workspace',
    stable_id       TEXT NOT NULL DEFAULT '',
    precedence      INTEGER NOT NULL DEFAULT 0,
    stale_after_sec INTEGER,
    supersedes      TEXT NOT NULL DEFAULT '[]',
    metadata        TEXT NOT NULL DEFAULT '{}',
    deleted_at      TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    qoder_memory_id TEXT NOT NULL DEFAULT '',
    sync_status     TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_ndm_category  ON nine_d_memories(category)  WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_ndm_dimension ON nine_d_memories(dimension) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_ndm_stable_id ON nine_d_memories(stable_id) WHERE deleted_at IS NULL AND stable_id <> '';
CREATE INDEX IF NOT EXISTS idx_ndm_created   ON nine_d_memories(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ndm_sync      ON nine_d_memories(sync_status) WHERE sync_status = 'pending';

-- PG 全文检索（tsvector + GIN 索引）
ALTER TABLE nine_d_memories ADD COLUMN IF NOT EXISTS search_tsv tsvector;

CREATE INDEX IF NOT EXISTS idx_ndm_search_tsv ON nine_d_memories USING GIN(search_tsv);

-- 触发器：自动维护 search_tsv（title + content + keywords）
CREATE OR REPLACE FUNCTION ndm_search_tsv_update() RETURNS trigger AS $$
BEGIN
    NEW.search_tsv :=
        setweight(to_tsvector('simple', coalesce(NEW.title, '')), 'A') ||
        setweight(to_tsvector('simple', coalesce(NEW.keywords, '')), 'B') ||
        setweight(to_tsvector('simple', coalesce(NEW.content, '')), 'C');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

DROP TRIGGER IF EXISTS ndm_search_tsv_trigger ON nine_d_memories;
CREATE TRIGGER ndm_search_tsv_trigger
    BEFORE INSERT OR UPDATE ON nine_d_memories
    FOR EACH ROW EXECUTE FUNCTION ndm_search_tsv_update();

COMMIT;
