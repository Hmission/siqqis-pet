-- ADR-0211: KG 分片 SQL 架构 — 节点表 + 边表 + 模块统计表
-- 用途: 将 1.8GB knowledge_graph.json 分片存入 PostgreSQL，实现按需查询

-- 节点表：85K 行，按 module 自然分片
CREATE TABLE IF NOT EXISTS kg_nodes (
    id          TEXT PRIMARY KEY,
    node_type   TEXT NOT NULL DEFAULT '',
    label       TEXT NOT NULL DEFAULT '',
    module      TEXT NOT NULL DEFAULT '',
    lifecycle   TEXT DEFAULT '',
    meta        JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_kg_nodes_type      ON kg_nodes (node_type);
CREATE INDEX IF NOT EXISTS idx_kg_nodes_module    ON kg_nodes (module);
CREATE INDEX IF NOT EXISTS idx_kg_nodes_lifecycle ON kg_nodes (lifecycle);
CREATE INDEX IF NOT EXISTS idx_kg_nodes_meta_gin  ON kg_nodes USING GIN (meta);

-- 边表：844K 行，图查询核心
-- FK 使用 NOT VALID：导入时允许悬空边（内存模式容忍），导入后可选 VALIDATE CONSTRAINT
CREATE TABLE IF NOT EXISTS kg_edges (
    id          SERIAL PRIMARY KEY,
    source      TEXT NOT NULL,
    target      TEXT NOT NULL,
    relation    TEXT NOT NULL DEFAULT 'relates',
    weight      REAL DEFAULT 1.0
);

CREATE INDEX IF NOT EXISTS idx_kg_edges_source      ON kg_edges (source);
CREATE INDEX IF NOT EXISTS idx_kg_edges_target      ON kg_edges (target);
CREATE INDEX IF NOT EXISTS idx_kg_edges_relation    ON kg_edges (relation);
-- 复合索引：BFS 最常用查询模式
CREATE INDEX IF NOT EXISTS idx_kg_edges_source_rel  ON kg_edges (source, relation);
CREATE INDEX IF NOT EXISTS idx_kg_edges_target_rel  ON kg_edges (target, relation);

-- 模块元数据表：130 行，快速模块统计
CREATE TABLE IF NOT EXISTS kg_modules (
    module_id   TEXT PRIMARY KEY,
    node_count  INTEGER NOT NULL DEFAULT 0,
    edge_count  INTEGER NOT NULL DEFAULT 0,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- FK 约束（NOT VALID）：导入时允许悬空边，导入后可选 VALIDATE CONSTRAINT
ALTER TABLE kg_edges DROP CONSTRAINT IF EXISTS kg_edges_source_fkey;
ALTER TABLE kg_edges DROP CONSTRAINT IF EXISTS kg_edges_target_fkey;
ALTER TABLE kg_edges ADD CONSTRAINT kg_edges_source_fkey
    FOREIGN KEY (source) REFERENCES kg_nodes(id) ON DELETE CASCADE NOT VALID;
ALTER TABLE kg_edges ADD CONSTRAINT kg_edges_target_fkey
    FOREIGN KEY (target) REFERENCES kg_nodes(id) ON DELETE CASCADE NOT VALID;
