-- Migration 001: 证书与徽章系统
-- M6.3 Wave 1
-- 执行方式: DDL 独立文件，按需导入

-- 证书表
CREATE TABLE IF NOT EXISTS meiyu_certificates (
    id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(64) NOT NULL,
    pack_id VARCHAR(64) NOT NULL,
    template_id VARCHAR(32) DEFAULT 'default_v1',
    pdf_url TEXT NOT NULL,
    qr_code_url TEXT NOT NULL,
    issued_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    valid_until TIMESTAMP,
    INDEX idx_user (user_id),
    INDEX idx_pack (pack_id)
);

-- 用户徽章表
CREATE TABLE IF NOT EXISTS meiyu_badges (
    id INT AUTO_INCREMENT PRIMARY KEY,
    badge_id VARCHAR(64) NOT NULL,
    user_id VARCHAR(64) NOT NULL,
    title VARCHAR(128) NOT NULL,
    icon_url TEXT NOT NULL,
    description TEXT,
    unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uk_badge_user (badge_id, user_id),
    INDEX idx_user (user_id)
);

-- 徽章定义表
CREATE TABLE IF NOT EXISTS meiyu_badge_definitions (
    badge_id VARCHAR(64) PRIMARY KEY,
    title VARCHAR(128) NOT NULL,
    icon_url TEXT NOT NULL,
    description TEXT,
    unlock_condition JSON NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 初始徽章种子数据
INSERT IGNORE INTO meiyu_badge_definitions (badge_id, title, icon_url, description, unlock_condition) VALUES
('badge_7days_streak', '连续学习7天', '/static/img/badges/7days_streak.svg', '坚持就是胜利！连续7天在美育创学学习', '{"type":"streak","days":7}'),
('badge_perfect_score', '满分通过', '/static/img/badges/perfect_score.svg', '在任意课程中获得满分评价', '{"type":"score","threshold":100}'),
('badge_first_complete', '首次完成', '/static/img/badges/first_complete.svg', '完成第一节美育课程的学习', '{"type":"first_completion","count":1}'),
('badge_fast_learner', '快速学习者', '/static/img/badges/fast_learner.svg', '7天内完成5节课程', '{"type":"speed","lessons":5,"days":7}');
