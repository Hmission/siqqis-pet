/*!
 * kg_cockpit_always_on.js · KG 画布常驻驾驶舱卡 SSOT
 * ----------------------------------------------------------
 * Owner: frontend-kg · WAVE-H Phase B (2026-05-14)
 *
 * 模块边界（契约）:
 *   - renderAlwaysOn(ctx) · 在 #kg-cockpit-always-on 渲染常驻切面卡
 *                           字段：切面ID / 节点数 / 所属面 / 九可缺口 / 钉/收藏/链接按钮
 *                           显示条件：faceFocus / sliceFocus；panorama 隐藏
 *
 * ctx 工厂由主文件 settings_kg_page.js 的 _kgCockpitCtx() 提供，
 * 向本模块注入 IIFE 私有变量与函数（见 docs/platform/793_KG_CANVAS_UI_SSOT.md §Phase B ctx 契约）。
 *
 * 命名空间: window.KgCockpit
 *
 * Phase B · 当前实现：函数体已物理迁入，主文件保留 1-line shim
 *
 * 设计 SSOT: docs/platform/KG_M4_COCKPIT_ALWAYSON_DESIGN_20260513.md
 * UI SSOT:   docs/platform/793_KG_CANVAS_UI_SSOT.md §模块化拆分
 */
(function() {
    'use strict';

    var KgCockpit = window.KgCockpit || {};

    /**
     * renderAlwaysOn(ctx)
     * ctx: { getTarget(), getCurrentSlice(), getActiveFace(), getMapData(),
     *        buildPanoramaSlice(data), findPinnedSlice(id), pinKindOf(item), escapeHtml(str) }
     */
    KgCockpit.renderAlwaysOn = function(ctx) {
        var target = ctx.getTarget();
        if (!target) return;
        var mapData = ctx.getMapData();
        var slice = ctx.getCurrentSlice() || ctx.buildPanoramaSlice(mapData);
        var kindLabel = '';
        switch (slice.kind) {
            case 'node':      kindLabel = '节点切面'; break;
            case 'selection': kindLabel = '选区切面'; break;
            case 'path':      kindLabel = '路径切面'; break;
            case 'map-onion': kindLabel = '画布剥洋葱'; break;
            default:          kindLabel = '全景切面'; break;
        }
        var activeFace = ctx.getActiveFace();
        var faceLabel = (activeFace && activeFace !== 'panorama') ? activeFace : '';
        var existing = ctx.findPinnedSlice(slice.id);
        var pinned    = !!existing && ctx.pinKindOf(existing) === 'pin';
        var favorited = !!existing && ctx.pinKindOf(existing) === 'favorite';
        var gapCount = 0;
        if (slice.nodes && slice.nodes.length) {
            slice.nodes.forEach(function(n) {
                if (n && n.trust_gates && n.trust_gates.missing && n.trust_gates.missing.length) gapCount++;
            });
        }
        var esc = ctx.escapeHtml;
        var gapHtml = gapCount > 0
            ? '<span class="kg-cockpit-gap-flag">九可缺口 ' + gapCount + '</span>'
            : '<span class="kg-cockpit-gap-flag clean">九可齐</span>';
        var metaHtml =
            '<div class="kg-cockpit-meta">' +
            '<span class="kg-cockpit-slice-kind">'   + esc(kindLabel)                          + '</span>' +
            '<span class="kg-cockpit-slice-title">'  + esc(slice.title || '当前切面')           + '</span>' +
            '<span class="kg-cockpit-slice-metric">知识 ' + esc(String(slice.nodeCount || 0))  + '</span>' +
            '<span class="kg-cockpit-slice-id" title="' + esc(slice.id || '') + '">'           + esc(slice.id && slice.id !== 'panorama' ? slice.id : '全景') + '</span>' +
            (faceLabel ? '<span class="kg-cockpit-slice-metric">面 ' + esc(faceLabel) + '</span>' : '') +
            gapHtml +
            '</div>';
        var actionsHtml =
            '<div class="kg-cockpit-actions">' +
            '<button class="kg-cockpit-btn" type="button" data-kg-slice-action="pin" aria-pressed="' + (pinned ? 'true' : 'false') + '">'       + (pinned     ? '📌 已钉'   : '📌 钉住') + '</button>' +
            '<button class="kg-cockpit-btn kg-cockpit-btn-fav" type="button" data-kg-slice-action="favorite" aria-pressed="' + (favorited ? 'true' : 'false') + '">' + (favorited ? '⭐ 已收藏' : '☆ 收藏')  + '</button>' +
            '<button class="kg-cockpit-btn" type="button" data-kg-slice-action="copy-link" title="复制本切面永久链接">🔗 链接</button>' +
            '</div>';
        target.innerHTML = metaHtml + actionsHtml;
    };

    KgCockpit._meta = {
        owner: 'kg_cockpit_always_on.js',
        phase: 'B',
        wave: 'WAVE-H',
        ssot: 'docs/platform/KG_M4_COCKPIT_ALWAYSON_DESIGN_20260513.md'
    };

    window.KgCockpit = KgCockpit;
})();
