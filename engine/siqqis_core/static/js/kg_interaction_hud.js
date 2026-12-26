// kg_interaction_hud.js — Extracted from settings_kg_page.js (ADR-0201)
// Interaction HUD preferences + graph stats rendering
// Closure deps bridged via window._kgShared
(function(window) {
    'use strict';
    var S = window._kgShared;

    function bindKgInteractionHud() {
        var KG_INTERACTION_HUD_PREF_DEVICE_KEY = S.KG_INTERACTION_HUD_PREF_DEVICE_KEY, KG_INTERACTION_HUD_PREF_KEY = S.KG_INTERACTION_HUD_PREF_KEY, KG_INTERACTION_HUD_PREF_USER_KEY = S.KG_INTERACTION_HUD_PREF_USER_KEY, kgInteractionHudPrefs = S.kgInteractionHudPrefs;
        var canvas = document.getElementById('kg-map-canvas');
        var hud = document.getElementById('kg-interaction-hud');
        if (!canvas || !hud || canvas.dataset.kgInteractionHudBound === '1') return;
        canvas.dataset.kgInteractionHudBound = '1';
        function hudUserScope() {
            return String(
                window.CURRENT_USER_ID ||
                (document.body && (document.body.dataset.userId || document.body.dataset.username || document.body.dataset.user)) ||
                'anonymous'
            );
        }
        function hudDeviceScope() {
            var platform = (navigator.platform || 'unknown').toLowerCase().replace(/\s+/g, '_');
            var touch = navigator.maxTouchPoints > 0 ? 'touch' : 'mouse';
            return platform + '_' + touch;
        }
        function userScopedHudKey() {
            return S.KG_INTERACTION_HUD_PREF_USER_KEY + ':' + hudUserScope();
        }
        function deviceScopedHudKey() {
            return S.KG_INTERACTION_HUD_PREF_DEVICE_KEY + ':' + hudDeviceScope();
        }
        function readHudPrefs() {
            try {
                var savedRaw = localStorage.getItem(userScopedHudKey()) ||
                    localStorage.getItem(deviceScopedHudKey()) ||
                    localStorage.getItem(S.KG_INTERACTION_HUD_PREF_KEY) ||
                    '{}';
                var saved = JSON.parse(savedRaw);
                if (saved && typeof saved === 'object') {
                    S.kgInteractionHudPrefs.enabled = saved.enabled !== false;
                    S.kgInteractionHudPrefs.mode = ['auto', 'mouse', 'trackpad', 'minimal'].indexOf(saved.mode) >= 0 ? saved.mode : 'auto';
                }
            } catch (e) { /* ignore */ }
        }
        function saveHudPrefs() {
            try {
                localStorage.setItem(userScopedHudKey(), JSON.stringify(S.kgInteractionHudPrefs));
                localStorage.setItem(deviceScopedHudKey(), JSON.stringify(S.kgInteractionHudPrefs));
                localStorage.setItem(S.KG_INTERACTION_HUD_PREF_KEY, JSON.stringify(S.kgInteractionHudPrefs));
            } catch (e) { /* localStorage can be unavailable */ }
        }
        function currentHudMode() {
            if (S.kgInteractionHudPrefs.mode === 'auto') return S.kgInteractionHudAutoMode;
            return S.kgInteractionHudPrefs.mode;
        }
        function inferAutoMode(event) {
            if (!event || !window.KgInteractionController || !window.KgInteractionController.isTrackpadPanWheel) return;
            S.kgInteractionHudAutoMode = window.KgInteractionController.isTrackpadPanWheel(event) ? 'trackpad' : 'mouse';
        }
        function refreshHudState() {
            var effectiveMode = currentHudMode();
            hud.dataset.kgHudMode = effectiveMode;
            hud.classList.toggle('is-disabled', !S.kgInteractionHudPrefs.enabled);
            var chips = hud.querySelectorAll('[data-kg-hud-mode]');
            chips.forEach(function(btn) {
                var mode = btn.getAttribute('data-kg-hud-mode') || '';
                btn.classList.toggle('active', mode === S.kgInteractionHudPrefs.mode);
            });
            var title = hud.querySelector('.kg-interaction-hud-title');
            if (title) {
                var modeText = effectiveMode === 'trackpad' ? '触控板' : (effectiveMode === 'minimal' ? '精简' : '鼠标');
                title.textContent = '交互手势 · ' + modeText;
            }
            var toggle = hud.querySelector('[data-kg-hud-toggle]');
            if (toggle) {
                toggle.textContent = S.kgInteractionHudPrefs.enabled ? '关闭' : '开启';
                toggle.setAttribute('data-kg-hud-toggle', S.kgInteractionHudPrefs.enabled ? 'off' : 'on');
            }
        }
        readHudPrefs();
        refreshHudState();
        hud.addEventListener('click', function(event) {
            var modeBtn = event.target && event.target.closest ? event.target.closest('[data-kg-hud-mode]') : null;
            if (modeBtn) {
                S.kgInteractionHudPrefs.mode = modeBtn.getAttribute('data-kg-hud-mode') || 'auto';
                S.kgInteractionHudPrefs.enabled = true;
                saveHudPrefs();
                refreshHudState();
                return;
            }
            var toggleBtn = event.target && event.target.closest ? event.target.closest('[data-kg-hud-toggle]') : null;
            if (toggleBtn) {
                S.kgInteractionHudPrefs.enabled = !S.kgInteractionHudPrefs.enabled;
                saveHudPrefs();
                refreshHudState();
            }
        });
        var timer = null;
        function hideHud() {
            if (timer) window.clearTimeout(timer);
            timer = null;
            hud.classList.remove('is-visible');
        }
        function armHud() {
            if (!S.kgInteractionHudPrefs.enabled) return;
            hideHud();
            timer = window.setTimeout(function() {
                refreshHudState();
                hud.classList.add('is-visible');
            }, 3000);
        }
        canvas.addEventListener('mouseenter', armHud);
        canvas.addEventListener('mousemove', armHud);
        canvas.addEventListener('mouseleave', hideHud);
        canvas.addEventListener('mousedown', hideHud);
        canvas.addEventListener('wheel', function(event) {
            inferAutoMode(event);
            refreshHudState();
            hideHud();
        }, { passive: true });
        canvas.addEventListener('touchstart', hideHud, { passive: true });
    }

    function updateStats() {
        var graphData = S.graphData;
        var statNodes = document.getElementById('stat-nodes');
        var statEdges = document.getElementById('stat-edges');
        if (statNodes) statNodes.textContent = S.graphData.nodes.length;
        if (statEdges) statEdges.textContent = S.graphData.edges.length;
        var moduleCount = S.graphData.nodes.filter(function(n) {
            return (n.type || '').toLowerCase() === 'module';
        }).length;
        var statModules = document.getElementById('stat-modules');
        if (statModules) statModules.textContent = moduleCount;
    }

    function updateStatsFromSummary(sum) {
        if (!sum) return;
        var statNodes = document.getElementById('stat-nodes');
        var statEdges = document.getElementById('stat-edges');
        var statModules = document.getElementById('stat-modules');
        if (statNodes) statNodes.textContent = sum.node_count != null ? String(sum.node_count) : '—';
        if (statEdges) statEdges.textContent = sum.edge_count != null ? String(sum.edge_count) : '—';
        if (statModules) statModules.textContent = sum.module_count != null ? String(sum.module_count) : '—';
    }

    function renderNodes() {
        var displayKnowledgeName = S.displayKnowledgeName, escapeHtml = S.escapeHtml, getNodeIcon = S.getNodeIcon, nodeLabel = S.nodeLabel, typeLabel = S.typeLabel;
        var container = document.getElementById('nodes-container');
        if (!container) return;
        if (S.filteredNodes.length === 0) {
            container.innerHTML = '<div class="s-empty"><div class="s-empty-icon">○</div><div>暂无知识点</div></div>';
            return;
        }

        var html = S.filteredNodes.map(function(node) {
            var connections = S.graphData.edges.filter(function(e) {
                return e.source === node.id || e.target === node.id;
            }).length;

            return '<div class="s-row clickable">' +
                '<div class="s-row-icon">' + getNodeIcon(node.type) + '</div>' +
                '<div class="s-row-body">' +
                '<div class="s-row-label">' + escapeHtml(displayKnowledgeName(nodeLabel(node), typeLabel(node.type) + '知识点')) + '</div>' +
                '<div class="s-row-desc">' + escapeHtml(typeLabel(node.type)) + '</div>' +
                '</div>' +
                '<div class="s-row-value">' + connections + ' 连接</div>' +
                '</div>';
        }).join('');

        container.innerHTML = html;
    }

    function renderRelationships() {
        var displayKnowledgeName = S.displayKnowledgeName, escapeHtml = S.escapeHtml, getRelationshipBadge = S.getRelationshipBadge, nodeLabel = S.nodeLabel, typeLabel = S.typeLabel;
        var tbody = document.getElementById('relationships-tbody');
        if (!tbody) return;
        if (S.filteredEdges.length === 0) {
            tbody.innerHTML = '<tr><td colspan="3" style="text-align:center;padding:20px;color:#8c8c8c;">暂无关联关系</td></tr>';
            return;
        }

        // Show first 50 relationships
        var displayEdges = S.filteredEdges.slice(0, 50);
        var html = displayEdges.map(function(edge) {
            var sourceNode = S.graphData.nodes.find(function(n) { return n.id === edge.source; });
            var targetNode = S.graphData.nodes.find(function(n) { return n.id === edge.target; });
            var sourceName = sourceNode ? displayKnowledgeName(nodeLabel(sourceNode), typeLabel(sourceNode.type) + '知识点') : '来源知识点';
            var targetName = targetNode ? displayKnowledgeName(nodeLabel(targetNode), typeLabel(targetNode.type) + '知识点') : '目标知识点';
            var relType = edge.relation || edge.type || edge.relationship || 'unknown';

            return '<tr>' +
                '<td>' + escapeHtml(sourceName) + '</td>' +
                '<td>' + getRelationshipBadge(relType) + '</td>' +
                '<td>' + escapeHtml(targetName) + '</td>' +
                '</tr>';
        }).join('');

        if (S.filteredEdges.length > 50) {
            html += '<tr><td colspan="3" style="text-align:center;padding:12px;color:#8c8c8c;font-size:12px;">显示前 50 条，共 ' + S.filteredEdges.length + ' 条关系</td></tr>';
        }

        tbody.innerHTML = html;
    }

    // Public API
    window.KgInteractionHud = {
        bindKgInteractionHud: bindKgInteractionHud,
        updateStats: updateStats,
        updateStatsFromSummary: updateStatsFromSummary,
        renderNodes: renderNodes,
        renderRelationships: renderRelationships
    };
})(window);
