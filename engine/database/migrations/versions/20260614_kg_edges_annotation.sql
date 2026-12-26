-- ADR-0211 Wave A5: 为 kg_edges 增加 annotation JSONB 列
-- 用途: 存储边的治理标注数据（state/execution/writes/confidence/evidence）
--       使 PG 模式 semantic_chain_view 与内存模式语义对齐

ALTER TABLE kg_edges
ADD COLUMN IF NOT EXISTS annotation JSONB NOT NULL DEFAULT '{}'::jsonb;

-- 仅对包含 annotation 数据的边建 GIN 索引（稀疏索引优化）
CREATE INDEX IF NOT EXISTS idx_kg_edges_annotation_gin
    ON kg_edges USING GIN (annotation)
    WHERE annotation != '{}'::jsonb;
