/**
 * kg_view_switcher.js — S1 七镜头切换器 v2
 * 七镜头纯函数 + face_id 感知 localStorage 持久化 + URL ?lens= 可用性检测
 *
 * MODIFY_CONDITIONS:
 *   新增/删除镜头 → 同步更新 docs/platform/793_KG_COCKPIT_PRODUCT_SSOT.md §七镜头
 *   镜头逻辑变更 → 同步更新 tests/web_ui/test_settings_kg_no_generic_fallback.py
 *
 * SSOT: docs/platform/793_KG_COCKPIT_PRODUCT_SSOT.md
 * ADR:  ADR-0080-kg-all-lenses-full-chain
 */
(function (global) {
    'use strict';

    var KG_LENS_STORAGE_KEY = 'kgLensPreference';

    /** 七镜头定义（顺序即 chip bar UI 顺序）
     *  requiresFocus: true  → 必须有焦点节点，否则 chip 变灰
     *  requiresThreeD: true → 必须 Three.js 可用（window.THREE 存在）
     */
    var LENSES = [
        { id: 'orbit2d',   label: '年轮',   title: '默认同心年轮视图（全景节点）', requiresFocus: false, requiresThreeD: false },
        { id: 'structure', label: '结构',   title: '按节点类型分层树状排列',         requiresFocus: false, requiresThreeD: false },
        { id: 'path',      label: '路径',   title: '展示焦点节点的直连路径',         requiresFocus: true,  requiresThreeD: false },
        { id: 'evidence',  label: '证据',   title: '展示证据节点及其邻居',           requiresFocus: false, requiresThreeD: false },
        { id: 'timeline',  label: '时间线', title: '按时序展示时间事件节点',         requiresFocus: false, requiresThreeD: false },
        { id: 'impact',    label: '影响',   title: '从焦点节点出发展示影响传播（BFS-2）', requiresFocus: true, requiresThreeD: false },
        { id: 'sphere3d',  label: '3D球',   title: '三维球壳视图（需 WebGL）',       requiresFocus: false, requiresThreeD: true  }
    ];

    function getLensIds() {
        return LENSES.map(function (l) { return l.id; });
    }

    function getLensById(id) {
        return LENSES.find(function (l) { return l.id === id; }) || LENSES[0];
    }

    /* ── 可用性检测 ── */
    /**
     * 检查镜头是否可用
     * @param {string} lensId
     * @param {string|null} focusId  当前焦点节点 ID
     * @returns {boolean}
     */
    function isLensAvailable(lensId, focusId) {
        var meta = getLensById(lensId);
        if (meta.requiresFocus && !focusId) return false;
        if (meta.requiresThreeD && !global.THREE) return false;
        return true;
    }

    /* ── 持久化（face_id 感知） ── */
    /**
     * 加载镜头偏好：优先读 URL ?lens= 参数，其次读 localStorage（face_id 感知）
     * @param {string|null} faceId  当前切面 ID（如 'ADR-0001'）
     */
    function loadLensPreference(faceId) {
        // 1. URL 参数优先（S1-5 CS 机制）
        try {
            var urlParams = new URLSearchParams(global.location.search);
            var urlLens = urlParams.get('lens');
            if (urlLens && getLensIds().indexOf(urlLens) >= 0) return urlLens;
        } catch (e) {}
        // 2. localStorage face_id 感知
        try {
            var raw = localStorage.getItem(KG_LENS_STORAGE_KEY);
            if (raw) {
                var parsed = JSON.parse(raw);
                // face_id 匹配
                if (faceId && parsed.face_id === faceId && getLensIds().indexOf(parsed.lens) >= 0) {
                    return parsed.lens;
                }
                // 无 face_id 时接受旧格式纯字符串（向后兼容 v1 key）
                if (typeof parsed === 'string' && getLensIds().indexOf(parsed) >= 0) return parsed;
            }
        } catch (e) {}
        return 'orbit2d';
    }

    /**
     * 保存镜头偏好（face_id 感知）
     * @param {string} id      镜头 ID
     * @param {string|null} faceId  当前切面 ID
     */
    function saveLensPreference(id, faceId) {
        try {
            var payload = faceId ? { face_id: faceId, lens: id } : { lens: id };
            localStorage.setItem(KG_LENS_STORAGE_KEY, JSON.stringify(payload));
        } catch (e) {}
    }

    /* ── 纯镜头函数 ── */

    /**
     * lens_orbit2d — 同心圆年轮布局
     * 按 node.cluster 分组，每组一个年轮环，组内节点均匀分布在环上。
     * 输出 layoutHint: 'orbit2d' 告知渲染层跳过力模拟，直接使用年轮坐标。
     */
    function lens_orbit2d(vm) {
        var nodes = vm.nodes || [];
        if (!nodes.length) return { nodes: nodes, edges: vm.edges, positions: {}, layoutHint: 'orbit2d' };

        var CX = 600, CY = 360;
        var BASE_R = 90, RING_STEP = 90;

        var groups = {};
        nodes.forEach(function (n) {
            var cluster = n.cluster || (n.seven_eleven && n.seven_eleven[0]) || '其他';
            if (!groups[cluster]) groups[cluster] = [];
            groups[cluster].push(n);
        });

        var clusterKeys = Object.keys(groups).sort();
        var positioned = [];
        var positions = {};
        clusterKeys.forEach(function (key, gi) {
            var ring = groups[key];
            var radius = BASE_R + gi * RING_STEP;
            ring.forEach(function (node, ni) {
                var angle = (2 * Math.PI * ni / ring.length) - Math.PI / 2;
                var x = Math.round(CX + radius * Math.cos(angle));
                var y = Math.round(CY + radius * Math.sin(angle));
                var n2 = Object.assign({}, node, {
                    _orbit2d_x: x,
                    _orbit2d_y: y,
                    _orbit2d_ring: gi,
                    _orbit2d_cluster: key
                });
                positions[node.id] = { x: x, y: y };
                positioned.push(n2);
            });
        });

        return { nodes: positioned, edges: vm.edges, positions: positions, layoutHint: 'orbit2d' };
    }

    function lens_structure(vm) {
        var order = {
            feature: 0, api: 1, code_file: 2, document: 3, report: 4,
            decision: 5, evidence: 6, test: 7, log_event: 8, time_event: 9
        };
        var groups = {};
        vm.nodes.forEach(function (n) {
            var t = n.type_token || n.type || '';
            var o = order[t] != null ? order[t] : 99;
            if (!groups[o]) groups[o] = [];
            groups[o].push(n);
        });
        var sorted = [];
        var positions = {};
        var rowKeys = Object.keys(groups).map(Number).sort(function (a, b) { return a - b; });
        rowKeys.forEach(function (o, ri) {
            var row = groups[o];
            var rowY = ri * 130 + 160;
            var spacing = Math.min(120, 900 / Math.max(row.length, 1));
            var startX = 600 - (row.length - 1) * spacing / 2;
            row.forEach(function (node, ni) {
                var x = startX + ni * spacing;
                positions[node.id] = { x: Math.round(x), y: Math.round(rowY) };
                sorted.push(Object.assign({}, node, { _layoutX: Math.round(x), _layoutY: Math.round(rowY) }));
            });
        });
        return { nodes: sorted, edges: vm.edges, positions: positions, layoutHint: 'hierarchy' };
    }

    function lens_path(vm) {
        var focusId = vm.focusId;
        if (!focusId) return lens_orbit2d(vm);
        var connected = {};
        connected[focusId] = true;
        (vm.edges || []).forEach(function (e) {
            if (e.source === focusId || e.target === focusId) {
                connected[e.source] = true;
                connected[e.target] = true;
            }
        });
        var nodes = vm.nodes.filter(function (n) { return !!connected[n.id]; });
        var edges = vm.edges.filter(function (e) { return !!connected[e.source] && !!connected[e.target]; });
        // 焦点居中(600,360)，直连节点以 150px 半径均匀环绕
        var positions = {};
        var CX = 600, CY = 360, RADIUS = 150;
        var neighborNodes = nodes.filter(function (n) { return n.id !== focusId; });
        var total = neighborNodes.length;
        positions[focusId] = { x: CX, y: CY };
        neighborNodes.forEach(function (n, i) {
            var angle = (2 * Math.PI * i / Math.max(total, 1)) - Math.PI / 2;
            positions[n.id] = { x: Math.round(CX + RADIUS * Math.cos(angle)), y: Math.round(CY + RADIUS * Math.sin(angle)) };
        });
        var outNodes = nodes.map(function (n) {
            var p = positions[n.id];
            return p ? Object.assign({}, n, { _layoutX: p.x, _layoutY: p.y }) : n;
        });
        return { nodes: outNodes, edges: edges, positions: positions, layoutHint: 'path' };
    }

    function lens_timeline(vm) {
        var timeNodes = [];
        var other = [];
        vm.nodes.forEach(function (n) {
            if ((n.type_token || n.type) === 'time_event') timeNodes.push(n);
            else other.push(n);
        });
        var positions = {};
        var TIME_Y = 160, OTHER_Y = 460;
        var totalTime = timeNodes.length;
        timeNodes.forEach(function (n, i) {
            positions[n.id] = { x: Math.round(100 + i * (1000 / Math.max(totalTime, 1))), y: TIME_Y };
        });
        var spacing = Math.min(120, 900 / Math.max(other.length, 1));
        var startX = 600 - (other.length - 1) * spacing / 2;
        other.forEach(function (n, i) {
            positions[n.id] = { x: Math.round(startX + i * spacing), y: OTHER_Y };
        });
        var outNodes = vm.nodes.map(function (n) {
            var p = positions[n.id];
            return p ? Object.assign({}, n, { _layoutX: p.x, _layoutY: p.y }) : n;
        });
        return { nodes: timeNodes.concat(other), edges: vm.edges, positions: positions, layoutHint: 'timeline' };
    }

    function lens_evidence(vm) {
        var evIds = {};
        vm.nodes.forEach(function (n) {
            if ((n.type_token || n.type) === 'evidence') evIds[n.id] = true;
        });
        if (!Object.keys(evIds).length) return lens_orbit2d(vm);
        var neighborIds = Object.assign({}, evIds);
        (vm.edges || []).forEach(function (e) {
            if (evIds[e.source] || evIds[e.target]) {
                neighborIds[e.source] = true;
                neighborIds[e.target] = true;
            }
        });
        var nodes = vm.nodes.filter(function (n) { return !!neighborIds[n.id]; });
        var edges = vm.edges.filter(function (e) { return !!neighborIds[e.source] && !!neighborIds[e.target]; });
        // 证据节点居中区域，邻居环绕
        var positions = {};
        var evNodeList = nodes.filter(function (n) { return evIds[n.id]; });
        var neighList = nodes.filter(function (n) { return !evIds[n.id]; });
        var CX = 600, CY = 360;
        var evSpacing = Math.min(180, 700 / Math.max(evNodeList.length, 1));
        var evStartX = CX - (evNodeList.length - 1) * evSpacing / 2;
        evNodeList.forEach(function (n, i) {
            positions[n.id] = { x: Math.round(evStartX + i * evSpacing), y: CY };
        });
        var neighRadius = 200;
        neighList.forEach(function (n, i) {
            var angle = (2 * Math.PI * i / Math.max(neighList.length, 1)) - Math.PI / 2;
            positions[n.id] = { x: Math.round(CX + neighRadius * Math.cos(angle)), y: Math.round(CY + neighRadius * Math.sin(angle)) };
        });
        var outNodes = nodes.map(function (n) {
            var p = positions[n.id];
            return p ? Object.assign({}, n, { _layoutX: p.x, _layoutY: p.y }) : n;
        });
        return { nodes: outNodes, edges: edges, positions: positions, layoutHint: 'evidence' };
    }

    function lens_impact(vm) {
        var focusId = vm.focusId;
        if (!focusId) return lens_orbit2d(vm);
        var reached = {};
        reached[focusId] = true;
        var frontier = [focusId];
        var depths = {};
        depths[focusId] = 0;
        for (var depth = 0; depth < 2; depth++) {
            var next = [];
            frontier.forEach(function (fid) {
                (vm.edges || []).forEach(function (e) {
                    if (e.source === fid && !reached[e.target]) {
                        reached[e.target] = true;
                        depths[e.target] = depth + 1;
                        next.push(e.target);
                    }
                });
            });
            frontier = next;
        }
        var nodes = vm.nodes.filter(function (n) { return !!reached[n.id]; });
        var edges = vm.edges.filter(function (e) { return !!reached[e.source] && !!reached[e.target]; });
        // 焦点居中，depth=1 半径 180px，depth=2 半径 340px
        var positions = {};
        var CX = 600, CY = 360;
        positions[focusId] = { x: CX, y: CY };
        var depth1Nodes = nodes.filter(function (n) { return depths[n.id] === 1; });
        var depth2Nodes = nodes.filter(function (n) { return depths[n.id] === 2; });
        depth1Nodes.forEach(function (n, i) {
            var angle = (2 * Math.PI * i / Math.max(depth1Nodes.length, 1)) - Math.PI / 2;
            positions[n.id] = { x: Math.round(CX + 180 * Math.cos(angle)), y: Math.round(CY + 180 * Math.sin(angle)) };
        });
        depth2Nodes.forEach(function (n, i) {
            var angle = (2 * Math.PI * i / Math.max(depth2Nodes.length, 1)) - Math.PI / 2;
            positions[n.id] = { x: Math.round(CX + 340 * Math.cos(angle)), y: Math.round(CY + 340 * Math.sin(angle)) };
        });
        var outNodes = nodes.map(function (n) {
            var p = positions[n.id];
            return p ? Object.assign({}, n, { _layoutX: p.x, _layoutY: p.y }) : n;
        });
        return { nodes: outNodes, edges: edges, positions: positions, layoutHint: 'impact' };
    }

    function lens_sphere3d(vm) {
        // sphere3d 变换由 KgLensSphere3d.init() 处理，这里仅透传数据供 2D fallback
        var nodes = vm.nodes.map(function (n) {
            return Object.assign({}, n, { _layoutX: 600, _layoutY: 360 });
        });
        var positions = {};
        vm.nodes.forEach(function (n) { positions[n.id] = { x: 600, y: 360 }; });
        return { nodes: nodes, edges: vm.edges, positions: positions, layoutHint: 'sphere3d' };
    }

    var LENS_FNS = {
        orbit2d:   lens_orbit2d,
        structure: lens_structure,
        path:      lens_path,
        timeline:  lens_timeline,
        evidence:  lens_evidence,
        impact:    lens_impact,
        sphere3d:  lens_sphere3d
    };

    /**
     * applyLens — 应用镜头，返回 { nodes, edges, layoutHint }
     * @param {string} lensId
     * @param {Array}  rawNodes
     * @param {Array}  rawEdges
     * @param {string|null} focusId
     */
    function applyLens(lensId, rawNodes, rawEdges, focusId) {
        var fn = LENS_FNS[lensId] || lens_orbit2d;
        return fn({
            nodes: rawNodes || [],
            edges: rawEdges || [],
            focusId: focusId || null
        });
    }

    global.KgViewSwitcher = {
        LENSES: LENSES,
        getLensById: getLensById,
        getLensIds: getLensIds,
        isLensAvailable: isLensAvailable,
        loadLensPreference: loadLensPreference,
        saveLensPreference: saveLensPreference,
        applyLens: applyLens
    };

})(window);
