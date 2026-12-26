/**
 * kg_lens_impact.js — S5 影响辐射镜头
 * 从焦点节点出发 BFS-2 展示影响传播，风险色标注（low/mid/high），影响链可折叠
 *
 * API:
 *   KgLensImpact.init(containerId, nodes, edges, opts)
 *   KgLensImpact.destroy()
 *   KgLensImpact.isActive() → bool
 *
 * opts: { focusId: string, onNodeClick: fn(nodeId) }
 *
 * 风险等级推断：
 *   depth=0 (焦点) → high (#ef4444)
 *   depth=1 → mid  (#f59e0b)
 *   depth=2 → low  (#22c55e)
 *
 * SSOT: docs/platform/KG_LENS_IMPACT_DESIGN.md
 * ADR:  ADR-0080-kg-all-lenses-full-chain
 */
(function (global) {
    'use strict';

    var RISK_COLOR = { high: '#ef4444', mid: '#f59e0b', low: '#22c55e', none: '#475569' };
    var RISK_LABEL = { high: 'HIGH', mid: 'MID', low: 'LOW', none: '' };

    var _container = null;
    var _svg = null;
    var _opts = {};

    function _bfs2(nodes, edges, focusId) {
        var nodeMap = {};
        nodes.forEach(function (n) { nodeMap[n.id] = n; });
        var depth = {};
        depth[focusId] = 0;
        var queue = [focusId];
        var i = 0;
        while (i < queue.length) {
            var cur = queue[i++];
            var d = depth[cur];
            if (d >= 2) continue;
            edges.forEach(function (e) {
                var nxt = null;
                if (e.source === cur && depth[e.target] == null) nxt = e.target;
                else if (e.target === cur && depth[e.source] == null) nxt = e.source;
                if (nxt && nodeMap[nxt]) { depth[nxt] = d + 1; queue.push(nxt); }
            });
        }
        return { nodeMap: nodeMap, depth: depth, order: queue };
    }

    function _riskForDepth(d) {
        if (d === 0) return 'high';
        if (d === 1) return 'mid';
        return 'low';
    }

    function _radialLayout(order, depth, cx, cy) {
        var positions = {};
        var byDepth = [[], [], []];
        order.forEach(function (id) {
            var d = depth[id] || 0;
            if (d <= 2) byDepth[d].push(id);
        });
        byDepth[0].forEach(function (id) { positions[id] = { x: cx, y: cy }; });
        [80, 180].forEach(function (r, ri) {
            var ring = byDepth[ri + 1];
            ring.forEach(function (id, ni) {
                var angle = (2 * Math.PI * ni / ring.length) - Math.PI / 2;
                positions[id] = {
                    x: Math.round(cx + r * Math.cos(angle)),
                    y: Math.round(cy + r * Math.sin(angle))
                };
            });
        });
        return positions;
    }

    function _render(nodes, edges) {
        if (!_container || !_svg) return;
        var focusId = _opts.focusId;
        if (!focusId && nodes.length) focusId = nodes[0].id;
        if (!focusId) return;

        var result = _bfs2(nodes, edges, focusId);
        var W = _container.clientWidth || 600;
        var H = _container.clientHeight || 400;
        var cx = W / 2, cy = H / 2;

        _svg.setAttribute('width', W);
        _svg.setAttribute('height', H);

        var positions = _radialLayout(result.order, result.depth, cx, cy);
        var html = [];

        // Edges
        edges.forEach(function (e) {
            var ps = positions[e.source], pt = positions[e.target];
            if (!ps || !pt) return;
            html.push('<line x1="' + ps.x + '" y1="' + ps.y + '" x2="' + pt.x + '" y2="' + pt.y + '" stroke="#334155" stroke-width="1.5" opacity="0.6"/>');
        });

        // Nodes
        result.order.forEach(function (id) {
            var p = positions[id];
            if (!p) return;
            var n = result.nodeMap[id];
            if (!n) return;
            var d = result.depth[id] || 0;
            var risk = _riskForDepth(d);
            var color = RISK_COLOR[risk];
            var label = (n.display_name || n.label || n.id).slice(0, 14);
            var r = d === 0 ? 22 : (d === 1 ? 16 : 12);
            html.push(
                '<g class="kg-imp-node" data-node-id="' + id + '" style="cursor:pointer">' +
                '<circle cx="' + p.x + '" cy="' + p.y + '" r="' + r + '" fill="' + color + '33" stroke="' + color + '" stroke-width="' + (d === 0 ? 2.5 : 1.5) + '"/>' +
                '<text x="' + p.x + '" y="' + (p.y + r + 14) + '" text-anchor="middle" fill="#e2e8f0" font-size="10">' + _esc(label) + '</text>' +
                (RISK_LABEL[risk] ? '<text x="' + p.x + '" y="' + (p.y + 4) + '" text-anchor="middle" fill="' + color + '" font-size="9" font-weight="bold">' + RISK_LABEL[risk] + '</text>' : '') +
                '</g>'
            );
        });

        _svg.innerHTML = html.join('');
        _svg.querySelectorAll('.kg-imp-node').forEach(function (el) {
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
        _opts = opts || {};
        _container.style.position = 'relative';
        _container.style.background = '#0f172a';
        _container.style.borderRadius = '6px';

        _svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        _container.appendChild(_svg);
        _render(nodes || [], edges || []);
    }

    function destroy() {
        if (_svg && _svg.parentNode) _svg.parentNode.removeChild(_svg);
        _svg = null;
        _container = null;
        _opts = {};
    }

    function isActive() { return !!_svg; }

    function _esc(s) {
        return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    global.KgLensImpact = { init: init, destroy: destroy, isActive: isActive };

})(window);
