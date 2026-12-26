/**
 * kg_lens_timeline.js — S4 时间线镜头
 * 横向时间轴，优先展示 time_event / decision / log_event 节点
 * 状态色映射：决策=蓝、日志=灰、时间事件=绿、其他=紫
 *
 * API:
 *   KgLensTimeline.init(containerId, nodes, edges, opts)
 *   KgLensTimeline.destroy()
 *   KgLensTimeline.showDiffDrawer(nodeA, nodeB)
 *   KgLensTimeline.isActive() → bool
 *
 * opts: { onNodeClick: fn(nodeId) }
 *
 * SSOT: docs/platform/KG_LENS_TIMELINE_DESIGN.md
 * ADR:  ADR-0080-kg-all-lenses-full-chain
 */
(function (global) {
    'use strict';

    var TYPE_PRIO = { time_event: 0, decision: 1, log_event: 2 };
    var TYPE_COLOR = { time_event: '#22c55e', decision: '#5f55d6', log_event: '#94a3b8', other: '#a855f7' };

    var _container = null;
    var _root = null;
    var _opts = {};
    var _nodes = [];

    var LANE_H = 72, NODE_W = 160, NODE_H = 52, MARGIN = 40;

    function _sortNodes(nodes) {
        var typed = nodes.map(function (n) {
            var t = n.type_token || n.type || 'other';
            return { node: n, prio: TYPE_PRIO[t] != null ? TYPE_PRIO[t] : 3, type: t };
        });
        typed.sort(function (a, b) {
            if (a.prio !== b.prio) return a.prio - b.prio;
            var ta = a.node.created_at || a.node.updated_at || '';
            var tb = b.node.created_at || b.node.updated_at || '';
            return ta < tb ? -1 : ta > tb ? 1 : 0;
        });
        return typed.map(function (d) { return d.node; });
    }

    function _render() {
        if (!_container || !_root) return;
        var sorted = _sortNodes(_nodes);
        var totalW = MARGIN * 2 + sorted.length * (NODE_W + 24);

        var html = '<div class="kg-tl-scroll" style="overflow-x:auto;overflow-y:hidden">' +
            '<svg width="' + totalW + '" height="' + (LANE_H + 60) + '">';

        // Axis line
        html += '<line x1="' + MARGIN + '" y1="' + (LANE_H / 2 + 26) + '" x2="' + (totalW - MARGIN) + '" y2="' + (LANE_H / 2 + 26) + '" stroke="#334155" stroke-width="2"/>';

        sorted.forEach(function (n, i) {
            var x = MARGIN + i * (NODE_W + 24);
            var y = 20;
            var t = n.type_token || n.type || 'other';
            var color = TYPE_COLOR[t] || TYPE_COLOR.other;
            var label = (n.display_name || n.label || n.id).slice(0, 20);
            var dateStr = (n.created_at || '').slice(0, 10) || '';

            // Connector dot
            html += '<circle cx="' + (x + NODE_W / 2) + '" cy="' + (LANE_H / 2 + 26) + '" r="5" fill="' + color + '"/>';

            // Card
            html += '<g class="kg-tl-node" data-node-id="' + n.id + '" style="cursor:pointer">' +
                '<rect x="' + x + '" y="' + y + '" width="' + NODE_W + '" height="' + NODE_H + '" rx="5" fill="#1e293b" stroke="' + color + '" stroke-width="1.5"/>' +
                '<text x="' + (x + 8) + '" y="' + (y + 18) + '" fill="' + color + '" font-size="11" font-weight="bold">' + t + '</text>' +
                '<text x="' + (x + 8) + '" y="' + (y + 33) + '" fill="#e2e8f0" font-size="11">' + _esc(label) + '</text>' +
                (dateStr ? '<text x="' + (x + 8) + '" y="' + (y + 47) + '" fill="#64748b" font-size="10">' + dateStr + '</text>' : '') +
                '</g>';
        });

        html += '</svg></div>';
        _root.innerHTML = html;

        _root.querySelectorAll('.kg-tl-node').forEach(function (el) {
            el.addEventListener('click', function () {
                var nid = el.getAttribute('data-node-id');
                if (_opts.onNodeClick) _opts.onNodeClick(nid);
            });
        });
    }

    function init(containerId, nodes, edges, opts) {
        destroy();
        _container = typeof containerId === 'string'
            ? document.getElementById(containerId)
            : containerId;
        if (!_container) return;
        _nodes = nodes || [];
        _opts = opts || {};

        _root = document.createElement('div');
        _root.className = 'kg-lens-timeline-root';
        _root.style.cssText = 'width:100%;height:100%;background:#0f172a;border-radius:6px;padding:12px;box-sizing:border-box';
        _container.appendChild(_root);
        _render();
    }

    function showDiffDrawer(nodeA, nodeB) {
        var drawerEl = document.getElementById('kg-timeline-diff-drawer');
        if (!drawerEl) {
            drawerEl = document.createElement('div');
            drawerEl.id = 'kg-timeline-diff-drawer';
            drawerEl.className = 'kg-timeline-diff-drawer';
            (_container || document.body).appendChild(drawerEl);
        }
        drawerEl.hidden = false;
        drawerEl.innerHTML = '<div class="kg-td-header"><b>快照对比</b>' +
            '<button class="kg-td-close" type="button">×</button></div>' +
            '<div class="kg-td-row">' +
            '<div class="kg-td-col"><b>' + _esc((nodeA && (nodeA.display_name || nodeA.id)) || 'A') + '</b></div>' +
            '<div class="kg-td-col"><b>' + _esc((nodeB && (nodeB.display_name || nodeB.id)) || 'B') + '</b></div>' +
            '</div>';
        drawerEl.querySelector('.kg-td-close').addEventListener('click', function () { drawerEl.hidden = true; });
    }

    function destroy() {
        if (_root && _root.parentNode) _root.parentNode.removeChild(_root);
        _root = null;
        _container = null;
        _nodes = [];
        var dd = document.getElementById('kg-timeline-diff-drawer');
        if (dd && dd.parentNode) dd.parentNode.removeChild(dd);
    }

    function isActive() { return !!_root; }

    function _esc(s) {
        return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    global.KgLensTimeline = { init: init, destroy: destroy, showDiffDrawer: showDiffDrawer, isActive: isActive };

})(window);
