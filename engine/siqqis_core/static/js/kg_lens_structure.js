/**
 * kg_lens_structure.js — S2 结构树镜头
 * 按 type_token 分层，竖向树状排布，[+][-] 折叠，双击下钻
 *
 * API:
 *   KgLensStructure.init(containerId, nodes, edges, opts)
 *   KgLensStructure.destroy()
 *   KgLensStructure.isActive() → bool
 *
 * opts: { onNodeClick: fn(nodeId), onNodeDblClick: fn(nodeId) }
 *
 * SSOT: docs/platform/KG_LENS_STRUCTURE_DESIGN.md
 * ADR:  ADR-0080-kg-all-lenses-full-chain
 */
(function (global) {
    'use strict';

    var TYPE_ORDER = [
        'feature', 'api', 'code_file', 'document', 'report',
        'decision', 'evidence', 'test', 'log_event', 'time_event'
    ];
    var TYPE_COLOR = {
        feature: '#5f55d6', api: '#22c55e', code_file: '#f59e0b',
        document: '#06b6d4', report: '#a855f7', decision: '#f97316',
        evidence: '#ef4444', test: '#84cc16', log_event: '#ec4899',
        time_event: '#14b8a6'
    };

    var _container = null;
    var _svg = null;
    var _nodes = [];
    var _edges = [];
    var _collapsed = {};
    var _opts = {};

    var NODE_W = 140, NODE_H = 36, H_GAP = 24, V_GAP = 56;

    function _typeKey(n) {
        return n.type_token || n.type || 'other';
    }

    function _buildTree(nodes) {
        var groups = {};
        TYPE_ORDER.forEach(function (t) { groups[t] = []; });
        nodes.forEach(function (n) {
            var k = _typeKey(n);
            if (!groups[k]) groups[k] = [];
            groups[k].push(n);
        });
        var tree = [];
        Object.keys(groups).forEach(function (type) {
            if (!groups[type].length) return;
            tree.push({ id: '__group__' + type, label: type, type: type, isGroup: true, children: groups[type] });
        });
        return tree;
    }

    function _layoutTree(tree) {
        var positioned = [];
        var x = 40, y = 40;
        tree.forEach(function (group) {
            var gx = x, gy = y;
            positioned.push({ id: group.id, label: group.label, type: group.type, isGroup: true, x: gx, y: gy });
            y += V_GAP;
            if (!_collapsed[group.id]) {
                var cx = gx + 40;
                group.children.forEach(function (node) {
                    positioned.push({
                        id: node.id,
                        label: (node.display_name || node.label || node.id).slice(0, 18),
                        type: group.type,
                        isGroup: false,
                        x: cx,
                        y: y,
                        raw: node
                    });
                    y += V_GAP;
                    cx += (cx > gx + 160) ? -80 : 0;
                });
            }
            y += H_GAP;
        });
        return positioned;
    }

    function _render() {
        if (!_container || !_svg) return;
        var tree = _buildTree(_nodes);
        var items = _layoutTree(tree);
        var maxY = items.reduce(function (m, it) { return Math.max(m, it.y + NODE_H + 20); }, 200);
        _svg.setAttribute('height', maxY);

        var html = [];
        items.forEach(function (it) {
            var color = TYPE_COLOR[it.type] || '#94a3b8';
            if (it.isGroup) {
                var collapsed = _collapsed[it.id];
                html.push(
                    '<g class="kg-st-group" data-group-id="' + it.id + '" transform="translate(' + it.x + ',' + it.y + ')" style="cursor:pointer">' +
                    '<rect width="200" height="' + NODE_H + '" rx="4" fill="' + color + '22" stroke="' + color + '" stroke-width="1.5"/>' +
                    '<text x="10" y="22" fill="' + color + '" font-size="13" font-weight="bold">' +
                    (collapsed ? '▶ ' : '▼ ') + it.label + '</text>' +
                    '</g>'
                );
            } else {
                html.push(
                    '<g class="kg-st-node" data-node-id="' + it.id + '" transform="translate(' + it.x + ',' + it.y + ')" style="cursor:pointer">' +
                    '<rect width="' + NODE_W + '" height="' + NODE_H + '" rx="4" fill="#1e293b" stroke="' + color + '" stroke-width="1"/>' +
                    '<text x="8" y="22" fill="#e2e8f0" font-size="11">' + it.label + '</text>' +
                    '</g>'
                );
            }
        });
        _svg.innerHTML = html.join('');

        _svg.querySelectorAll('.kg-st-group').forEach(function (el) {
            el.addEventListener('click', function () {
                var gid = el.getAttribute('data-group-id');
                _collapsed[gid] = !_collapsed[gid];
                _render();
            });
        });
        _svg.querySelectorAll('.kg-st-node').forEach(function (el) {
            el.addEventListener('click', function () {
                var nid = el.getAttribute('data-node-id');
                if (_opts.onNodeClick) _opts.onNodeClick(nid);
            });
            el.addEventListener('dblclick', function () {
                var nid = el.getAttribute('data-node-id');
                if (_opts.onNodeDblClick) _opts.onNodeDblClick(nid);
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
        _edges = edges || [];
        _opts = opts || {};
        _collapsed = {};

        _container.style.overflow = 'auto';
        _container.style.position = 'relative';

        _svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        _svg.setAttribute('width', '100%');
        _svg.setAttribute('height', '600');
        _svg.style.minWidth = '320px';
        _container.appendChild(_svg);
        _render();
    }

    function destroy() {
        if (_svg && _svg.parentNode) _svg.parentNode.removeChild(_svg);
        _svg = null;
        _container = null;
        _nodes = [];
        _edges = [];
        _collapsed = {};
    }

    function isActive() { return !!_svg; }

    global.KgLensStructure = { init: init, destroy: destroy, isActive: isActive };

})(window);
