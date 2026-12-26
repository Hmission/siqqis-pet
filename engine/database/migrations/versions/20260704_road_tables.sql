-- D-FORMAT:v1
-- Phase 7: 道路病害治理 PostgreSQL 数据表
-- 迁移：内存 dict → PostgreSQL，对接 database/bridges/ 桥接层
-- 标准：JTG 5210-2018 公路技术状况评定标准
-- 幂等：全部使用 CREATE TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS

-- ═══════════════════════════════════════════════════════════════
-- 1. road_segments — 路段主表
-- ═══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS road_segments (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    route_name       TEXT NOT NULL DEFAULT '',
    route_class      TEXT NOT NULL DEFAULT '',       -- 高速/国道/省道/县道
    start_stake      TEXT NOT NULL DEFAULT '',
    end_stake        TEXT NOT NULL DEFAULT '',
    length_m         DOUBLE PRECISION NOT NULL DEFAULT 0,
    lane_count       INTEGER NOT NULL DEFAULT 1,
    surface_type     TEXT NOT NULL DEFAULT 'asphalt', -- asphalt / concrete
    last_inspection  TEXT NOT NULL DEFAULT '',        -- ISO date
    pci_score        DOUBLE PRECISION,
    pci_level        TEXT,                            -- 优/良/中/次/差
    location_province TEXT NOT NULL DEFAULT '',
    location_city    TEXT NOT NULL DEFAULT '',
    location_lat     DOUBLE PRECISION,
    location_lng     DOUBLE PRECISION,
    path             JSONB NOT NULL DEFAULT '[]'::jsonb,  -- [[lat,lng],...]
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════════
-- 2. road_inspections — 巡检任务表
-- ═══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS road_inspections (
    inspection_id    TEXT PRIMARY KEY,
    segment_id       TEXT NOT NULL REFERENCES road_segments(id)

-- 2026-07-09: Add trajectory column for GPS track data
ALTER TABLE road_inspections ADD COLUMN IF NOT EXISTS trajectory JSONB DEFAULT '[]'::jsonb;,
    segment_name     TEXT NOT NULL DEFAULT '',
    date             TEXT NOT NULL DEFAULT '',         -- ISO date
    type             TEXT NOT NULL DEFAULT 'auto',     -- auto / drone / manual
    status           TEXT NOT NULL DEFAULT 'pending',  -- pending/in_progress/completed/cancelled
    disease_count    INTEGER NOT NULL DEFAULT 0,
    operator         TEXT NOT NULL DEFAULT '',
    method           TEXT NOT NULL DEFAULT 'vehicle',  -- vehicle / drone / manual
    inspector        TEXT,                             -- POST /inspections 创建者
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════════
-- 3. road_detections — AI 检测结果表
-- ═══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS road_detections (
    detection_id     TEXT PRIMARY KEY,
    segment_id       TEXT NOT NULL REFERENCES road_segments(id),
    disease_code     TEXT NOT NULL DEFAULT '',        -- JTG 5210 病害编码
    disease_name     TEXT NOT NULL DEFAULT '',
    severity         TEXT NOT NULL DEFAULT 'slight',   -- slight/moderate/severe/critical
    confidence       DOUBLE PRECISION,
    bbox             JSONB NOT NULL DEFAULT '[]'::jsonb, -- [x,y,w,h]
    stake_position   TEXT NOT NULL DEFAULT '',
    lane             INTEGER,
    annotation_status TEXT NOT NULL DEFAULT 'pending_spotcheck', -- pending_spotcheck/confirmed/rejected
    annotation_reviewer TEXT,
    annotation_note  TEXT,
    annotated_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════════
-- 4. road_annotations — 人工标注表
-- ═══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS road_annotations (
    annotation_id    TEXT PRIMARY KEY,
    detection_id     TEXT NOT NULL,
    segment_id       TEXT NOT NULL REFERENCES road_segments(id),
    disease_code     TEXT NOT NULL DEFAULT '',
    disease_name     TEXT NOT NULL DEFAULT '',
    severity         TEXT NOT NULL DEFAULT 'moderate',
    status           TEXT NOT NULL DEFAULT 'confirmed',
    reviewer         TEXT NOT NULL DEFAULT '',
    note             TEXT NOT NULL DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════════
-- 5. road_pci_history — PCI 历史趋势表
-- ═══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS road_pci_history (
    id               SERIAL PRIMARY KEY,
    segment_id       TEXT NOT NULL REFERENCES road_segments(id),
    pci_score        DOUBLE PRECISION NOT NULL,
    pci_level        TEXT NOT NULL,
    dr               DOUBLE PRECISION,                -- 破损率
    recorded_at      DATE NOT NULL DEFAULT CURRENT_DATE,
    source           TEXT NOT NULL DEFAULT 'computed', -- computed / manual
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ═══════════════════════════════════════════════════════════════
-- 6. road_funding — 资金面板表
-- ═══════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS road_funding (
    id               SERIAL PRIMARY KEY,
    year             INTEGER NOT NULL,
    annual_budget    DOUBLE PRECISION NOT NULL DEFAULT 0,   -- 年度预算（万元）
    executed_amount  DOUBLE PRECISION NOT NULL DEFAULT 0,   -- 已执行金额（万元）
    execution_rate   DOUBLE PRECISION,                      -- 执行率（应用层计算写入）
    gap_amount       DOUBLE PRECISION,                      -- 缺口金额（应用层计算写入）
    gap_warning      TEXT NOT NULL DEFAULT 'normal',        -- normal / alert / critical
    notes            TEXT NOT NULL DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(year)
);

-- ═══════════════════════════════════════════════════════════════
-- 索引 — 覆盖 ?province= / ?route_class= / ?surface_type= / ?status= 等筛选条件
-- ═══════════════════════════════════════════════════════════════

-- road_segments 索引
CREATE INDEX IF NOT EXISTS idx_road_seg_route_class ON road_segments(route_class);
CREATE INDEX IF NOT EXISTS idx_road_seg_surface_type ON road_segments(surface_type);
CREATE INDEX IF NOT EXISTS idx_road_seg_province ON road_segments(location_province);
CREATE INDEX IF NOT EXISTS idx_road_seg_pci_level ON road_segments(pci_level);
CREATE INDEX IF NOT EXISTS idx_road_seg_pci_score ON road_segments(pci_score DESC);

-- road_inspections 索引
CREATE INDEX IF NOT EXISTS idx_road_ins_segment ON road_inspections(segment_id);

-- 2026-07-09: Add trajectory column for GPS track data
ALTER TABLE road_inspections ADD COLUMN IF NOT EXISTS trajectory JSONB DEFAULT '[]'::jsonb;
CREATE INDEX IF NOT EXISTS idx_road_ins_status ON road_inspections(status);

-- road_detections 索引
CREATE INDEX IF NOT EXISTS idx_road_det_segment ON road_detections(segment_id);
CREATE INDEX IF NOT EXISTS idx_road_det_status ON road_detections(annotation_status);

-- road_annotations 索引
CREATE INDEX IF NOT EXISTS idx_road_ann_detection ON road_annotations(detection_id);
CREATE INDEX IF NOT EXISTS idx_road_ann_segment ON road_annotations(segment_id);

-- road_pci_history 索引
CREATE INDEX IF NOT EXISTS idx_road_pci_segment ON road_pci_history(segment_id);
CREATE INDEX IF NOT EXISTS idx_road_pci_date ON road_pci_history(segment_id, recorded_at DESC);
