// ADR-0201: kg_map_layout.js — Map Layout + Navigation + Selection + Search + CanvasTools
// Extracted from settings_kg_page.js
(function(window) {
    'use strict';
    var S = window._kgShared;
    var         escapeHtml = S.escapeHtml,
                displayKnowledgeName = S.displayKnowledgeName,
                enterKgPathSlice = S.enterKgPathSlice,
                renderKgCanvasStrategy = S.renderKgCanvasStrategy,
                renderKgViewLensBar = S.renderKgViewLensBar,
                openKgGovernanceQueue = S.openKgGovernanceQueue,
                queueItems = S.queueItems,
                handleKgQueueAction = S.handleKgQueueAction,
                renderKgMap = S.renderKgMap,
                kgFindNode = S.kgFindNode;

    var KG_TYPE_ICON_MAP = {
        /* 后端真实 type 值 */
        code_unit: 'C', doc: 'D', node_type: 'N', module: 'M', config: 'G',
        /* 产品概念类型 */
        feature: 'F', api: 'A', code_file: 'C', document: 'D',
        report: 'R', decision: '★', evidence: 'E', test: 'T',
        log_event: 'L', time_event: '⊙',
        /* M5 · 26 种机器语义类型（WAVE-E · 2026-05-14）*/
        /* 实体类 */
        entity_person: '人', entity_org: '组', entity_system: 'S',
        entity_document: '文', entity_concept: '概',
        /* 关系类 */
        relation_causal: '因', relation_depends: '依', relation_flow: '流',
        relation_ref: '引', relation_equiv: '≡',
        /* 状态类 */
        state_active: '▶', state_dormant: '○', state_blocked: '✕',
        state_deprecated: '↓', state_candidate: '?',
        /* 治理类 */
        gov_rule: '则', gov_gate: '门', gov_audit: '审',
        gov_kpi: 'K', gov_risk: '⚠',
        /* 工程类 */
        eng_module: 'M', eng_api: 'A', eng_data: 'D',
        eng_test: 'T', eng_config: '⚙', eng_event: 'E'
    };
    /* 后端真实 type → CSS data-type key（显色用）；M5 语义类型映射到自身 */
    var KG_TYPE_CSS_MAP = {
        code_unit: 'code_file', doc: 'document', node_type: 'feature',
        module: 'api', config: 'report',
        /* M5 语义类型自映射 */
        entity_person: 'entity_person', entity_org: 'entity_org',
        entity_system: 'entity_system', entity_document: 'entity_document',
        entity_concept: 'entity_concept',
        relation_causal: 'relation_causal', relation_depends: 'relation_depends',
        relation_flow: 'relation_flow', relation_ref: 'relation_ref',
        relation_equiv: 'relation_equiv',
        state_active: 'state_active', state_dormant: 'state_dormant',
        state_blocked: 'state_blocked', state_deprecated: 'state_deprecated',
        state_candidate: 'state_candidate',
        gov_rule: 'gov_rule', gov_gate: 'gov_gate', gov_audit: 'gov_audit',
        gov_kpi: 'gov_kpi', gov_risk: 'gov_risk',
        eng_module: 'eng_module', eng_api: 'eng_api', eng_data: 'eng_data',
        eng_test: 'eng_test', eng_config: 'eng_config', eng_event: 'eng_event'
    };
    // ADR-0201 lazy proxy: mapNodeVisible defined in kg_orbit_cube.js (loaded after this module)
    function mapNodeVisible(node) { return window.KgOrbitCube && window.KgOrbitCube.mapNodeVisible ? window.KgOrbitCube.mapNodeVisible(node) : true; }
    /* 优先级：semantic_type > type > type_label > cluster */
    function nodeTypeIcon(node) {
        if (node && node.semantic_type) {
            var sem = node.semantic_type.toLowerCase().replace(/\s+/g, '_');
            if (KG_TYPE_ICON_MAP[sem]) return KG_TYPE_ICON_MAP[sem];
        }
        var t = (node && (node.type || node.type_label || node.cluster || '').toLowerCase().replace(/\s+/g, '_')) || '';
        return KG_TYPE_ICON_MAP[t] || KG_TYPE_ICON_MAP[Object.keys(KG_TYPE_ICON_MAP).find(function(k){ return t.indexOf(k) >= 0; })] || '◦';
    }
    function nodeTypeKey(node) {
        if (node && node.semantic_type) {
            var sem = node.semantic_type.toLowerCase().replace(/\s+/g, '_');
            if (KG_TYPE_CSS_MAP[sem]) return KG_TYPE_CSS_MAP[sem];
            if (KG_TYPE_ICON_MAP[sem]) return sem;
        }
        var t = (node && (node.type || node.type_label || node.cluster || '').toLowerCase().replace(/\s+/g, '_')) || '';
        var exact = Object.keys(KG_TYPE_ICON_MAP).find(function(k){ return t === k; });
        if (exact) return KG_TYPE_CSS_MAP[exact] || exact;
        var partial = Object.keys(KG_TYPE_ICON_MAP).find(function(k){ return t.indexOf(k) >= 0; });
        if (partial) return KG_TYPE_CSS_MAP[partial] || partial;
        return '';
    }

    /* S3-FAV 收藏 localStorage */
    var KG_FAV_KEY = 'kg_fav_nodes';
    function kgFavSet() {
        try { return new Set(JSON.parse(localStorage.getItem(KG_FAV_KEY) || '[]')); } catch(e) { return new Set(); }
    }
    function kgFavSave(s) {
        try { localStorage.setItem(KG_FAV_KEY, JSON.stringify(Array.from(s))); } catch(e) {}
    }
    function kgFavToggle(nodeId) {
        var s = kgFavSet();
        if (s.has(nodeId)) { s.delete(nodeId); } else { s.add(nodeId); }
        kgFavSave(s);
        renderKgMap(false);
    }

    // ── M3-3 · 测距 DISTANCE ── [owner:kg_dist_measure.js · WAVE-H Phase B · 2026-05-14]
    // ctx 工厂：向 kg_dist_measure.js 注入 IIFE 私有变量与函数
    function _kgDistCtx() {
        return {
            setMode: function(v) { S.kgMeasureMode = v; },
            setNodeA: function(n) { S.kgMeasureNodeA = n; },
            getNodeA: function() { return S.kgMeasureNodeA; },
            clearSelected: function() { S.kgMapSelectedIds.clear(); },
            renderMap: function() { renderKgMap(false); },
            appendMsg: appendKgAskMessage,
            escapeHtml: escapeHtml,
            getAllNodes: function() { return S.kgMapData.nodes || []; },
            getAllEdges: function() { return S.kgMapData.edges || []; },
            measureShortestPath: function(nodes, edges, aId, bId) {
                var ctrl = window.__kgController__ || {};
                var fn = ctrl.measureShortestPath || function() { return { found: false, hops: 0, path: [], totalWeight: 0 }; };
                return fn(nodes, edges, aId, bId);
            },
            findNode: kgFindNode,
            enterPathSlice: enterKgPathSlice
        };
    }

    function startKgMeasureMode(node) { KgDistMeasure.start(node, _kgDistCtx()); }

    function completeKgMeasureMode(nodeB) { KgDistMeasure.complete(nodeB, _kgDistCtx()); }

    function cancelKgMeasureMode() { KgDistMeasure.cancel(_kgDistCtx()); }

    // Expose to HTML onclick
    window.__kg_cancelMeasure = cancelKgMeasureMode;
    window.__kg_exploreDistPath = function(pathJson) {
        try {
            var ids = JSON.parse(pathJson);
            if (ids && ids.length) {
                enterKgPathSlice(ids, { reason: '从测距结果加载路径切面。' });
            }
        } catch (e) {}
    };

    function mapGroupKey(node) {
        if (S.kgMapFilter === '主题') return node.type_label || node.cluster || '知识';
        if (S.kgMapFilter === '待确认') return node.state_label || '确认状态';
        if (S.kgMapFilter === 'all') return node.cluster || node.type_label || '知识';
        if (S.kgMapFilter === '711') return '711 治理';
        if (S.kgMapFilter === '九可') return '九可';
        if (S.kgMapFilter === '三铁律') return '三铁律';
        return S.kgMapFilter;
    }

    function mapGroupCenters(nodes) {
        var keys = [];
        nodes.forEach(function(node) {
            var key = mapGroupKey(node);
            if (keys.indexOf(key) === -1) keys.push(key);
        });
        var centers = {};
        var cx = 600;
        var cy = 360;
        var radius = keys.length <= 1 ? 0 : 230;
        keys.forEach(function(key, idx) {
            var angle = Math.PI * 2 * idx / Math.max(1, keys.length) - Math.PI / 2;
            centers[key] = { x: cx + Math.cos(angle) * radius, y: cy + Math.sin(angle) * radius };
        });
        return centers;
    }

    function ensureMapPositions(nodes) {
        loadPersistedKgMapPositions();
        nodes.forEach(function(node, idx) {
            if (!S.kgMapPositions[node.id]) {
                var seed = node.layout || {};
                var angle = Math.PI * 2 * idx / Math.max(1, nodes.length) - Math.PI / 2;
                S.kgMapPositions[node.id] = {
                    x: Number(seed.x) || 600 + Math.cos(angle) * 220,
                    y: Number(seed.y) || 360 + Math.sin(angle) * 220,
                    vx: 0,
                    vy: 0
                };
            }
        });
    }

    function loadPersistedKgMapPositions() {
        if (S.kgMapPositionsLoaded) return;
        S.kgMapPositionsLoaded = true;
        try {
            var raw = localStorage.getItem(KG_MAP_LAYOUT_KEY);
            if (!raw) return;
            var saved = JSON.parse(raw);
            Object.keys(saved.positions || {}).forEach(function(nodeId) {
                var p = saved.positions[nodeId] || {};
                if (Number.isFinite(Number(p.x)) && Number.isFinite(Number(p.y))) {
                    S.kgMapPositions[nodeId] = {
                        x: Number(p.x),
                        y: Number(p.y),
                        vx: 0,
                        vy: 0,
                        userMoved: true
                    };
                }
            });
        } catch (e) { /* ignore bad local view state */ }
    }

    function persistKgMapPositions() {
        try {
            var positions = {};
            Object.keys(S.kgMapPositions).forEach(function(nodeId) {
                var p = S.kgMapPositions[nodeId];
                if (p && p.userMoved) positions[nodeId] = { x: Math.round(p.x), y: Math.round(p.y) };
            });
            localStorage.setItem(KG_MAP_LAYOUT_KEY, JSON.stringify({ positions: positions, saved_at: Date.now() }));
        } catch (e) { /* localStorage can be unavailable */ }
    }

    function resetKgLayout() {
        S.kgMapPositions = {};
        S.kgMapPositionsLoaded = true;
        S.kgMapSelectedIds.clear();
        try { localStorage.removeItem(KG_MAP_LAYOUT_KEY); } catch (e) { /* ignore */ }
        renderKgMap(true);
    }

    function runForceLayout(nodes, edges) {
        ensureMapPositions(nodes);
        var visibleIds = new Set(nodes.map(function(node) { return node.id; }));
        var centers = mapGroupCenters(nodes);
        var links = edges.filter(function(edge) { return visibleIds.has(edge.source) && visibleIds.has(edge.target); });
        // 预计算每个节点的视觉半径（圆圈 + 标签行高，单位 px）
        var nodeRadii = {};
        nodes.forEach(function(node) {
            var r = window.KgOrbitCube.nodeRadius(node);           // 圆圈半径 12~28
            nodeRadii[node.id] = r + 16;        // +16 含标签行高与 padding
        });
        for (var iter = 0; iter < 72; iter += 1) {
            nodes.forEach(function(a, i) {
                var pa = S.kgMapPositions[a.id];
                var ra = nodeRadii[a.id] || 28;
                for (var j = i + 1; j < nodes.length; j += 1) {
                    var b = nodes[j];
                    var pb = S.kgMapPositions[b.id];
                    var rb = nodeRadii[b.id] || 28;
                    var minDist = ra + rb + 4;           // 至少留 4px 间隙
                    var dx = pa.x - pb.x;
                    var dy = pa.y - pb.y;
                    var rawDist2 = dx * dx + dy * dy;
                    var minDist2 = minDist * minDist;
                    var dist2 = Math.max(minDist2, rawDist2);
                    var force = 900 / dist2;
                    var dist = Math.sqrt(dist2);
                    var fx = dx / dist * force;
                    var fy = dy / dist * force;
                    pa.vx += fx;
                    pa.vy += fy;
                    pb.vx -= fx;
                    pb.vy -= fy;
                }
            });
            links.forEach(function(link) {
                var ps = S.kgMapPositions[link.source];
                var pt = S.kgMapPositions[link.target];
                if (!ps || !pt) return;
                var dx = pt.x - ps.x;
                var dy = pt.y - ps.y;
                var dist = Math.max(1, Math.sqrt(dx * dx + dy * dy));
                var target = 120;
                var force = (dist - target) * 0.012;
                var fx = dx / dist * force;
                var fy = dy / dist * force;
                ps.vx += fx;
                ps.vy += fy;
                pt.vx -= fx;
                pt.vy -= fy;
            });
            nodes.forEach(function(node) {
                var p = S.kgMapPositions[node.id];
                if (p.fixed || p.userMoved) return;
                var center = centers[mapGroupKey(node)] || { x: 600, y: 360 };
                p.vx += (center.x - p.x) * 0.008;
                p.vy += (center.y - p.y) * 0.008;
                p.x = Math.max(40, Math.min(1160, p.x + p.vx));
                p.y = Math.max(40, Math.min(680, p.y + p.vy));
                p.vx *= 0.72;
                p.vy *= 0.72;
            });
        }
    }

    function clientToSvgPoint(svg, event) {
        var rect = svg.getBoundingClientRect();
        if (svg.createSVGPoint && svg.getScreenCTM) {
            var point = svg.createSVGPoint();
            point.x = event.clientX;
            point.y = event.clientY;
            var matrix = svg.getScreenCTM();
            if (matrix) {
                var transformed = point.matrixTransform(matrix.inverse());
                return { x: transformed.x, y: transformed.y };
            }
        }
        return {
            x: (event.clientX - rect.left) * 1200 / Math.max(1, rect.width),
            y: (event.clientY - rect.top) * 720 / Math.max(1, rect.height)
        };
    }

    function mapSvgPoint(svg, event) {
        var rootPoint = clientToSvgPoint(svg, event);
        return {
            x: (rootPoint.x - S.kgMapTransform.x) / S.kgMapTransform.scale,
            y: (rootPoint.y - S.kgMapTransform.y) / S.kgMapTransform.scale
        };
    }

    function applyMapTransform() {
        var group = document.getElementById('kg-map-viewport');
        if (group) {
            group.setAttribute('transform', 'translate(' + S.kgMapTransform.x + ' ' + S.kgMapTransform.y + ') scale(' + S.kgMapTransform.scale + ')');
        }
        applyKgNavigationScale();
        updateZoomLevel();
        renderMiniMap();
    }

    function applyKgNavigationPan(root) {
        var target = root || document.getElementById('kg-panorama-cube');
        if (!target) return;
        if (target.classList.contains('is-docked')) {
            target.style.setProperty('--kg-nav-pan-x', '0px');
            target.style.setProperty('--kg-nav-pan-y', '0px');
            return;
        }
        target.style.setProperty('--kg-nav-pan-x', Math.round(S.kgNavigationPan.x) + 'px');
        target.style.setProperty('--kg-nav-pan-y', Math.round(S.kgNavigationPan.y) + 'px');
    }

    function kgNavigationScale(root) {
        var cube = root || document.getElementById('kg-panorama-cube');
        if (cube && cube.classList.contains('is-docked')) return S.getKgDockScale();
        return Math.max(0.45, Math.min(2.8, S.kgMapTransform.scale || S.KG_NAVIGATION_DEFAULT_ZOOM));
    }

    function applyKgNavigationScale(root) {
        var target = root || document.getElementById('kg-panorama-cube');
        if (!target) return;
        target.style.setProperty('--kg-nav-scale', kgNavigationScale(target).toFixed(2));
        target.setAttribute('data-kg-center-locked', '1');
        target.setAttribute('data-kg-orbit-expansion', S.kgOrbitExpansion.toFixed(3));
        target.setAttribute('data-kg-current-slice-id', S.kgCurrentSlice && S.kgCurrentSlice.id ? S.kgCurrentSlice.id : 'panorama');
        if (target.classList.contains('is-docked')) {
            target.setAttribute('data-kg-dock-scale', S.kgDockScalePreset || S.KG_DOCK_SCALE_DEFAULT_PRESET);
        } else {
            target.removeAttribute('data-kg-dock-scale');
        }
        applyKgNavigationPan(target);
    }

    function applyKgNavigationZoomFactor(factor) {
        var nextScale = Math.max(0.45, Math.min(2.8, (S.kgMapTransform.scale || 1) * factor));
        S.kgMapTransform.x = 600 - (600 - S.kgMapTransform.x) * nextScale / (S.kgMapTransform.scale || 1);
        S.kgMapTransform.y = 360 - (360 - S.kgMapTransform.y) * nextScale / (S.kgMapTransform.scale || 1);
        S.kgMapTransform.scale = nextScale;
        applyMapTransform();
    }

    function expandKgPanoramaByWheel(deltaY) {
        var factor = window.KgInteractionController.navigationWheelZoomFactor(deltaY);
        applyKgNavigationZoomFactor(factor);
    }

    function scheduleKgNavigationWheelZoom(deltaY) {
        S.kgNavigationWheelDelta += deltaY;
        if (S.kgNavigationWheelFrame) return;
        S.kgNavigationWheelFrame = window.requestAnimationFrame(function() {
            var delta = S.kgNavigationWheelDelta;
            S.kgNavigationWheelDelta = 0;
            S.kgNavigationWheelFrame = 0;
            expandKgPanoramaByWheel(delta);
        });
    }

    function isKgTrackpadPanWheel(event) {
        return window.KgInteractionController.isTrackpadPanWheel(event);
    }

    function panKgViewportByWheel(svg, event) {
        event.preventDefault();
        var delta = window.KgInteractionController.wheelPanDelta(event);
        if (isKgPanoramaNavigationActive()) {
            S.kgNavigationPan.x -= delta.x;
            S.kgNavigationPan.y -= delta.y;
            applyKgNavigationPan();
            return;
        }
        S.kgMapTransform.x -= delta.x;
        S.kgMapTransform.y -= delta.y;
        applyMapTransform();
    }

    function applyKgMapWheelZoom(svg, event) {
        var rootPoint = clientToSvgPoint(svg, event);
        var anchor = {
            x: (rootPoint.x - S.kgMapTransform.x) / S.kgMapTransform.scale,
            y: (rootPoint.y - S.kgMapTransform.y) / S.kgMapTransform.scale
        };
        var nextScale = window.KgInteractionController.mapWheelZoomScale(S.kgMapTransform.scale, event.deltaY);
        S.kgMapTransform.x = rootPoint.x - anchor.x * nextScale;
        S.kgMapTransform.y = rootPoint.y - anchor.y * nextScale;
        S.kgMapTransform.scale = nextScale;
        applyMapTransform();
    }

    function isKgPanoramaNavigationActive() {
        var cube = document.getElementById('kg-panorama-cube');
        return !!(cube && !cube.hidden && cube.classList.contains('is-centered') && S.kgMapFilter === 'all');
    }

    function resetKgNavigationView() {
        S.kgNavigationZoom = S.KG_NAVIGATION_DEFAULT_ZOOM;
        S.kgNavigationPan = { x: 0, y: 0 };
        window.KgOrbitCube.resetKgOrbitExpansion();
        applyKgNavigationScale();
        window.KgOrbitCube.renderKgOrbitForActiveFace(document.getElementById('kg-panorama-cube'));
        updateZoomLevel();
    }

    // WAVE-G G3 (2026-05-14) · 与 resetKgNavigationView 100% 相同实现，合并为别名
    // 保留独立函数名供 fit 语义调用，但 SSOT 实现唯一
    function fitKgNavigationView() {
        return resetKgNavigationView();
    }

    function updateZoomLevel() {
        var level = document.getElementById('kg-zoom-level');
        var cube = document.getElementById('kg-panorama-cube');
        if (level) level.textContent = Math.round((cube && !cube.hidden ? kgNavigationScale(cube) : S.kgMapTransform.scale) * 100) + '%';
        var semantic = document.getElementById('kg-semantic-zoom-level');
        if (semantic) semantic.textContent = window.KgOrbitCube.currentSemanticZoomLevel();
    }

    function setKgZoom(nextScale) {
        // ADR-0205 · 全景模式缩放优先于 ReactFlow（修复全景缩放栏失效）
        if (isKgPanoramaNavigationActive()) {
            applyKgNavigationZoomFactor((nextScale || 1) / (S.kgMapTransform.scale || 1));
            return;
        }
        if (window.__KG_REACT_MOUNTED) {
            // ReactFlow 接管模式：桥接到 ReactFlow zoom API
            if (window.__KG_STATE__ && typeof window.__KG_STATE__.zoomTo === 'function') {
                window.__KG_STATE__.zoomTo(nextScale);
            }
            return;
        }
        var scale = Math.max(0.45, Math.min(2.8, nextScale));
        S.kgMapTransform.x = 600 - (600 - S.kgMapTransform.x) * scale / S.kgMapTransform.scale;
        S.kgMapTransform.y = 360 - (360 - S.kgMapTransform.y) * scale / S.kgMapTransform.scale;
        S.kgMapTransform.scale = scale;
        applyMapTransform();
    }

    function beginKgViewportPan(svg, event) {
        event.preventDefault();
        window.KgHealthPanel.hideContextMenu();
        var panoramaActive = isKgPanoramaNavigationActive();
        var panState = window.KgInteractionController.beginViewportPanState({
            panoramaActive: panoramaActive,
            clientX: event.clientX,
            clientY: event.clientY,
            navigationPan: S.kgNavigationPan,
            rootPoint: panoramaActive ? null : clientToSvgPoint(svg, event),
            mapTransform: S.kgMapTransform
        });
        S.kgInteractionMode = panState.mode;
        S.kgMapPanning = panState.panning;
        svg.classList.add('dragging');
    }

    function resetKgView() {
        S.kgMapTransform = { x: 0, y: 0, scale: 1 };
        S.kgNavigationZoom = S.KG_NAVIGATION_DEFAULT_ZOOM;
        S.kgNavigationPan = { x: 0, y: 0 };
        renderKgMap(false);
    }

    function resetKgSemanticFarView() {
        var farMax = window.KgOrbitCube.semanticZoomThreshold('far', 'max_scale', 0.72);
        // CI-002 · reset 下限对齐 lod_far_scale_below 防止远焦误判触发 panorama cube 遮挡 ReactFlow
        var lodMin = Number(S.kgMapRenderLimits.lod_far_scale_below) || 0.72;
        S.kgMapTransform = { x: 0, y: 0, scale: Math.max(lodMin, farMax * 0.86) };
        renderKgMap(false);
    }

    function fitKgView() {
        var nodes = (S.kgMapData.nodes || []).filter(mapNodeVisible).slice(0, 56);
        ensureMapPositions(nodes);
        if (!nodes.length) return resetKgView();
        var bounds = nodes.reduce(function(acc, node) {
            var p = S.kgMapPositions[node.id] || { x: 600, y: 360 };
            acc.minX = Math.min(acc.minX, p.x);
            acc.maxX = Math.max(acc.maxX, p.x);
            acc.minY = Math.min(acc.minY, p.y);
            acc.maxY = Math.max(acc.maxY, p.y);
            return acc;
        }, { minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity });
        var width = Math.max(1, bounds.maxX - bounds.minX + 180);
        var height = Math.max(1, bounds.maxY - bounds.minY + 160);
        // CI-002 · fit 下限对齐 lod_far_scale_below 防止远焦误判触发 panoram cube 遮挡 ReactFlow
        var lodMin = Number(S.kgMapRenderLimits.lod_far_scale_below) || 0.72;
        var scale = Math.max(lodMin, Math.min(2.2, Math.min(1200 / width, 720 / height)));
        S.kgMapTransform.scale = scale;
        S.kgMapTransform.x = 600 - ((bounds.minX + bounds.maxX) / 2) * scale;
        S.kgMapTransform.y = 360 - ((bounds.minY + bounds.maxY) / 2) * scale;
        applyMapTransform();
    }

    function centerKgViewOnSlice(slice) {
        if (!slice || slice.id === 'panorama') return;
        var nodes = (slice.nodes || []).filter(Boolean);
        if (!nodes.length && (slice.nodeIds || []).length) nodes = kgNodesByIds(slice.nodeIds, []);
        if (!nodes.length && slice.filter && slice.filter !== 'all') {
            nodes = (S.kgMapData.nodes || []).filter(function(node) { return window.KgOrbitCube.mapNodeMatchesFilter(node, slice.filter); }).slice(0, 24);
        }
        nodes = nodes.filter(function(node) { return node && node.id; }).slice(0, 36);
        if (!nodes.length) return;
        ensureMapPositions(nodes);
        var bounds = nodes.reduce(function(acc, node) {
            var p = S.kgMapPositions[node.id] || { x: 600, y: 360 };
            acc.minX = Math.min(acc.minX, p.x);
            acc.maxX = Math.max(acc.maxX, p.x);
            acc.minY = Math.min(acc.minY, p.y);
            acc.maxY = Math.max(acc.maxY, p.y);
            return acc;
        }, { minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity });
        if (!Number.isFinite(bounds.minX) || !Number.isFinite(bounds.minY)) return;
        var width = Math.max(180, bounds.maxX - bounds.minX + 180);
        var height = Math.max(160, bounds.maxY - bounds.minY + 160);
        var scale = Math.max(0.62, Math.min(1.65, Math.min(900 / width, 620 / height)));
        S.kgMapTransform.scale = scale;
        S.kgMapTransform.x = 600 - ((bounds.minX + bounds.maxX) / 2) * scale;
        S.kgMapTransform.y = 360 - ((bounds.minY + bounds.maxY) / 2) * scale;
    }

    function centerKgCurrentSliceAfterRender() {
        if (!S.kgCurrentSlice || S.kgCurrentSlice.id === 'panorama') return;
        centerKgViewOnSlice(S.kgCurrentSlice);
        applyMapTransform();
    }

    function renderMiniMap() {
        // CI-003 · 动态创建自定义 MiniMap 容器（ReactFlow 内置 MiniMap 仅作降级兜底）
        var mini = document.getElementById('kg-map-minimap');
        if (!mini) {
            var canvasParent = document.getElementById('kg-map-canvas');
            if (!canvasParent || !canvasParent.parentElement) return;
            var mmSVG = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
            mmSVG.setAttribute('id', 'kg-map-minimap');
            mmSVG.setAttribute('viewBox', '0 0 176 112');
            mmSVG.setAttribute('width', '176');
            mmSVG.setAttribute('height', '112');
            mmSVG.style.cssText = 'position:absolute;bottom:10px;right:10px;border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,0.15);z-index:10;pointer-events:auto;';
            canvasParent.parentElement.appendChild(mmSVG);
            mini = mmSVG;
            // 隐藏 ReactFlow 内置 MiniMap，避免与自定义 MiniMap 重叠
            var rfMini = document.querySelector('.react-flow__minimap');
            if (rfMini) rfMini.style.display = 'none';
        }
        var rfMini = document.querySelector('.react-flow__minimap');
        if (rfMini) rfMini.style.display = 'none';

        // In panorama mode the canvas has no knowledge-graph nodes to scatter across
        // the minimap. Instead we show a centred cube-indicator so the minimap always
        // correctly reflects "cube is in the middle of the screen".
        if (S.kgCubeActiveFace === 'panorama') {
            // minimap dimensions: 176 × 112 px (matches the SVG viewBox)
            var mmW = 176, mmH = 112;
            var cx = (mmW / 2).toFixed(1), cy = (mmH / 2).toFixed(1);
            // outer halo ring
            var halo = '<circle cx="' + cx + '" cy="' + cy + '" r="18" fill="none" stroke="#5f55d6" stroke-width="0.9" opacity="0.30"></circle>';
            // inner filled dot representing the cube
            var dot  = '<circle cx="' + cx + '" cy="' + cy + '" r="7" fill="#5f55d6" opacity="0.22"></circle>';
            // tiny cross-hair lines
            var xh   = '<line x1="' + (mmW / 2 - 12) + '" y1="' + cy + '" x2="' + (mmW / 2 + 12) + '" y2="' + cy + '" stroke="#5f55d6" stroke-width="0.8" opacity="0.38"></line>' +
                       '<line x1="' + cx + '" y1="' + (mmH / 2 - 8) + '" x2="' + cx + '" y2="' + (mmH / 2 + 8) + '" stroke="#5f55d6" stroke-width="0.8" opacity="0.38"></line>';
            // viewport indicator — use ReactFlow zoom when mounted, fallback to kgMapTransform
            var navScale = kgNavigationScale();
            var vpW = Math.max(16, Math.min(mmW - 8, (mmW - 8) / navScale));
            var vpH = Math.max(10, Math.min(mmH - 8, (mmH - 8) / navScale));
            var panOffX = (S.kgNavigationPan.x || 0) * (mmW / 1200);
            var panOffY = (S.kgNavigationPan.y || 0) * (mmH / 720);
            var vpX = Math.max(2, Math.min(mmW - vpW - 2, mmW / 2 - vpW / 2 + panOffX));
            var vpY = Math.max(2, Math.min(mmH - vpH - 2, mmH / 2 - vpH / 2 + panOffY));
            var vp   = '<rect x="' + vpX.toFixed(1) + '" y="' + vpY.toFixed(1) + '" width="' + vpW.toFixed(1) + '" height="' + vpH.toFixed(1) + '" rx="8" ry="8" fill="none" stroke="#5f55d6" stroke-width="1.0" opacity="0.45"></rect>';
            mini.innerHTML = '<rect x="0" y="0" width="' + mmW + '" height="' + mmH + '" fill="rgba(242,242,239,.72)"></rect>' +
                halo + dot + xh + vp;
            // G6 fix · 2026-06-11：全景模式小地图添加点击导航
            if (!mini.__kgPanoMiniMapBound) {
                mini.__kgPanoMiniMapBound = true;
                mini.addEventListener('click', function(e) {
                    var rect = mini.getBoundingClientRect();
                    var clickX = ((e.clientX - rect.left) / rect.width) * 1200;
                    var clickY = ((e.clientY - rect.top) / rect.height) * 720;
                    S.kgNavigationPan.x = 600 - clickX;
                    S.kgNavigationPan.y = 360 - clickY;
                    applyKgNavigationPan();
                });
            }
            return;
        }

        var nodes = (S.kgMapData.nodes || []).filter(mapNodeVisible).slice(0, 56);
        ensureMapPositions(nodes);
        var dots = nodes.map(function(node) {
            var p = S.kgMapPositions[node.id] || { x: 600, y: 360 };
            var active = (S.kgMapFocus && S.kgMapFocus.id === node.id) || S.kgAskFocusNodeIds.has(node.id);
            return '<circle cx="' + (p.x * 176 / 1200).toFixed(1) + '" cy="' + (p.y * 112 / 720).toFixed(1) + '" r="' + (active ? 2.7 : 1.8) + '" fill="' + (active ? '#5f55d6' : '#9b968c') + '" opacity="' + (active ? '0.9' : '0.58') + '"></circle>';
        }).join('');
        // 在 ReactFlow 接管模式下使用 ReactFlow viewport zoom，否则回退到 kgMapTransform
        var rfZoom = (window.__KG_REACT_MOUNTED && window.__KG_STATE__ && typeof window.__KG_STATE__.getZoom === 'function')
            ? window.__KG_STATE__.getZoom()
            : S.kgMapTransform.scale;
        var viewX = Math.max(0, Math.min(1200, -S.kgMapTransform.x / rfZoom));
        var viewY = Math.max(0, Math.min(720, -S.kgMapTransform.y / rfZoom));
        var viewW = Math.min(1200, 1200 / rfZoom);
        var viewH = Math.min(720, 720 / rfZoom);
        mini.innerHTML = '<rect x="0" y="0" width="176" height="112" fill="rgba(242,242,239,.72)"></rect>' +
            dots +
            '<rect x="' + (viewX * 176 / 1200).toFixed(1) + '" y="' + (viewY * 112 / 720).toFixed(1) + '" width="' + (viewW * 176 / 1200).toFixed(1) + '" height="' + (viewH * 112 / 720).toFixed(1) + '" rx="12" ry="12" fill="none" stroke="#5f55d6" stroke-width="1.2" opacity=".86"></rect>';
    }
    function selectionLabel() {
        var count = S.kgMapSelectedIds.size;
        return count ? ('已选 ' + count + ' 个知识点') : '当前没有选区';
    }

    function selectedNodeNames() {
        return (S.kgMapData.nodes || []).filter(function(node) {
            return S.kgMapSelectedIds.has(node.id);
        }).slice(0, 8).map(function(node) {
            return displayKnowledgeName(node.label || node.id, '知识点');
        });
    }

    function updateSelectionContext() {
        var title = document.querySelector('.kg-map-title-sub');
        renderKgCanvasStrategy();
        if (!title) return;
        if (S.kgMapSelectedIds.size) title.setAttribute('data-kg-selection', selectionLabel());
        else title.removeAttribute('data-kg-selection');
        renderKgReasonBar();
        applyKgClusterFocus();
    }

    /* S5-B 扇区聚焦微动效 — 选中节点所在 cluster 高亮，其余节点淡化 */
    function applyKgClusterFocus() {
        var svg = document.getElementById('kg-map-canvas');
        if (!svg) return;
        if (!S.kgMapSelectedIds.size) {
            svg.classList.remove('kg-map-cluster-focus');
            svg.querySelectorAll('.kg-map-node.cluster-focus').forEach(function(el) { el.classList.remove('cluster-focus'); });
            return;
        }
        var nodes = (S.kgMapData && S.kgMapData.nodes) || [];
        var selectedClusters = new Set();
        S.kgMapSelectedIds.forEach(function(id) {
            var n = nodes.find(function(x) { return String(x.id) === String(id); });
            if (n) selectedClusters.add(n.cluster || n.type_label || '');
        });
        svg.classList.add('kg-map-cluster-focus');
        svg.querySelectorAll('.kg-map-node').forEach(function(el) {
            var nodeId = el.getAttribute('data-node-id');
            var n = nodes.find(function(x) { return String(x.id) === String(nodeId); });
            var nc = n ? (n.cluster || n.type_label || '') : '';
            if (selectedClusters.has(nc) || S.kgMapSelectedIds.has(nodeId)) {
                el.classList.add('cluster-focus');
            } else {
                el.classList.remove('cluster-focus');
            }
        });
    }

    // ─────────────────────────────────────────────────────────
    // S6 推理引擎 · 九可·可推理落地
    // writer: callKgReason → POST /api/monitor/knowledge-governance/reason
    // reader: kg-reason-drawer
    // ─────────────────────────────────────────────────────────

    function renderKgReasonBar() {
        var bar = document.getElementById('kg-reason-bar');
        var lbl = document.getElementById('kg-reason-bar-label');
        if (!bar) return;
        var count = S.kgMapSelectedIds.size;
        if (count === 0) {
            bar.hidden = true;
            // ADR-20260714 · 联动问谱台badge
            if (typeof window.KgAskPanel !== 'undefined' && window.KgAskPanel.updateSelectionBadge) {
                window.KgAskPanel.updateSelectionBadge();
            }
            return;
        }
        bar.hidden = false;
        if (lbl) lbl.textContent = '已选 ' + count + ' 个节点';
        // ADR-20260714 · 联动问谱台badge
        if (typeof window.KgAskPanel !== 'undefined' && window.KgAskPanel.updateSelectionBadge) {
            window.KgAskPanel.updateSelectionBadge();
        }
    }

    function callKgReason(mode) {
        var nodeIds = Array.from(S.kgMapSelectedIds);
        if (!nodeIds.length) { showKgReasonResult({ error: '请先在图谱上选中节点（shift+click 或框选）' }, mode); return; }
        var drawer = document.getElementById('kg-reason-drawer');
        var body = document.getElementById('kg-reason-drawer-body');
        if (drawer) drawer.hidden = false;
        if (body) body.innerHTML = '<div class="kg-reason-spinner">推理中…</div>';
        var btns = document.querySelectorAll('.kg-reason-btn');
        btns.forEach(function(b) { b.classList.add('loading'); });
        fetch(S.apiBase + '/api/monitor/knowledge-governance/reason', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ node_ids: nodeIds, mode: mode })
        }).then(function(r) { return r.json(); }).then(function(data) {
            btns.forEach(function(b) { b.classList.remove('loading'); });
            showKgReasonResult(data, mode);
        }).catch(function(err) {
            btns.forEach(function(b) { b.classList.remove('loading'); });
            showKgReasonResult({ error: '请求失败：' + (err.message || '网络错误') }, mode);
        });
    }

    function showKgReasonResult(data, mode) {
        var drawer = document.getElementById('kg-reason-drawer');
        var title = document.getElementById('kg-reason-drawer-title');
        var body = document.getElementById('kg-reason-drawer-body');
        if (!drawer || !body) return;
        drawer.hidden = false;
        var modeLabels = { why_here: '溯源分析', impact_chain: '影响链', shortest_path: '最短路径', conflict_check: '冲突检查', multi_analysis: '综合分析' };
        if (title) title.textContent = modeLabels[mode] || '推理结果';
        if (data.error) {
            body.innerHTML = '<div class="kg-reason-block"><div class="kg-reason-block-text" style="color:#dc2626;">' + escapeHtml(data.error) + '</div></div>';
            return;
        }
        var html = '';
        if (mode === 'why_here' && Array.isArray(data.results)) {
            data.results.forEach(function(r) {
                html += '<div class="kg-reason-block">';
                html += '<div class="kg-reason-block-title">' + escapeHtml(r.display_name || r.node_id) + '</div>';
                html += '<div class="kg-reason-block-text">' + escapeHtml(r.reasoning || '') + '</div>';
                if (r.nine_can_satisfied && r.nine_can_satisfied.length) {
                    html += '<div style="margin-top:6px">';
                    r.nine_can_satisfied.forEach(function(c) { html += '<span class="kg-reason-chip ok">' + escapeHtml(c) + '</span>'; });
                    html += '</div>';
                }
                if (r.nine_can_missing && r.nine_can_missing.length) {
                    r.nine_can_missing.forEach(function(c) { html += '<span class="kg-reason-chip warn">缺 ' + escapeHtml(c) + '</span>'; });
                }
                html += '<div class="kg-reason-block-meta">置信度 ' + (r.confidence || '–') + ' · ' + escapeHtml(r.confidence_note || '') + '</div>';
                html += '</div>';
            });
        } else if (mode === 'impact_chain' && data.result) {
            var res = data.result;
            html += '<div class="kg-reason-block"><div class="kg-reason-block-title">影响传播</div>';
            html += '<div class="kg-reason-block-text">' + escapeHtml(res.reasoning || '') + '</div>';
            (res.impact_layers || []).forEach(function(layer) {
                html += '<div style="margin-top:8px;font-size:11px;color:var(--kg-sub)">第 ' + layer.depth + ' 跳（' + layer.nodes.length + ' 个节点）</div>';
                (layer.nodes || []).slice(0, 8).forEach(function(n) {
                    html += '<span class="kg-reason-chip ok">' + escapeHtml(n.display_name || n.node_id) + '</span>';
                });
            });
            html += '<div class="kg-reason-block-meta">置信度 ' + (res.confidence || '–') + ' · ' + escapeHtml(res.confidence_note || '') + '</div></div>';
        } else if (mode === 'shortest_path' && Array.isArray(data.results)) {
            /* S3-DISTANCE: 将第一条路径的 node IDs 写入 kgActivePath → 画布高亮 */
            var allPathIds = [];
            data.results.forEach(function(r) { if (r.found && r.path) { r.path.forEach(function(id) { if (allPathIds.indexOf(id) < 0) allPathIds.push(id); }); } });
            if (allPathIds.length) {
                S.kgActivePath = { nodeIds: allPathIds, edgeKeys: new Set() };
                if (data.results[0] && data.results[0].segments) {
                    data.results[0].segments.forEach(function(seg) {
                        S.kgActivePath.edgeKeys.add(seg.from + '|' + seg.to);
                        S.kgActivePath.edgeKeys.add(seg.to + '|' + seg.from);
                    });
                }
                renderKgMap(false);
            }
            data.results.forEach(function(r) {
                html += '<div class="kg-reason-block"><div class="kg-reason-block-title">' + (r.found ? '路径（' + r.hops + ' 跳）' : '未找到路径') + '</div>';
                html += '<div class="kg-reason-block-text">' + escapeHtml(r.reasoning || '') + '</div>';
                if (r.segments) {
                    r.segments.forEach(function(seg) {
                        html += '<div style="font-size:11px;margin-top:4px">' + escapeHtml(seg.from_name) + ' <span style="color:#5f55d6">→[' + escapeHtml(seg.relation_label) + ']→</span> ' + escapeHtml(seg.to_name) + '</div>';
                    });
                }
                html += '<div class="kg-reason-block-meta">置信度 ' + (r.confidence || '–') + ' · ' + escapeHtml(r.confidence_note || '') + '</div></div>';
            });
        } else if (mode === 'conflict_check' && data.result) {
            var cr = data.result;
            html += '<div class="kg-reason-block"><div class="kg-reason-block-title">' + (cr.safe ? '✅ 无冲突' : '⚠ 发现冲突') + '</div>';
            html += '<div class="kg-reason-block-text">' + escapeHtml(cr.reasoning || '') + '</div>';
            (cr.conflicts || []).forEach(function(c) {
                var chipClass = c.severity === 'critical' ? 'critical' : 'warn';
                html += '<div style="margin-top:8px"><span class="kg-reason-chip ' + chipClass + '">' + escapeHtml(c.type) + '</span>';
                html += '<div style="font-size:11px;color:var(--kg-text);margin-top:3px">' + escapeHtml(c.detail) + '</div></div>';
            });
            html += '<div class="kg-reason-block-meta">置信度 ' + (cr.confidence || '–') + ' · ' + escapeHtml(cr.confidence_note || '') + '</div></div>';
        } else if (data.result) {
            var mr = data.result;
            html += '<div class="kg-reason-block"><div class="kg-reason-block-title">综合分析</div>';
            html += '<div class="kg-reason-block-text">' + escapeHtml(mr.reasoning || '') + '</div>';
            if (mr.common_nine_can_satisfied && mr.common_nine_can_satisfied.length) {
                html += '<div style="margin-top:6px;font-size:10px;color:var(--kg-sub)">共同满足</div>';
                mr.common_nine_can_satisfied.forEach(function(c) { html += '<span class="kg-reason-chip ok">' + escapeHtml(c) + '</span>'; });
            }
            if (mr.universal_nine_can_missing && mr.universal_nine_can_missing.length) {
                html += '<div style="margin-top:6px;font-size:10px;color:var(--kg-sub)">普遍缺口</div>';
                mr.universal_nine_can_missing.forEach(function(c) { html += '<span class="kg-reason-chip warn">缺 ' + escapeHtml(c) + '</span>'; });
            }
            html += '<div class="kg-reason-block-meta">置信度 ' + (mr.confidence || '–') + ' · ' + escapeHtml(mr.confidence_note || '') + '</div></div>';
        }
        body.innerHTML = html || '<div class="kg-reason-placeholder">推理完成，暂无结构性发现。</div>';
    }

    // ─────────────────────────────────────────────────────────
    // S7 sphere3d · Three.js 节点贴球壳
    // SSOT: docs/platform/793_KG_KNOWLEDGE_NET_DESIGN_PLAN_20260506.md §S7
    // ─────────────────────────────────────────────────────────
    var _sphere3dCanvas = null;
    var _sphere3dActive = false;

    function mountKgSphere3d() {
        // Phase 5: 确保 sphere3d 镜头文件已加载
        if (window.__kgEnsureLens) window.__kgEnsureLens('sphere3d');
        if (!window.KgLensSphere3d) {
            console.warn('[sphere3d] kg_lens_sphere3d.js 未加载');
            return;
        }
        var mapEl = document.getElementById('kg-map-canvas');
        if (!mapEl) return;
        var parent = mapEl.parentElement;
        if (!parent) return;

        destroyKgSphere3d();

        var canvas = document.createElement('canvas');
        canvas.id = 'kg-sphere3d-canvas';
        canvas.style.cssText = 'position:absolute;top:0;left:0;width:100%;height:100%;z-index:6;border-radius:inherit';
        parent.style.position = 'relative';
        parent.appendChild(canvas);
        canvas.width = parent.offsetWidth || 800;
        canvas.height = parent.offsetHeight || 500;

        var nodes = (S.kgMapData && S.kgMapData.nodes) || [];
        var edges = (S.kgMapData && S.kgMapData.edges) || [];
        var ok = window.KgLensSphere3d.init(canvas, nodes, edges, function(nodeId) {
            S.kgViewLensId = 'orbit2d';
            var tog = document.getElementById('kg-view-3d-toggle');
            if (tog) { tog.textContent = '2D'; tog.classList.remove('active'); }
            destroyKgSphere3d();
            if (window.KgViewSwitcher) window.KgViewSwitcher.saveLensPreference('orbit2d', S._kgInitFaceId);
            renderKgViewLensBar();
            renderKgMap(false);
        });
        if (ok) {
            _sphere3dCanvas = canvas;
            _sphere3dActive = true;
            if (mapEl) mapEl.style.display = 'none';
        } else {
            parent.removeChild(canvas);
        }
    }

    function destroyKgSphere3d() {
        if (window.KgLensSphere3d) window.KgLensSphere3d.destroy();
        if (_sphere3dCanvas && _sphere3dCanvas.parentElement) {
            _sphere3dCanvas.parentElement.removeChild(_sphere3dCanvas);
        }
        _sphere3dCanvas = null;
        _sphere3dActive = false;
        var mapEl = document.getElementById('kg-map-canvas');
        if (mapEl) mapEl.style.display = '';
    }
    // ─────────────────────────────────────────────────────────
    // S8 地图搜索 SEARCH · 节点飞行定位（M3-5）
    // ─────────────────────────────────────────────────────────
    function bindKgMapSearch() {
        var searchBar = document.getElementById('kg-map-search-bar');
        var input = document.getElementById('kg-map-search-input');
        var results = document.getElementById('kg-map-search-results');
        var toggle = document.getElementById('kg-search-toggle');
        if (!input || !results) return;

        // 🔍 按钮 toggle 搜索条
        if (toggle && searchBar) {
            toggle.addEventListener('click', function(e) {
                e.stopPropagation();
                var hidden = searchBar.hidden;
                searchBar.hidden = !hidden;
                if (!searchBar.hidden) {
                    input.value = '';
                    results.hidden = true;
                    input.focus();
                }
            });
        }

        // Phase 15: 符号级类型徽章映射
        var _symIcons = { function: 'ƒ', class: 'C', method: 'm', variable: 'v', code_symbol: '⚙' };
        var _symColors = { function: '#60a5fa', class: '#38bdf8', method: '#818cf8', variable: '#a5b4fc', code_symbol: '#60a5fa' };

        function doSearch(q) {
            q = (q || '').trim().toLowerCase();
            results.innerHTML = '';
            if (!q) { results.hidden = true; return; }
            var nodes = (S.kgMapData && S.kgMapData.nodes) || [];
            var matches = nodes.filter(function(n) {
                var name = (n.display_name || n.label || n.id || '').toLowerCase();
                if (name.indexOf(q) >= 0) return true;
                // Phase 15: 符号级搜索 — 按 symbol_type / file_path 匹配
                if (n.symbol_type && n.symbol_type.toLowerCase().indexOf(q) >= 0) return true;
                if (n.file_path && n.file_path.toLowerCase().indexOf(q) >= 0) return true;
                if (n.type === 'code_symbol' && 'symbol function class method variable'.indexOf(q) >= 0) return true;
                return false;
            }).slice(0, 16);
            if (!matches.length) {
                results.innerHTML = '<div class="kg-map-search-empty">未找到节点</div>';
                results.hidden = false;
                return;
            }
            matches.forEach(function(n) {
                var name = n.display_name || n.label || n.id;
                var highlighted = escapeHtml(name).replace(
                    new RegExp(escapeHtml(q), 'gi'),
                    function(m) { return '<b>' + m + '</b>'; }
                );
                // Phase 15: 符号级徽章 + 文件路径
                var badge = '';
                var symKey = n.symbol_type || (n.type === 'code_symbol' ? 'code_symbol' : '');
                if (symKey && _symIcons[symKey]) {
                    var c = _symColors[symKey] || '#94a3b8';
                    badge = '<span style="display:inline-block;width:16px;height:16px;line-height:16px;text-align:center;'
                        + 'border-radius:3px;font-size:10px;font-weight:700;margin-right:5px;'
                        + 'background:' + c + '22;color:' + c + '">' + _symIcons[symKey] + '</span>';
                }
                var meta = n.cluster || '';
                if (n.file_path) {
                    var fp = n.file_path;
                    // 只显示最后两段路径以节省空间
                    var parts = fp.split('/');
                    if (parts.length > 2) fp = '…/' + parts.slice(-2).join('/');
                    meta = fp + (meta ? ' · ' + meta : '');
                }
                var item = document.createElement('div');
                item.className = 'kg-map-search-result-item';
                item.innerHTML = badge + highlighted + '<span style="margin-left:6px;font-size:10px;color:var(--kg-sub)">' + escapeHtml(meta) + '</span>';
                item.addEventListener('click', function() {
                    flyToKgNode(n.id);
                    results.hidden = true;
                    input.value = name;
                    if (searchBar) searchBar.hidden = true;
                });
                results.appendChild(item);
            });
            results.hidden = false;
        }

        input.addEventListener('input', function() { doSearch(input.value); });
        input.addEventListener('keydown', function(e) {
            if (e.key === 'Escape') { results.hidden = true; input.blur(); if (searchBar) searchBar.hidden = true; }
        });
        document.addEventListener('click', function(e) {
            if (!e.target.closest('#kg-map-search-bar') && !e.target.closest('#kg-search-toggle')) {
                results.hidden = true;
                if (searchBar) searchBar.hidden = true;
            }
        });
    }

    function flyToKgNode(nodeId) {
        var pos = S.kgMapPositions && S.kgMapPositions[nodeId];
        if (!pos) return;
        S.kgMapSelectedIds = new Set([nodeId]);
        updateSelectionContext();
        var svg = document.getElementById('kg-map-canvas');
        if (!svg) return;
        var svgW = parseFloat(svg.getAttribute('width') || 1200);
        var svgH = parseFloat(svg.getAttribute('height') || 720);
        var vbParts = (svg.getAttribute('viewBox') || '').split(' ');
        var scale = vbParts.length === 4 ? svgW / parseFloat(vbParts[2]) : 1;
        var targetX = -(pos.x * scale - svgW / 2);
        var targetY = -(pos.y * scale - svgH / 2);
        var steps = 18;
        var curVb = (svg.getAttribute('viewBox') || '0 0 1200 720').split(' ').map(Number);
        var fromX = curVb[0] || 0;
        var fromY = curVb[1] || 0;
        var toX = -pos.x + 600;
        var toY = -pos.y + 360;
        var step = 0;
        function frame() {
            step++;
            var t = step / steps;
            var ease = 1 - Math.pow(1 - t, 3);
            var nx = fromX + (toX - fromX) * ease;
            var ny = fromY + (toY - fromY) * ease;
            svg.setAttribute('viewBox', nx + ' ' + ny + ' 1200 720');
            if (step < steps) requestAnimationFrame(frame);
            else {
                renderKgMap(false);
                window.__kg_last_fly_target = { nodeId: nodeId, ts: Date.now() };
            }
        }
        requestAnimationFrame(frame);
    }

    /* W3-A 九可健康仪表盘 */
    var NINE_CAN_LIST = ['可视化','可操作','可编辑','可推理','可训练','可激活','可复用','可通用','可持续'];
    var THREE_IRON_LIST = ['可追溯','可验证','可问责'];

    function _ncRate(nodes, cap) {
        if (!nodes.length) return 0;
        var ok = nodes.filter(function(n) {
            var nc = n.nine_can || {};
            var sat = nc.satisfied || [];
            var miss = nc.missing || [];
            if (sat.length) return sat.indexOf(cap) >= 0;
            if (miss.length) return miss.indexOf(cap) < 0;
            /* fallback heuristics for non-v2 nodes */
            if (cap === '可视化') return true;
            if (cap === '可操作') return true;
            if (cap === '可训练') return !!(n.trust_gates || {}).ready;
            if (cap === '可激活') return (n.state || '') === 'approved';
            if (cap === '可复用') return Number(n.degree || 0) > 2;
            if (cap === '可追溯') return !!(n.trust_gates || {}).traceable;
            if (cap === '可验证') return !!(n.trust_gates || {}).verifiable;
            if (cap === '可问责') return !!(n.trust_gates || {}).accountable;
            return false;
        }).length;
        return Math.round(ok / nodes.length * 100);
    }

    function renderKgNineCanPanel() {
        var body = document.getElementById('kg-nine-can-body');
        if (!body) return;
        var nodes = ((S.kgMapData && S.kgMapData.nodes) || []).filter(mapNodeVisible);
        if (!nodes.length) { body.innerHTML = '<div style="font-size:11px;color:var(--kg-sub);padding:4px 0">暂无可见节点</div>'; return; }
        var html = '<div class="kg-nine-can-section">九可（' + nodes.length + ' 节点）</div>';
        NINE_CAN_LIST.forEach(function(cap) {
            var pct = _ncRate(nodes, cap);
            var barClass = pct >= 70 ? '' : pct >= 40 ? ' warn' : ' danger';
            html += '<div class="kg-nine-can-row"><span class="kg-nine-can-label">' + cap + '</span>' +
                '<div class="kg-nine-can-bar-wrap"><div class="kg-nine-can-bar' + barClass + '" style="width:' + pct + '%"></div></div>' +
                '<span class="kg-nine-can-pct">' + pct + '%</span></div>';
        });
        body.innerHTML = html;
    }

    /* W3-B 节点内联编辑 — 可编辑落地（治理式：pending → localStorage → 人审） */
    var KG_EDIT_KEY = 'kg_node_edits';
    function kgNodeEdits() {
        try { return JSON.parse(localStorage.getItem(KG_EDIT_KEY) || '{}'); } catch(e) { return {}; }
    }
    function kgNodeEditSave(nodeId, patch) {
        var edits = kgNodeEdits();
        edits[nodeId] = Object.assign({}, edits[nodeId] || {}, patch, { _pending: true, _at: new Date().toISOString() });
        try { localStorage.setItem(KG_EDIT_KEY, JSON.stringify(edits)); } catch(e) {}
        renderKgMap(false);
    }
    function openKgNodeEditModal(node) {
        var existing = kgNodeEdits();
        var pending = existing[node.id] || {};
        var overlay = document.createElement('div');
        overlay.className = 'kg-node-edit-overlay';
        var currName = pending.display_name || node.display_name || node.label || node.id;
        var currState = pending.state || node.state || 'candidate';
        overlay.innerHTML = '<div class="kg-node-edit-modal">' +
            '<div class="kg-node-edit-title">编辑节点 · ' + escapeHtml(node.id) + '</div>' +
            '<div class="kg-node-edit-field"><label>显示名称 (display_name)</label>' +
            '<input id="kg-edit-display-name" type="text" value="' + escapeHtml(currName) + '" maxlength="40"></div>' +
            '<div class="kg-node-edit-field"><label>状态 (state)</label>' +
            '<select id="kg-edit-state">' +
            ['candidate','machine_suggested','under_review','approved','deprecated'].map(function(s) {
                return '<option value="' + s + '"' + (s === currState ? ' selected' : '') + '>' + s + '</option>';
            }).join('') +
            '</select></div>' +
            '<div class="kg-node-edit-note">⚠ 治理式编辑：修改仅暂存本地（pending），需经人工审批后方正式入库。</div>' +
            '<div class="kg-node-edit-actions">' +
            '<button class="kg-node-edit-btn cancel" id="kg-edit-cancel">取消</button>' +
            '<button class="kg-node-edit-btn primary" id="kg-edit-submit">提交编辑</button>' +
            '</div></div>';
        document.body.appendChild(overlay);
        overlay.querySelector('#kg-edit-cancel').addEventListener('click', function() { document.body.removeChild(overlay); });
        overlay.addEventListener('click', function(e) { if (e.target === overlay) document.body.removeChild(overlay); });
        overlay.querySelector('#kg-edit-submit').addEventListener('click', function() {
            var name = (overlay.querySelector('#kg-edit-display-name').value || '').trim();
            var state = overlay.querySelector('#kg-edit-state').value;
            if (name) kgNodeEditSave(node.id, { display_name: name, state: state });
            document.body.removeChild(overlay);
        });
    }

    function bindKgNineCanPanel() {
        var panel = document.getElementById('kg-nine-can-panel');
        var closeBtn = document.getElementById('kg-nine-can-close');
        if (!panel) return;
        // 胶囊点击由 window.KgHealthPanel.bindKgHealthCapsules() 统一处理，此处只保留关闭按钮绑定
        // （.kg-nine-can-close 不在 bindKgHealthCapsules 的 .kg-health-card-close 覆盖范围内）
        if (closeBtn) closeBtn.addEventListener('click', function() {
            panel.hidden = true;
            var cap = document.getElementById('kg-capsule-ninecan');
            if (cap) cap.classList.remove('active');
        });
    }
    function bindKgCanvasTools() {
        if (document.body && document.body.dataset.kgCanvasToolsBound === '1') return;
        if (document.body) document.body.dataset.kgCanvasToolsBound = '1';
        document.querySelectorAll('[data-kg-zoom]').forEach(function(btn) {
            btn.addEventListener('click', function() {
                var action = btn.getAttribute('data-kg-zoom');
                var isPano = isKgPanoramaNavigationActive();
                if (action === 'in') {
                    if (isPano) { setKgZoom(kgNavigationScale() * 1.16); }
                    else if (window.__KG_REACT_MOUNTED && window.__KG_STATE__ && typeof window.__KG_STATE__.zoomIn === 'function') {
                        window.__KG_STATE__.zoomIn();
                    } else { setKgZoom(S.kgMapTransform.scale * 1.16); }
                }
                if (action === 'out') {
                    if (isPano) { setKgZoom(kgNavigationScale() / 1.16); }
                    else if (window.__KG_REACT_MOUNTED && window.__KG_STATE__ && typeof window.__KG_STATE__.zoomOut === 'function') {
                        window.__KG_STATE__.zoomOut();
                    } else { setKgZoom(S.kgMapTransform.scale / 1.16); }
                }
                if (action === 'reset') {
                    if (isPano) resetKgNavigationView();
                    else if (window.__KG_REACT_MOUNTED) {
                        if (window.__KG_STATE__ && typeof window.__KG_STATE__.resetView === 'function') {
                            window.__KG_STATE__.resetView();
                        } else if (window.__KG_STATE__ && typeof window.__KG_STATE__.zoomTo === 'function') {
                            window.__KG_STATE__.zoomTo(1);
                        }
                    } else resetKgView();
                }
                if (action === 'fit') {
                    if (isPano) fitKgNavigationView();
                    else if (window.__KG_REACT_MOUNTED) {
                        if (window.__KG_STATE__ && typeof window.__KG_STATE__.fitView === 'function') {
                            window.__KG_STATE__.fitView(0.15);
                        }
                    } else fitKgView();
                }
            });
        });
        document.querySelectorAll('[data-kg-queue-filter]').forEach(function(btn) {
            btn.addEventListener('click', function() {
                openKgGovernanceQueue(btn.getAttribute('data-kg-queue-filter') || 'must_register');
            });
        });
        document.addEventListener('click', function(event) {
            var understandBtn = event.target && event.target.closest ? event.target.closest('[data-kg-understand-object]') : null;
            if (understandBtn) {
                S.kgCockpitFlowActive = true;
                S.kgCockpitActiveView = 'structureView';
                window.KgCockpitViews.renderKgCockpitFlow();
                renderKgMap(false);
                return;
            }
            var viewBtn = event.target && event.target.closest ? event.target.closest('[data-kg-cockpit-view]') : null;
            if (viewBtn) {
                S.kgCockpitFlowActive = true;
                S.kgCockpitActiveView = viewBtn.getAttribute('data-kg-cockpit-view') || 'structureView';
                window.KgCockpitViews.renderKgCockpitFlow();
                renderKgMap(false);
                return;
            }
            var view3dToggle = event.target && event.target.closest ? event.target.closest('#kg-view-3d-toggle') : null;
            if (view3dToggle) {
                var is3d = S.kgViewLensId === 'sphere3d';
                if (is3d) {
                    S.kgViewLensId = 'orbit2d';
                    view3dToggle.textContent = '2D';
                    view3dToggle.classList.remove('active');
                    if (window.KgViewSwitcher) window.KgViewSwitcher.saveLensPreference('orbit2d', S._kgInitFaceId);
                    destroyKgSphere3d();
                } else {
                    S.kgViewLensId = 'sphere3d';
                    view3dToggle.textContent = '3D';
                    view3dToggle.classList.add('active');
                    view3dToggle.title = '切回 2D 年轮视图';
                    if (window.KgViewSwitcher) window.KgViewSwitcher.saveLensPreference('sphere3d', S._kgInitFaceId);
                    mountKgSphere3d();
                }
                renderKgViewLensBar();
                renderKgMap(false);
                return;
            }
            var lensBtn = event.target && event.target.closest ? event.target.closest('[data-kg-view-lens]') : null;
            if (lensBtn) {
                var newLens = lensBtn.getAttribute('data-kg-view-lens');
                if (newLens && window.KgViewSwitcher) {
                    S.kgViewLensId = newLens;
                    window.KgViewSwitcher.saveLensPreference(newLens, S._kgInitFaceId);
                    renderKgViewLensBar();
                    renderKgMap(false);
                }
                return;
            }
            var onion = event.target && event.target.closest ? event.target.closest('[data-kg-onion-filter]') : null;
            if (!onion) return;
            window.filterKgMap(onion.getAttribute('data-kg-onion-filter') || 'all');
        });
        var queueClose = document.getElementById('kg-queue-close');
        if (queueClose) {
            queueClose.addEventListener('click', function() {
                var tray = document.getElementById('kg-governance-queue');
                if (tray) tray.hidden = true;
            });
        }
        var queueList = document.getElementById('kg-queue-list');
        if (queueList) {
            queueList.addEventListener('click', function(event) {
                var btn = event.target && event.target.closest ? event.target.closest('[data-kg-queue-action]') : null;
                if (!btn) return;
                var items = queueItems(S.kgQueueFilter);
                handleKgQueueAction(btn.getAttribute('data-kg-queue-action') || '', items[Number(btn.getAttribute('data-kg-queue-index')) || 0]);
            });
        }
        // B4-FIX: 链路检查按钮
        var linkCheckBtn = document.getElementById('kg-link-check-btn');
        if (linkCheckBtn) {
            linkCheckBtn.addEventListener('click', async function() {
                linkCheckBtn.disabled = true;
                linkCheckBtn.textContent = '⏳ 检查中…';
                try {
                    var res = await fetch(S.apiBase + '/api/monitor/knowledge-governance/link-check?scope=settings');
                    var data = await res.json();
                    window.KgAskPanel && window.KgAskPanel.showKgLinkCheckResult(data);
                } catch (e) {
                    alert('链路检查请求失败: ' + (e.message || '网络错误'));
                } finally {
                    linkCheckBtn.disabled = false;
                    linkCheckBtn.textContent = '🔗 链路检查';
                }
            });
        }
        document.addEventListener('click', function(e) { window.KgHealthPanel.hideContextMenu(e); });
        document.addEventListener('mousedown', function(event) {
            if (S.kgInteractionMode) return;
            var inKgPanel = event.target && event.target.closest && event.target.closest('.kg-graph-panel');
            if (!inKgPanel) return;
            // ADR-0050 P69 · 第二道护栏：若鼠标落在 cube overlay 视觉命中区（webgl/stage/hotzone/face-band/cubelet）
            // 之上，则全局 navigation pan 必须让位给 cube drag。即使 pointerdown 路径异常（如未来重构）没能
            // preventDefault 合成 mousedown，本护栏也能阻止"整个 cube+知识网跟着鼠标平移"的回归。
            // elementsFromPoint 检查命中栈：cube overlay 内任何 cube body 元素都视为 cube 占位。
            if (typeof document.elementsFromPoint === 'function' && event.clientX != null && event.clientY != null) {
                var stack = document.elementsFromPoint(event.clientX, event.clientY) || [];
                for (var i = 0; i < stack.length; i += 1) {
                    var el = stack[i];
                    if (!el || !el.closest) continue;
                    if (el.closest('.kg-cube-overlay .kg-cube-stage,.kg-cube-overlay .kg-webgl-cube-canvas,.kg-cube-overlay .kg-cube,.kg-cube-overlay .kg-cube-hotzone-grid,.kg-cube-overlay .kg-face-band-hit-svg')) return;
                    if (el.closest && !el.closest('.kg-cube-overlay')) break;
                }
            }
            var explicitTarget = event.target.closest('[data-kg-cube-slice],[data-kg-cube-orient],[data-kg-face-band],[data-kg-orbit-node],[data-kg-orbit-tool],button,input,textarea,select,a');
            if (event.button === 0 && explicitTarget) return;
            // ADR-0082 · 左键=框选（导航地图共识），仅中键/空格+左键触发 viewport pan
            // 移除 isKgPanoramaNavigationActive() 对左键的劫持（G1 修复 · 2026-05-25）
            if (event.button !== 1 && !(event.button === 0 && S.kgSpacePanActive)) return;
            var svg = document.getElementById('kg-map-canvas');
            if (!svg) return;
            beginKgViewportPan(svg, event);
        }, true);
        document.addEventListener('wheel', function(event) {
            if (event.defaultPrevented) return;
            if (!(event.target && event.target.closest && event.target.closest('.kg-graph-panel'))) return;
            if (event.target.closest('#kg-map-canvas,input,textarea,select')) return;
            var svg = document.getElementById('kg-map-canvas');
            if (!svg) return;
            event.preventDefault();
            if (event.ctrlKey) {
                if (isKgPanoramaNavigationActive()) scheduleKgNavigationWheelZoom(event.deltaY);
                else applyKgMapWheelZoom(svg, event);
                return;
            }
            if (isKgPanoramaNavigationActive()) {
                scheduleKgNavigationWheelZoom(event.deltaY);
                return;
            }
            if (isKgTrackpadPanWheel(event)) {
                panKgViewportByWheel(svg, event);
                return;
            }
            applyKgMapWheelZoom(svg, event);
        }, { capture: true, passive: false });
        document.addEventListener('keydown', function(event) {
            if (event.code === 'Space' && !event.repeat && !(event.target && /INPUT|TEXTAREA|SELECT/.test(event.target.tagName || ''))) {
                S.kgSpacePanActive = true;
                document.body.classList.add('kg-space-pan-active');
                event.preventDefault();
            }
            if (event.key === 'Escape') window.KgHealthPanel.clearKgSelection();
        });
        document.addEventListener('keyup', function(event) {
            if (event.code === 'Space') {
                S.kgSpacePanActive = false;
                document.body.classList.remove('kg-space-pan-active');
            }
        });
        window.addEventListener('resize', function() {
            applyMapTransform();
        });
    }

    // ── Public API ──
    window.KgMapLayout = {
        nodeTypeIcon: nodeTypeIcon,
        nodeTypeKey: nodeTypeKey,
        kgFavSet: kgFavSet,
        kgFavSave: kgFavSave,
        kgFavToggle: kgFavToggle,
        _kgDistCtx: _kgDistCtx,
        startKgMeasureMode: startKgMeasureMode,
        completeKgMeasureMode: completeKgMeasureMode,
        cancelKgMeasureMode: cancelKgMeasureMode,
        mapGroupKey: mapGroupKey,
        mapGroupCenters: mapGroupCenters,
        ensureMapPositions: ensureMapPositions,
        loadPersistedKgMapPositions: loadPersistedKgMapPositions,
        persistKgMapPositions: persistKgMapPositions,
        resetKgLayout: resetKgLayout,
        runForceLayout: runForceLayout,
        clientToSvgPoint: clientToSvgPoint,
        mapSvgPoint: mapSvgPoint,
        applyMapTransform: applyMapTransform,
        applyKgNavigationPan: applyKgNavigationPan,
        applyKgNavigationScale: applyKgNavigationScale,
        applyKgNavigationZoomFactor: applyKgNavigationZoomFactor,
        expandKgPanoramaByWheel: expandKgPanoramaByWheel,
        scheduleKgNavigationWheelZoom: scheduleKgNavigationWheelZoom,
        isKgTrackpadPanWheel: isKgTrackpadPanWheel,
        panKgViewportByWheel: panKgViewportByWheel,
        applyKgMapWheelZoom: applyKgMapWheelZoom,
        isKgPanoramaNavigationActive: isKgPanoramaNavigationActive,
        resetKgNavigationView: resetKgNavigationView,
        fitKgNavigationView: fitKgNavigationView,
        updateZoomLevel: updateZoomLevel,
        setKgZoom: setKgZoom,
        beginKgViewportPan: beginKgViewportPan,
        resetKgView: resetKgView,
        resetKgSemanticFarView: resetKgSemanticFarView,
        fitKgView: fitKgView,
        centerKgViewOnSlice: centerKgViewOnSlice,
        centerKgCurrentSliceAfterRender: centerKgCurrentSliceAfterRender,
        renderMiniMap: renderMiniMap,
        selectionLabel: selectionLabel,
        selectedNodeNames: selectedNodeNames,
        updateSelectionContext: updateSelectionContext,
        applyKgClusterFocus: applyKgClusterFocus,
        renderKgReasonBar: renderKgReasonBar,
        callKgReason: callKgReason,
        showKgReasonResult: showKgReasonResult,
        mountKgSphere3d: mountKgSphere3d,
        destroyKgSphere3d: destroyKgSphere3d,
        bindKgMapSearch: bindKgMapSearch,
        flyToKgNode: flyToKgNode,
        _ncRate: _ncRate,
        renderKgNineCanPanel: renderKgNineCanPanel,
        kgNodeEdits: kgNodeEdits,
        kgNodeEditSave: kgNodeEditSave,
        openKgNodeEditModal: openKgNodeEditModal,
        bindKgNineCanPanel: bindKgNineCanPanel,
        bindKgCanvasTools: bindKgCanvasTools
    };

    // Global cancel measure shortcut
    window.__kg_cancelMeasure = cancelKgMeasureMode;

})(window);
