/**
 * kg_cockpit_engine.js — 驾驶台引擎公开接口扩展层
 *
 * 职责：
 *   - 在 settings_kg_page.js 内的 IIFE 初始化 window.KgCockpitEngine 之后，
 *     追加 DOM 级工具方法（不依赖 IIFE 内部状态）
 *   - 提供 KgCockpitEngine.rendererRegistry 最终绑定
 *   - 暴露 version / health check 接口供外部治理脚本查询
 *
 * 加载顺序：必须在 settings_kg_page.js 之后
 * SSOT: docs/platform/20260509_KG_COCKPIT_ENGINE_EXTRACTION_DESIGN.md
 *
 * MODIFY_CONDITIONS:
 *   新增导出方法 → 同步更新设计文档 §2 接口表
 *   热区半径变更 → 同步 20260509_KG_PERSISTENT_EXPANSION_HOTZONE_EDGES_DESIGN.md §2.3
 */
(function() {
    'use strict';

    // 等待 settings_kg_page.js 初始化完成后再扩展
    function extendCockpitEngine() {
        var engine = window.KgCockpitEngine;
        if (!engine) {
            // settings_kg_page.js 尚未运行，延迟 100ms 重试
            setTimeout(extendCockpitEngine, 100);
            return;
        }

        // ── 扩展：rendererRegistry 最终绑定 ──────────────────────────────────
        engine.rendererRegistry = window.KgRendererRegistry || engine.rendererRegistry;

        // ── 扩展：DOM 级工具（不依赖 IIFE 内部状态）────────────────────────
        engine.getExpandEdgesContainer = function() {
            return document.getElementById('kg-expand-edges-svg');
        };

        engine.getNodePopover = function() {
            return document.getElementById('kg-node-popover');
        };

        engine.getGraphPanel = function() {
            return document.querySelector('.kg-graph-panel');
        };

        // ── 扩展：健康度检查 ────────────────────────────────────────────────
        engine.healthCheck = function() {
            var ok = !!(
                document.getElementById('kg-expand-edges-svg') &&
                document.querySelector('.kg-graph-panel') &&
                window.KgRendererRegistry
            );
            return {
                ready: ok,
                expandLevel: engine.getExpandLevel ? engine.getExpandLevel() : 0,
                viewMode: engine.getViewMode ? engine.getViewMode() : 'unknown',
                renderers: window.KgRendererRegistry ? window.KgRendererRegistry.list() : []
            };
        };

        // ── 扩展：版本标记 ───────────────────────────────────────────────────
        engine.version = '1.0.0';
        engine._design_ssot = 'docs/platform/20260509_KG_COCKPIT_ENGINE_EXTRACTION_DESIGN.md';

        if (window.__KG_DEV__) {
            console.info('[KgCockpitEngine] v' + engine.version + ' extended. healthCheck:', engine.healthCheck());
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', extendCockpitEngine);
    } else {
        extendCockpitEngine();
    }
})();
