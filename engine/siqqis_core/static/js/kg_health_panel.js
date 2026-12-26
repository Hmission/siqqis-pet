// ADR-0201 · KgHealthPanel — 健康面板 + 势能层 + 原因面板 + 上下文菜单 + 脉冲时间线
// 提取自 settings_kg_page.js: health cards + potential layer + reason panel + context menu + pulse timeline
(function(window) {
    'use strict';
    var S = window._kgShared;

    // ── RO 依赖（闭包只读别名） ── ADR-0201: 必须从 bridge S 赋值，否则为 undefined
    var escapeHtml = S.escapeHtml,
        displayKnowledgeName = S.displayKnowledgeName,
        nodeFallback = S.nodeFallback,
        renderKgMap = S.renderKgMap,
        setKgZoom = S.setKgZoom,
        kgFavToggle = S.kgFavToggle,
        getNodeIcon = S.getNodeIcon,
        getRelationshipBadge = S.getRelationshipBadge;
    // G6 fix · 2026-06-11：ADR-0201 拆分时遗漏的跨模块依赖
    //   mapNodeVisible → window.KgOrbitCube (kg_orbit_cube.js)
    //   resetKgLayout → window.KgMapLayout (kg_map_layout.js)
    //   这两个函数不是 _kgShared 的成员，而是各自模块的导出 API。
    //   懒包装而非加载时捕获：避免 kg_health_panel.js 先于 kg_orbit_cube.js / kg_map_layout.js 加载时永久 undefined。
    function mapNodeVisible(node) { return window.KgOrbitCube.mapNodeVisible(node); }
    function resetKgLayout() { return window.KgMapLayout.resetKgLayout(); }
    function updateSelectionContext() { return window.KgMapLayout.updateSelectionContext(); }
    function selectionLabel() { return window.KgMapLayout.selectionLabel(); }
    function selectedNodeNames() { return window.KgMapLayout.selectedNodeNames(); }

    // ════════════════════════════════════════════════
    // §1 Health Cards + Gate Overview
    // ════════════════════════════════════════════════
    function closeAllHealthCards() {
        ['kg-health-card-711', 'kg-nine-can-panel', 'kg-health-card-threeiron', 'kg-health-card-gate-overview'].forEach(function(id) {
            var el = document.getElementById(id);
            if (el) el.hidden = true;
        });
        ['kg-capsule-711', 'kg-capsule-ninecan', 'kg-capsule-threeiron', 'kg-capsule-gate-overview'].forEach(function(id) {
            var el = document.getElementById(id);
            if (el) el.classList.remove('active');
        });
    }

    function renderKgHealthCard711() {
        var body = document.getElementById('kg-health-card-711-body');
        if (!body) return;
        var nodes = (S.kgMapData && S.kgMapData.nodes) || [];
        var total = nodes.length || 1;
        var dims711 = ['自描述','自验证','自诊断','自愈','自组织','自进化','自编程','人在回路','党建引领'];
        var html = '<div class="kg-health-card-section">711 覆盖率（共 ' + total + ' 节点）</div>';
        dims711.forEach(function(dim) {
            var count = nodes.filter(function(n) {
                return (n.seven_eleven || []).indexOf(dim) >= 0 || n[dim] || (n.trust_gates && (n.trust_gates.satisfied || []).indexOf(dim) >= 0);
            }).length;
            var pct = Math.round(count / total * 100);
            var barClass = pct >= 70 ? '' : (pct >= 40 ? ' warn' : ' danger');
            html += '<div class="kg-health-card-row"><span class="kg-health-card-label">' + escapeHtml(dim) + '</span>' +
                '<div class="kg-health-card-bar-wrap"><div class="kg-health-card-bar' + barClass + '" style="width:' + pct + '%"></div></div>' +
                '<span class="kg-health-card-pct">' + pct + '%</span></div>';
        });
        body.innerHTML = html;
    }

    function renderKgHealthCardThreeIron() {
        var body = document.getElementById('kg-health-card-threeiron-body');
        if (!body) return;
        var nodes = (S.kgMapData && S.kgMapData.nodes) || [];
        var total = nodes.length || 1;
        var irons = ['可追溯','可验证','可问责'];
        var html = '<div class="kg-health-card-section">三铁律覆盖率（共 ' + total + ' 节点）</div>';
        irons.forEach(function(dim) {
            var nc = function(n) { return n.nine_can || {}; };
            var count = nodes.filter(function(n) {
                return (nc(n).satisfied || []).indexOf(dim) >= 0 || ((n.trust_gates || {}).satisfied || []).indexOf(dim) >= 0;
            }).length;
            var pct = Math.round(count / total * 100);
            var barClass = pct >= 70 ? '' : (pct >= 40 ? ' warn' : ' danger');
            html += '<div class="kg-health-card-row"><span class="kg-health-card-label">' + escapeHtml(dim) + '</span>' +
                '<div class="kg-health-card-bar-wrap"><div class="kg-health-card-bar' + barClass + '" style="width:' + pct + '%"></div></div>' +
                '<span class="kg-health-card-pct">' + pct + '%</span></div>';
        });
        body.innerHTML = html;
    }

    /* W13 四门总览胶囊 — preflight / raw_twin / atom_projection / entity_resolution */
    var _kgGateOverviewCache = null;
    function renderKgGateOverview() {
        var body = document.getElementById('kg-health-card-gate-overview-body');
        if (!body) return;
        body.innerHTML = '<div class="kg-health-card-section" style="color:#8c8c8c">加载中…</div>';
        if (_kgGateOverviewCache) {
            _renderGateOverviewBody(body, _kgGateOverviewCache);
            return;
        }
        var _engineTimeoutId;
        var _engineTimeoutPromise = new Promise(function(_, reject) {
            _engineTimeoutId = setTimeout(function() { reject(new Error('ENGINE_TIMEOUT')); }, 30000);
        });
        Promise.race([
            fetch(S.apiBase + '/api/monitor/knowledge-governance/graph?scope=settings&detail=engine')
                .then(function(res) { return res.ok ? res.json() : Promise.reject(res.status); }),
            _engineTimeoutPromise
        ]).then(function(data) {
            clearTimeout(_engineTimeoutId);
            _kgGateOverviewCache = data.gate_overview || null;
            _renderGateOverviewBody(body, _kgGateOverviewCache);
        }).catch(function() {
            clearTimeout(_engineTimeoutId);
            body.innerHTML = '<div class="kg-health-card-section" style="color:#8c8c8c">数据加载超时，请刷新重试</div>';
        });
    }

    function _renderGateOverviewBody(body, overview) {
        if (!overview) {
            body.innerHTML = '<div class="kg-health-card-section" style="color:#ef4444">暂无数据</div>';
            return;
        }
        var statusIcon = { 'pass': '✅', 'warn': '⚠️', 'fail': '❌', 'unknown': '❓' };
        // 便签机制：前端可观测性中文化 —— 状态标签中文映射
        var statusLabels = {
            'pass': '通过',
            'warn': '警告',
            'fail': '失败',
            'error': '错误',
            'unknown': '未知'
        };
        var gateLabels = {
            'preflight': '预检门禁',
            'raw_twin': '原始孪生',
            'atom_projection': '原子投影',
            'entity_resolution': '实体解析'
        };
        // 便签机制：API 返回 overall，兼容 overall_status
        var overallStatus = (overview.overall || overview.overall_status || 'unknown').toLowerCase();
        var overallIcon = statusIcon[overallStatus] || '❓';
        var zhOverall = statusLabels[overallStatus] || overview.overall || overview.overall_status || '未知';
        var html = '<div class="kg-health-card-section">总体状态：' + overallIcon + ' ' + escapeHtml(zhOverall) + '</div>';
        var gates = overview.gates || {};
        ['preflight','raw_twin','atom_projection','entity_resolution'].forEach(function(key) {
            var gate = gates[key] || {};
            var st = (gate.status || 'unknown').toLowerCase();
            var icon = statusIcon[st] || '❓';
            var label = gateLabels[key] || key;
            // 便签机制：API 返回 hint，兼容 detail
            var detail = (gate.hint || gate.detail) ? ' — ' + escapeHtml(String(gate.hint || gate.detail)) : '';
            // 使用中文状态标签，fallback 到原始值
            var zhStatus = statusLabels[st] || gate.status || '未知';
            html += '<div class="kg-health-card-row" style="align-items:flex-start">' +
                '<span class="kg-health-card-label" style="min-width:140px">' + escapeHtml(label) + '</span>' +
                '<span style="flex:1">' + icon + ' <b>' + escapeHtml(zhStatus) + '</b>' + escapeHtml(detail) + '</span>' +
                '</div>';
        });
        if (overview.schema) {
            html += '<div style="font-size:0.75em;color:#8c8c8c;margin-top:6px">架构版本：' + escapeHtml(overview.schema) + '</div>';
        }
        body.innerHTML = html;
    }

    function bindKgHealthCapsules() {
        var dimMap = {
            '711': { card: 'kg-health-card-711', render: renderKgHealthCard711 },
            'ninecan': { card: 'kg-nine-can-panel', render: function() { window.KgMapLayout.renderKgNineCanPanel(); } },
            'threeiron': { card: 'kg-health-card-threeiron', render: renderKgHealthCardThreeIron },
            'gate-overview': { card: 'kg-health-card-gate-overview', render: renderKgGateOverview }
        };
        ['711','ninecan','threeiron','gate-overview'].forEach(function(dim) {
            var capsule = document.getElementById('kg-capsule-' + dim);
            if (!capsule) return;
            if (capsule.getAttribute('data-bound') === '1') return;
            capsule.setAttribute('data-bound', '1');
            capsule.addEventListener('click', function() {
                var cfg = dimMap[dim];
                var card = document.getElementById(cfg.card);
                if (!card) return;
                var wasHidden = card.hidden;
                closeAllHealthCards();
                if (wasHidden) {
                    card.hidden = false;
                    cfg.render();
                    capsule.classList.add('active');
                }
            });
        });
        // 知识/治理视角切换按钮
        // 设计契约: docs/platform/20260509_KG_RENDERER_REGISTRY_COCKPIT_ENGINE_DESIGN.md §5
        var viewModeBtn = document.getElementById('kg-view-mode-btn');
        if (viewModeBtn && !viewModeBtn.getAttribute('data-bound')) {
            viewModeBtn.setAttribute('data-bound', '1');
            viewModeBtn.addEventListener('click', function() {
                var graphPanel = document.querySelector('.kg-graph-panel');
                var isGov = viewModeBtn.classList.contains('governance-mode');
                if (isGov) {
                    // 切回知识视角
                    viewModeBtn.classList.remove('governance-mode');
                    viewModeBtn.textContent = '📚 知识';
                    viewModeBtn.setAttribute('aria-label', '切换到治理视角');
                    if (graphPanel) {
                        graphPanel.classList.remove('kg-view-governance');
                        graphPanel.classList.add('kg-view-knowledge');
                    }
                } else {
                    // 切到治理视角
                    viewModeBtn.classList.add('governance-mode');
                    viewModeBtn.textContent = '🏛 治理';
                    viewModeBtn.setAttribute('aria-label', '切换到知识视角');
                    if (graphPanel) {
                        graphPanel.classList.add('kg-view-governance');
                        graphPanel.classList.remove('kg-view-knowledge');
                    }
                }
                // C4 fix · 切换视角后触发重绘，画布 SVG 节点采用对应着色规则
                if (typeof renderKgMap === 'function') renderKgMap(false);
            });
        }
        // close buttons for 711 and threeiron health cards
        document.querySelectorAll('.kg-health-card-close').forEach(function(btn) {
            if (btn.getAttribute('data-bound') === '1') return;
            btn.setAttribute('data-bound', '1');
            btn.addEventListener('click', function() {
                var dim = btn.getAttribute('data-kg-health-dim');
                if (!dim) return;
                var cfg = dimMap[dim];
                if (!cfg) return;
                var card = document.getElementById(cfg.card);
                if (card) card.hidden = true;
                var capsule = document.getElementById('kg-capsule-' + dim);
                if (capsule) capsule.classList.remove('active');
            });
        });
        // click outside closes all health cards
        document.addEventListener('click', function(e) {
            if (!e.target.closest('.kg-health-card') &&
                !e.target.closest('#kg-nine-can-panel') &&
                !e.target.closest('.kg-health-capsule')) {
                var anyOpen = ['kg-health-card-711','kg-nine-can-panel','kg-health-card-threeiron','kg-health-card-gate-overview'].some(function(id) {
                    var el = document.getElementById(id);
                    return el && !el.hidden;
                });
                if (anyOpen) closeAllHealthCards();
            }
        });
    }

    /* S3-LAYERS 图层切换 — 按 cluster 显/隐节点 */
    var kgLayerVisibility = {};   // cluster -> boolean (undefined = visible)
    var _kgLayerPotentialEnabled = false; // W5 势图层开关

    // ════════════════════════════════════════════════
    // §2 Potential Layer + Layer Menu
    // ════════════════════════════════════════════════
    function _kgReadPotentialPrefs() {
        try {
            if (!window.localStorage) return;
            var rawEnabled = localStorage.getItem(KG_POTENTIAL_ENABLED_LS_KEY);
            if (rawEnabled === '1') _kgLayerPotentialEnabled = true;
            var rawTension = localStorage.getItem(KG_POTENTIAL_TENSION_THRESHOLD_LS_KEY);
            if (rawTension) { var pt = parseFloat(rawTension); if (pt >= 0 && pt <= 1) _kgPotentialTensionThreshold = pt; }
            var rawCoherence = localStorage.getItem(KG_POTENTIAL_COHERENCE_THRESHOLD_LS_KEY);
            if (rawCoherence) { var pc = parseFloat(rawCoherence); if (pc >= 0 && pc <= 1) _kgPotentialCoherenceThreshold = pc; }
        } catch (e) {}
    }
    function _kgSavePotentialPrefs() {
        try {
            if (!window.localStorage) return;
            localStorage.setItem(KG_POTENTIAL_ENABLED_LS_KEY, _kgLayerPotentialEnabled ? '1' : '0');
            localStorage.setItem(KG_POTENTIAL_TENSION_THRESHOLD_LS_KEY, String(_kgPotentialTensionThreshold));
            localStorage.setItem(KG_POTENTIAL_COHERENCE_THRESHOLD_LS_KEY, String(_kgPotentialCoherenceThreshold));
        } catch (e) {}
    }
    _kgReadPotentialPrefs(); // restore on init
    var _kgPotentialColorScale = [        // 低势(蓝) → 高势(红) 5 档
        '#dbeafe', '#93c5fd', '#fde68a', '#fca5a5', '#ef4444'
    ];
    function _kgPotentialColor(v) {
        // W5 UX: threshold-interpolated color scale via sensitivity param
        if (v == null) return '#e5e7eb';
        var t = Math.max(0, Math.min(1, Number(v)));
        var sensitivity = _kgPotentialTensionThreshold || 0.5;
        // Map t through sensitivity: midpoint shifts with threshold
        var x = t / Math.max(sensitivity, 0.01);
        var r = Math.min(255, Math.round(255 * Math.min(1, Math.max(0, (x - 0.5) * 2))));
        var b = Math.min(255, Math.round(255 * Math.min(1, Math.max(0, (0.5 - x) * 2))));
        var g = Math.round(128 * (1 - Math.abs(x - 0.5) * 2));
        return 'rgb(' + r + ',' + Math.max(0, g) + ',' + b + ')';
    }
    // W6.x.3: index 优先 — 页面初始化零等待
    async function _kgPrefillPotentialCache() {
        try {
            var res = await fetch(S.apiBase + '/api/monitor/knowledge-governance/potential-index', {
                method: 'GET',
                headers: { 'Accept': 'application/json' }
            });
            if (!res.ok) return;
            var data = await res.json();
            if (data.states) {
                Object.keys(data.states).forEach(function(id) {
                    _kgPotentialCache[id] = data.states[id];
                });
            }
        } catch (_) {}
    }
    // W6.x.3: 预加载
    _kgPrefillPotentialCache();

    async function _kgFetchPotential(nodeIds) {
        var cached = _kgPotentialCache;
        var missing = nodeIds.filter(function(id) { return !cached[id]; });
        if (!missing.length) return;
        try {
            var res = await fetch(S.apiBase + '/api/monitor/knowledge-governance/potential-batch', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ node_ids: missing })
            });
            if (!res.ok) return;
            var data = await res.json();
            if (data.states) {
                Object.keys(data.states).forEach(function(id) { cached[id] = data.states[id]; });
            }
        } catch (_) {}
    }
    var CLUSTER_PALETTE = ['#5f55d6','#22c55e','#f59e0b','#ef4444','#06b6d4','#a855f7','#f97316','#84cc16','#ec4899','#14b8a6'];
    function kgLayerClusters() {
        var nodes = (S.kgMapData && S.kgMapData.nodes) || [];
        var seen = [];
        nodes.forEach(function(n) {
            var c = n.cluster || n.type_label || '其他';
            if (seen.indexOf(c) < 0) seen.push(c);
        });
        return seen;
    }
    function isNodeLayerVisible(node) {
        var c = node.cluster || node.type_label || '其他';
        return kgLayerVisibility[c] !== false;
    }
    function bindKgLayerMenu() {
        var btn = document.getElementById('kg-layer-btn');
        var menu = document.getElementById('kg-layer-menu');
        if (!btn || !menu) return;
        btn.addEventListener('click', function(e) {
            e.stopPropagation();
            // 图层修复 (2026-05-14): ReactFlow 接管后从 bridge 拉最新 nodes 同步 cluster
            if (window.__KG_STATE__ && typeof window.__KG_STATE__.getNodes === 'function') {
                var freshNodes = window.__KG_STATE__.getNodes();
                if (freshNodes && freshNodes.length) { S.kgMapData.nodes = freshNodes; }
            }
            var clusters = kgLayerClusters();
            menu.innerHTML = clusters.map(function(c, i) {
                var checked = kgLayerVisibility[c] !== false;
                var color = CLUSTER_PALETTE[i % CLUSTER_PALETTE.length];
                return '<label class="kg-layer-menu-item"><input type="checkbox" data-cluster="' + escapeHtml(c) + '"' + (checked ? ' checked' : '') + '><span class="kg-layer-dot" style="background:' + color + '"></span>' + escapeHtml(c) + '</label>';
            }).join('') +
            '<div style="border-top:1px solid rgba(216,213,206,.7);margin:4px 0"></div>' +
            '<label class="kg-layer-menu-item" style="font-weight:600;color:#5f55d6"><input type="checkbox" id="kg-layer-fav-only"> ★ 仅显示收藏</label>' +
            '<div style="border-top:1px solid rgba(216,213,206,.7);margin:4px 0"></div>' +
            '<label class="kg-layer-menu-item" style="font-weight:600;color:#dc2626"><input type="checkbox" id="kg-layer-potential-toggle"' + (_kgLayerPotentialEnabled ? ' checked' : '') + '> 🌡 势图层</label>' +
            '<div class="kg-potential-slider-group">' +
            '<label><span>张力敏度</span><input type="range" id="kg-potential-tension-slider" min="0" max="1" step="0.05" value="' + _kgPotentialTensionThreshold.toFixed(2) + '"><span class="val" id="kg-potential-tension-val">' + _kgPotentialTensionThreshold.toFixed(2) + '</span></label>' +
            '<label><span>相干敏度</span><input type="range" id="kg-potential-coherence-slider" min="0" max="1" step="0.05" value="' + _kgPotentialCoherenceThreshold.toFixed(2) + '"><span class="val" id="kg-potential-coherence-val">' + _kgPotentialCoherenceThreshold.toFixed(2) + '</span></label>' +
            '</div>';
            menu.classList.toggle('open');
            menu.querySelectorAll('input[data-cluster]').forEach(function(chk) {
                chk.addEventListener('change', function() {
                    kgLayerVisibility[chk.getAttribute('data-cluster')] = chk.checked;
                    renderKgMap(false);
                });
            });
            var favChk = menu.querySelector('#kg-layer-fav-only');
            if (favChk) favChk.addEventListener('change', function() {
                window._kgLayerFavOnly = favChk.checked;
                renderKgMap(false);
            });
            var potChk = menu.querySelector('#kg-layer-potential-toggle');
            if (potChk) potChk.addEventListener('change', function() {
                _kgLayerPotentialEnabled = potChk.checked;
                _kgSavePotentialPrefs();
                if (_kgLayerPotentialEnabled) {
                    // 收集可见节点 ID，发起势能批查询
                    var visibleNodes = (S.kgMapData.nodes || []).filter(function(n) { return isNodeLayerVisible(n); });
                    var ids = visibleNodes.map(function(n) { return n.id; }).filter(Boolean);
                    _kgFetchPotential(ids).then(function() { renderKgMap(false); });
                }
                renderKgMap(false);
            });
            // W5 UX: threshold slider handlers
            var tensionSlider = menu.querySelector('#kg-potential-tension-slider');
            var coherenceSlider = menu.querySelector('#kg-potential-coherence-slider');
            function onThresholdChange() {
                _kgPotentialTensionThreshold = parseFloat(tensionSlider.value);
                _kgPotentialCoherenceThreshold = parseFloat(coherenceSlider.value);
                var tv = menu.querySelector('#kg-potential-tension-val');
                var cv = menu.querySelector('#kg-potential-coherence-val');
                if (tv) tv.textContent = _kgPotentialTensionThreshold.toFixed(2);
                if (cv) cv.textContent = _kgPotentialCoherenceThreshold.toFixed(2);
                _kgSavePotentialPrefs();
                renderKgMap(false);
            }
            if (tensionSlider) tensionSlider.addEventListener('input', onThresholdChange);
            if (coherenceSlider) coherenceSlider.addEventListener('input', onThresholdChange);
        });
        document.addEventListener('click', function(e) {
            if (!e.target.closest('#kg-layer-wrap') && !e.target.closest('#kg-layer-btn')) menu.classList.remove('open');
        });
    }

    // ════════════════════════════════════════════════
    // §3 Reason Panel + Selection
    // ════════════════════════════════════════════════
    function bindKgReasonPanel() {
        document.addEventListener('click', function(event) {
            var btn = event.target && event.target.closest ? event.target.closest('.kg-reason-btn') : null;
            if (btn && !btn.classList.contains('loading')) {
                callKgReason(btn.getAttribute('data-reason-mode') || 'multi_analysis');
                return;
            }
            var closeBar = event.target && event.target.closest ? event.target.closest('#kg-reason-bar-close') : null;
            if (closeBar) { var bar = document.getElementById('kg-reason-bar'); if (bar) bar.hidden = true; return; }
            var closeDrawer = event.target && event.target.closest ? event.target.closest('#kg-reason-drawer-close') : null;
            if (closeDrawer) { var drawer = document.getElementById('kg-reason-drawer'); if (drawer) drawer.hidden = true; return; }
        });
    }

    function setNodeSelection(nodeId, event) {
        if (!nodeId) return;
        var mode = window.KgInteractionController.nodeSelectionMode({
            ctrlKey: !!(event && event.ctrlKey),
            shiftKey: !!(event && event.shiftKey)
        });
        if (mode === 'toggle') {
            if (S.kgMapSelectedIds.has(nodeId)) S.kgMapSelectedIds.delete(nodeId);
            else S.kgMapSelectedIds.add(nodeId);
        } else if (mode === 'add') {
            S.kgMapSelectedIds.add(nodeId);
        } else {
            S.kgMapSelectedIds = new Set([nodeId]);
        }
        updateSelectionContext();
        renderKgMap(false);
    }

    function clearKgSelection() {
        S.kgMapSelectedIds.clear();
        updateSelectionContext();
        renderKgMap(false);
    }

    function selectNodesInBox(box) {
        var minX = Math.min(box.x1, box.x2);
        var maxX = Math.max(box.x1, box.x2);
        var minY = Math.min(box.y1, box.y2);
        var maxY = Math.max(box.y1, box.y2);
        // ADR-0081 · 左键框选：support replace/add mode
        var mode = (box && box._mode) || 'replace';
        if (mode !== 'add') S.kgMapSelectedIds.clear();
        (S.kgMapData.nodes || []).filter(mapNodeVisible).slice(0, 56).forEach(function(node) {
            var p = S.kgMapPositions[node.id];
            if (p && p.x >= minX && p.x <= maxX && p.y >= minY && p.y <= maxY) {
                S.kgMapSelectedIds.add(node.id);
            }
        });
        updateSelectionContext();
    }


    // ════════════════════════════════════════════════
    // §4 Context Menu
    // ════════════════════════════════════════════════
    function promptKgAsk(text) {
        var input = document.getElementById('kg-ask-input');
        if (!input) return;
        input.value = text;
        submitKgAsk();
    }

    function hideContextMenu() {
        var menu = document.getElementById('kg-context-menu');
        if (menu) menu.hidden = true;
    }

    function showContextMenu(event, kind, payload) {
        var menu = document.getElementById('kg-context-menu');
        if (!menu) return;
        event.preventDefault();
        var node = payload && payload.node;
        var edge = payload && payload.edge;
        var options = [];
        if (kind === 'selection' && S.kgMapSelectedIds.size) {
            var names = selectedNodeNames().join('、') || selectionLabel();
            options = [
                { label: '进入选区切面', run: function() { enterKgSelectionSlice({ reason: '已用框选知识生成自定义切面。' }); } },
                { label: '钉住选区切面', run: function() { enterKgSelectionSlice({ announce: false }); pinKgSlice(); } },
                { label: '测选区关系', run: function() { enterKgPathSlice(Array.from(S.kgMapSelectedIds)); promptKgAsk('测选区关系路径：' + names); } },
                { label: '问这些知识', run: function() { promptKgAsk('解释这组选中的知识：' + names); } },
                { label: '查选区影响', run: function() { promptKgAsk('查选区影响：' + names); } },
                { label: '整理选区来源链', run: function() { promptKgAsk('整理选区来源链：' + names); } },
                { label: '清空选择', run: clearKgSelection }
            ];
        } else if (kind === 'node' && node) {
            var nodeName = displayKnowledgeName(node.label || node.id, '当前知识');
            var _isFav = kgFavSet().has(node.id);
            var _curDepth = S._kgUserDepthPref || 1;
            options = [
                { label: '展开节点切面', run: function() { enterKgNodeSlice(node, { reason: '已进入这个知识点的一跳/两跳街景切面。' }); } },
                { label: '钉住节点切面', run: function() { enterKgNodeSlice(node, { announce: false }); pinKgSlice(); } },
                { label: '节点街景', run: function() { enterKgNodeSlice(node, { reason: '节点街景会保留上下游关系，适合像地图街景一样局部探索。' }); } },
                { label: '— 展开邻域深度 —', isHeader: true },
                { label: '  1 跳' + (_curDepth === 1 ? ' ✓' : ''), run: function() { _kgSetDepthPref(1); expandNodeNeighborhood(node.id, 1); } },
                { label: '  2 跳' + (_curDepth === 2 ? ' ✓' : ''), run: function() { _kgSetDepthPref(2); expandNodeNeighborhood(node.id, 2); } },
                { label: '  3 跳' + (_curDepth === 3 ? ' ✓' : ''), run: function() { _kgSetDepthPref(3); expandNodeNeighborhood(node.id, 3); } },
                { label: '  6 跳 (进阶)' + (_curDepth === 6 ? ' ✓' : ''), run: function() { _kgSetDepthPref(6); expandNodeNeighborhood(node.id, 6); } },
                { label: '测到当前选区', run: function() { enterKgPathSlice([node.id].concat(Array.from(S.kgMapSelectedIds)).slice(0, 2)); } },
                { label: '测量距离', run: function() { startKgMeasureMode(node); } },
                { label: (_isFav ? '取消收藏 ★' : '收藏此节点 ☆'), run: function() { kgFavToggle(node.id); } },
                { label: '✏ 编辑此节点（治理式）', run: function() { openKgNodeEditModal(node); } },
                { label: '问这个知识', run: function() { promptKgAsk('解释知识：' + nodeName); } },
                { label: '查影响', run: function() { promptKgAsk('查影响：' + nodeName); } },
                { label: '查看来源链', run: function() { promptKgAsk('整理来源链：' + nodeName); } },
                { label: '标记待治理', run: function() { promptKgAsk('把这个知识纳入待治理预览：' + nodeName); } }
            ];
        } else if (kind === 'cube') {
            // ADR-0050 P66 · cube/环带右键菜单：「展开切面」「切到该面」「返回全景」「问谱该切面」
            var cubeFaceId = (payload && payload.faceId) || S.kgCubeActiveFace || 'content';
            var cubeSliceId = payload && payload.sliceId;
            var cubeFace = (S.kgPanoramaCube.dimensions || []).find(function(item) { return item.id === cubeFaceId; }) || {};
            var cubeFaceLabel = kgDynamicFaceLabel(cubeFace) || cubeFaceId;
            options = [];
            if (cubeSliceId && cubeSliceId !== 'all') {
                options.push({ label: '展开切面 · ' + cubeSliceId, run: function() { enterKgOnionDrillDown({ kind: 'slice', id: cubeSliceId }); } });
            } else {
                options.push({ label: '展开切面 · ' + cubeFaceLabel, run: function() { enterKgOnionDrillDown({ kind: 'face', id: cubeFaceId }); } });
            }
            options.push({ label: '切到该面 · ' + cubeFaceLabel, run: function() { setKgCubeOrientation(cubeFaceId, 'main'); } });
            options.push({ label: '返回全景', run: function() { setKgCubeOrientation('panorama', 'main'); handlePanoramaCubeSlice('all'); } });
            options.push({ label: '问谱该切面', run: function() { promptKgAsk('解释魔方面 · ' + cubeFaceLabel + (cubeSliceId && cubeSliceId !== 'all' ? '（切片：' + cubeSliceId + '）' : '')); } });
        } else if (kind === 'edge' && edge) {
            options = [
                { label: '测这段关系', run: function() { appendKgAskMessage('assistant', '<div class="kg-ask-card-title">测距 · 关系路径</div><div>已把这条边作为路径测距起点，问谱会优先追证据链。</div>'); promptKgAsk('测这条关系路径距离和证据：' + (edge.label || '关系路径')); } },
                { label: '解释关系', run: function() { promptKgAsk('解释这条关系：' + (edge.label || '关系路径')); } },
                { label: '查证据', run: function() { promptKgAsk('查这条关系的证据：' + (edge.label || '关系路径')); } },
                { label: '送确认', run: function() { promptKgAsk('把这条关系送入确认预览：' + (edge.label || '关系路径')); } }
            ];
        } else {
            options = [
                { label: '查看图钉收藏', run: function() { renderKgCurrentSliceCard(); appendKgAskMessage('assistant', '<div class="kg-ask-card-title">我的图钉</div><div>' + (S.kgPinnedSlices.length ? escapeHtml(S.kgPinnedSlices.map(function(item) { return item.title; }).join('、')) : '暂无钉住切面') + '</div>'); } },
                { label: '搜索当前图层', run: function() { promptKgAsk('在当前图层里查找关键知识和可展开切面'); } },
                { label: '重排图谱', run: function() { renderKgMap(true); } },
                { label: '还原布局', run: resetKgLayout },
                { label: '按主题聚簇', run: function() { window.filterKgMap('主题'); } },
                { label: '显示待确认', run: function() { window.filterKgMap('待确认'); } },
                { label: '显示训练边界', run: function() { window.filterKgMap('九可:可训练'); } }
            ];
        }
        menu.innerHTML = options.map(function(opt, index) {
            if (opt.isHeader) return '<div class="kg-menu-header">' + escapeHtml(opt.label) + '</div>';
            return '<button type="button" data-kg-menu-action="' + index + '">' + escapeHtml(opt.label) + '</button>';
        }).join('');
        menu.style.left = Math.min(event.clientX, window.innerWidth - 180) + 'px';
        menu.style.top = Math.min(event.clientY, window.innerHeight - 180) + 'px';
        menu.hidden = false;
        menu.querySelectorAll('[data-kg-menu-action]').forEach(function(btn) {
            btn.addEventListener('click', function() {
                hideContextMenu();
                var opt = options[Number(btn.getAttribute('data-kg-menu-action'))];
                if (opt && opt.run) opt.run();
            });
        });
    }


    // ════════════════════════════════════════════════
    // §5 Pulse Timeline
    // ════════════════════════════════════════════════
    function renderPulseTimeline(pulse) {
        var target = document.getElementById('kg-pulse-timeline');
        if (!target) return;
        var events = (pulse && pulse.events) || [];
        var projectedEvents = (S.kgEventProjection.events || []).slice(0, 2).map(function(event) {
            return {
                kind: event.event_type === 'constraint_violation' ? '约束事件' : '图谱事件',
                label: event.label || event.kind || '只读事件'
            };
        });
        var constraintSummary = (S.kgConstraintReport || {}).summary || {};
        if ((constraintSummary.hard_violation_count || constraintSummary.advisory_violation_count) !== undefined) {
            projectedEvents.push({
                kind: '约束报告',
                label: '硬阻断 ' + (constraintSummary.hard_violation_count || 0) + ' · 治理提醒 ' + (constraintSummary.advisory_violation_count || 0)
            });
        }
        var repairActions = (S.kgRepairCandidatePackage.actions || []);
        if (S.kgRepairCandidatePackage.schema) {
            projectedEvents.push({
                kind: '候选修复包',
                label: '候选 ' + repairActions.length + ' · 只预览，不写入知识事实'
            });
        }
        var repairEvents = (S.kgRepairEventStream.preview_events || []);
        if (S.kgRepairEventStream.schema) {
            projectedEvents.push({
                kind: '修复事件流',
                label: '预览 ' + repairEvents.length + ' · append-only 事件流'
            });
        }
        if (S.kgRepairExecutionPlan.schema) {
            projectedEvents.push({
                kind: '执行闸门',
                label: '可执行 ' + (S.kgRepairExecutionPlan.executable_count || 0) + ' · 阻断 ' + (S.kgRepairExecutionPlan.blocked_count || 0)
            });
        }
        if (S.kgRepairGovernanceBridge.schema) {
            projectedEvents.push({
                kind: '四门下钻',
                label: '影响 · 态势 · 守界 · 审批 已接入'
            });
        }
        if (S.kgSelfProgrammingProposalPackage.schema) {
            projectedEvents.push({
                kind: '自编程提案',
                label: '重复模式 ' + (S.kgSelfProgrammingProposalPackage.pattern_count || 0) + ' · 提案 ' + (S.kgSelfProgrammingProposalPackage.proposal_count || 0)
            });
        }
        events = events.concat(projectedEvents);
        if (!events.length) {
            target.innerHTML = '<div class="kg-timeline-item"><b>暂无事件</b>知识脉搏等待刷新。</div>';
            return;
        }
        target.innerHTML = events.slice(0, 4).map(function(event) {
            return '<div class="kg-timeline-item"><b>' + escapeHtml(event.kind || '事件') + '</b>' + escapeHtml(event.label || '') + '</div>';
        }).join('');
    }

    // P0-1 · 独立 loading overlay，永不触碰 #kg-map-canvas 的 innerHTML（防止摧毁 React 根）
    // V2 · AI Thinking 步骤可视化加载卡（浅色主题 · 2026-06-02）
    // ── Loading / Error / Schema 已提取 → kg_v2_chips_drawer.js (ADR-0201) ──

    // ── 公共 API ──
    window.KgHealthPanel = {
    closeAllHealthCards: closeAllHealthCards,
    renderKgHealthCard711: renderKgHealthCard711,
    renderKgHealthCardThreeIron: renderKgHealthCardThreeIron,
    renderKgGateOverview: renderKgGateOverview,
    _renderGateOverviewBody: _renderGateOverviewBody,
    bindKgHealthCapsules: bindKgHealthCapsules,
    _kgReadPotentialPrefs: _kgReadPotentialPrefs,
    _kgSavePotentialPrefs: _kgSavePotentialPrefs,
    _kgPotentialColor: _kgPotentialColor,
    _kgPrefillPotentialCache: _kgPrefillPotentialCache,
    _kgFetchPotential: _kgFetchPotential,
    kgLayerClusters: kgLayerClusters,
    isNodeLayerVisible: isNodeLayerVisible,
    bindKgLayerMenu: bindKgLayerMenu,
    bindKgReasonPanel: bindKgReasonPanel,
    setNodeSelection: setNodeSelection,
    clearKgSelection: clearKgSelection,
    selectNodesInBox: selectNodesInBox,
    promptKgAsk: promptKgAsk,
    hideContextMenu: hideContextMenu,
    showContextMenu: showContextMenu,
    renderPulseTimeline: renderPulseTimeline
    };
})(window);
