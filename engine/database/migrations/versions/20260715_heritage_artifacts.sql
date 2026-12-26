-- D-FORMAT:v1
-- Phase 8: 文保病害 — 文物主表 + KG 桥接索引
-- 迁移：F盘 37文物目录 → PostgreSQL heritage_artifacts 表
-- 标准：DA/T 61-2017 明清纸质档案病害分类与图示
-- 幂等：全部使用 CREATE TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS

-- ═══════════════════════════════════════════════════════════════
-- 1. heritage_artifacts — 文物主表（对标 road_segments）
-- ═══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS heritage_artifacts (
    id               TEXT PRIMARY KEY,                    -- 编号如 "0105"
    name             TEXT NOT NULL DEFAULT '',            -- 文物名称（暂无元数据时使用编号）
    material_type    TEXT NOT NULL DEFAULT 'paper',       -- paper / silk / bamboo / wood
    era              TEXT NOT NULL DEFAULT '',            -- 年代：明/清/民国
    institution      TEXT NOT NULL DEFAULT '',            -- 收藏机构
    level            TEXT NOT NULL DEFAULT '',            -- 文物等级：一级/二级/三级/未定级
    collection_id    TEXT NOT NULL DEFAULT '',            -- 馆藏编号
    page_count       INTEGER NOT NULL DEFAULT 0,         -- JPG 页数
    source_dir       TEXT NOT NULL DEFAULT '',            -- F盘源目录名
    image_root       TEXT NOT NULL DEFAULT '',            -- 图片存储根路径 _hot_data/data/heritage_images/{id}/
    health_index     DOUBLE PRECISION,                    -- 健康指数 (0-100)
    health_level     TEXT,                                -- 健康/亚健康/病危
    annotation_count INTEGER NOT NULL DEFAULT 0,
    confirmed_count  INTEGER NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_heritage_level      ON heritage_artifacts(level);
CREATE INDEX IF NOT EXISTS idx_heritage_material   ON heritage_artifacts(material_type);
CREATE INDEX IF NOT EXISTS idx_heritage_health     ON heritage_artifacts(health_level);

-- ═══════════════════════════════════════════════════════════════
-- 2. heritage_pages — 文物页面表（对标 road_inspections）
-- ═══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS heritage_pages (
    page_id          TEXT PRIMARY KEY,                   -- {artifact_id}-{section}-{num}
    artifact_id      TEXT NOT NULL REFERENCES heritage_artifacts(id),
    section          TEXT NOT NULL DEFAULT '',           -- A/E/F 面别
    section_index    INTEGER NOT NULL DEFAULT 0,        -- 面别内序号
    filename         TEXT NOT NULL DEFAULT '',           -- 原始文件名
    image_url        TEXT NOT NULL DEFAULT '',           -- 相对路径
    width            INTEGER,
    height           INTEGER,
    annotation_count INTEGER NOT NULL DEFAULT 0,
    ai_infer_status  TEXT NOT NULL DEFAULT 'pending',    -- pending / running / completed / failed
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_heritage_pages_artifact ON heritage_pages(artifact_id);
CREATE INDEX IF NOT EXISTS idx_heritage_pages_section  ON heritage_pages(artifact_id, section);
