/*!
 * kg_dist_measure.js · KG 画布测距能力 SSOT
 * ----------------------------------------------------------
 * Owner: frontend-kg · WAVE-H Phase B (2026-05-14)
 *
 * 模块边界（契约）:
 *   - start(node, ctx)     · 进入测距模式：选起点；后续双击节点完成测量
 *   - complete(nodeB, ctx) · 收尾测量：计算最短路径（BFS）+ 渲染结果卡 + 退出模式
 *   - cancel(ctx)          · 主动取消测距，清场
 *
 * ctx 工厂由主文件 settings_kg_page.js 的 _kgDistCtx() 提供，
 * 向本模块注入 IIFE 私有变量与函数（见 docs/platform/793_KG_CANVAS_UI_SSOT.md §Phase B ctx 契约）。
 *
 * 命名空间: window.KgDistMeasure
 *
 * Phase B · 当前实现：函数体已物理迁入，主文件保留 1-line shim
 *
 * 设计 SSOT: docs/platform/KG_M3_DIST_DESIGN_20260513.md
 * UI SSOT:   docs/platform/793_KG_CANVAS_UI_SSOT.md §模块化拆分
 */
(function() {
    'use strict';

    var KgDistMeasure = window.KgDistMeasure || {};

    /**
     * start(node, ctx)
     * ctx: { setMode(bool), setNodeA(node|null), clearSelected(), renderMap(),
     *        appendMsg(role, html), escapeHtml(str) }
     */
    KgDistMeasure.start = function(node, ctx) {
        if (!node || !node.id) return;
        ctx.setMode(true);
        ctx.setNodeA(node);
        ctx.clearSelected();
        ctx.renderMap();
        ctx.appendMsg('assistant',
            '<div class="kg-ask-card-title">测量距离 · 第一步</div>' +
            '<div>已选中起点 <b>' + ctx.escapeHtml(node.label || node.id) + '</b>，请双击另一个节点作为终点。</div>' +
            '<div style="margin-top:6px;"><button type="button" class="kg-ask-action-btn" onclick="window.__kg_cancelMeasure()">取消测距</button></div>'
        );
    };

    /**
     * complete(nodeB, ctx)
     * ctx: { getNodeA(), setMode(bool), setNodeA(node|null), getAllNodes(), getAllEdges(),
     *        measureShortestPath(nodes, edges, aId, bId), findNode(id),
     *        renderMap(), appendMsg(role, html), escapeHtml(str) }
     */
    KgDistMeasure.complete = function(nodeB, ctx) {
        var nodeA = ctx.getNodeA();
        if (!nodeA || !nodeB || !nodeB.id) return;
        if (nodeA.id === nodeB.id) {
            ctx.appendMsg('assistant',
                '<div class="kg-ask-card-title">测量距离 · 相同节点</div>' +
                '<div>起点和终点不能相同，请重新选择终点。</div>'
            );
            return;
        }
        var result = ctx.measureShortestPath(ctx.getAllNodes(), ctx.getAllEdges(), nodeA.id, nodeB.id);
        var html = '<div class="kg-ask-card-title">测量距离 · 结果</div>';
        if (result.found && result.path.length >= 2) {
            html += '<div>起点: <b>' + ctx.escapeHtml(nodeA.label || nodeA.id) + '</b></div>';
            html += '<div>终点: <b>' + ctx.escapeHtml(nodeB.label || nodeB.id) + '</b></div>';
            html += '<div>跳数: <b>' + result.hops + '</b> 步</div>';
            html += '<div>路径: ' + result.path.map(function(id) {
                var n = ctx.findNode(id);
                return ctx.escapeHtml(n ? (n.label || n.id) : id);
            }).join(' → ') + '</div>';
            html += '<div style="margin-top:6px;"><button type="button" class="kg-ask-action-btn" onclick="window.__kg_exploreDistPath(\'' + ctx.escapeHtml(JSON.stringify(result.path).replace(/'/g, "\\'")) + '\')">探索此路径</button></div>';
        } else {
            html += '<div>起点 <b>' + ctx.escapeHtml(nodeA.label || nodeA.id) + '</b> 和 终点 <b>' + ctx.escapeHtml(nodeB.label || nodeB.id) + '</b> 之间未找到连通路径。</div>';
        }
        html += '<div style="margin-top:6px;"><button type="button" class="kg-ask-action-btn" onclick="window.__kg_cancelMeasure()">清除测距</button></div>';
        ctx.appendMsg('assistant', html);
        ctx.setMode(false);
        ctx.setNodeA(null);
        ctx.renderMap();
    };

    /**
     * cancel(ctx)
     * ctx: { setMode(bool), setNodeA(node|null), clearSelected(), renderMap(), appendMsg(role, html) }
     */
    KgDistMeasure.cancel = function(ctx) {
        ctx.setMode(false);
        ctx.setNodeA(null);
        ctx.clearSelected();
        ctx.renderMap();
        ctx.appendMsg('assistant', '<div class="kg-ask-card-title">测距已取消</div>');
    };

    KgDistMeasure._meta = {
        owner: 'kg_dist_measure.js',
        phase: 'B',
        wave: 'WAVE-H',
        ssot: 'docs/platform/KG_M3_DIST_DESIGN_20260513.md'
    };

    window.KgDistMeasure = KgDistMeasure;
})();
