/**
 * kg_lens_path_evidence.js — S3 路径 + 证据镜头
 * 路径高亮（BFS 最短路）+ 证据侧抽屉（三铁律证据卡）可共存
 *
 * API:
 *   KgLensPathEvidence.highlightPath(pathNodeIds, pathEdgeKeys)
 *   KgLensPathEvidence.showEvidenceDrawer(nodes, containerId)
 *   KgLensPathEvidence.hideEvidenceDrawer()
 *   KgLensPathEvidence.destroy()
 *
 * 路径高亮直接操作 #kg-map-canvas SVG 元素上的 CSS class。
 * 证据侧抽屉挂载在 #kg-evidence-drawer（需模板提供此元素）。
 *
 * SSOT: docs/platform/KG_LENS_PATH_EVIDENCE_DESIGN.md
 * ADR:  ADR-0080-kg-all-lenses-full-chain
 */
(function (global) {
    'use strict';

    var _drawer = null;
    var _activePathIds = new Set();
    var _activeEdgeKeys = new Set();

    /* ── 路径高亮 ── */

    function highlightPath(pathNodeIds, pathEdgeKeys) {
        _activePathIds = new Set(pathNodeIds || []);
        _activeEdgeKeys = new Set(pathEdgeKeys || []);
        _applyHighlight();
    }

    function _applyHighlight() {
        var svg = document.getElementById('kg-map-canvas');
        if (!svg) return;
        svg.querySelectorAll('[data-node-id]').forEach(function (el) {
            var nid = el.getAttribute('data-node-id');
            el.classList.toggle('kg-path-node', _activePathIds.has(nid));
            el.classList.toggle('kg-path-dim', _activePathIds.size > 0 && !_activePathIds.has(nid));
        });
        svg.querySelectorAll('[data-edge-key]').forEach(function (el) {
            var ek = el.getAttribute('data-edge-key');
            el.classList.toggle('kg-path-edge', _activeEdgeKeys.has(ek));
            el.classList.toggle('kg-path-dim', _activeEdgeKeys.size > 0 && !_activeEdgeKeys.has(ek));
        });
    }

    function clearHighlight() {
        _activePathIds = new Set();
        _activeEdgeKeys = new Set();
        var svg = document.getElementById('kg-map-canvas');
        if (!svg) return;
        svg.querySelectorAll('.kg-path-node, .kg-path-dim, .kg-path-edge').forEach(function (el) {
            el.classList.remove('kg-path-node', 'kg-path-dim', 'kg-path-edge');
        });
    }

    /* ── 证据侧抽屉 ── */

    function showEvidenceDrawer(evidenceNodes, containerId) {
        var target = document.getElementById(containerId || 'kg-evidence-drawer');
        if (!target) {
            target = _createDrawer();
        }
        _drawer = target;
        var nodes = evidenceNodes || [];
        var html = '<div class="kg-ev-drawer-header"><b>证据节点（' + nodes.length + '）</b>' +
            '<button class="kg-ev-close" type="button" aria-label="关闭">×</button></div>' +
            '<div class="kg-ev-drawer-body">' +
            nodes.map(function (n) {
                var ti = n.three_iron_status || {};
                var badges = [
                    ti.traceable ? '✅ 可追溯' : '❌ 可追溯',
                    ti.verifiable ? '✅ 可验证' : '❌ 可验证',
                    ti.accountable ? '✅ 可问责' : '❌ 可问责'
                ].join(' ');
                return '<div class="kg-ev-card">' +
                    '<div class="kg-ev-card-title">' + _esc(n.display_name || n.label || n.id) + '</div>' +
                    '<div class="kg-ev-card-badges">' + badges + '</div>' +
                    (n.why_here ? '<div class="kg-ev-card-why">' + _esc(n.why_here) + '</div>' : '') +
                    '</div>';
            }).join('') + '</div>';
        target.innerHTML = html;
        target.hidden = false;
        var closeBtn = target.querySelector('.kg-ev-close');
        if (closeBtn) closeBtn.addEventListener('click', hideEvidenceDrawer);
    }

    function _createDrawer() {
        var d = document.createElement('div');
        d.id = 'kg-evidence-drawer';
        d.className = 'kg-evidence-drawer';
        d.hidden = true;
        var panel = document.querySelector('.kg-graph-panel') || document.body;
        panel.appendChild(d);
        return d;
    }

    function hideEvidenceDrawer() {
        if (_drawer) { _drawer.hidden = true; }
    }

    function _esc(s) {
        return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function destroy() {
        clearHighlight();
        hideEvidenceDrawer();
        if (_drawer && _drawer.id === 'kg-evidence-drawer' && _drawer.parentNode) {
            _drawer.parentNode.removeChild(_drawer);
        }
        _drawer = null;
    }

    global.KgLensPathEvidence = {
        highlightPath: highlightPath,
        clearHighlight: clearHighlight,
        showEvidenceDrawer: showEvidenceDrawer,
        hideEvidenceDrawer: hideEvidenceDrawer,
        destroy: destroy
    };

})(window);
