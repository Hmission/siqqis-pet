// kg_orbit_cube.js — Extracted from settings_kg_page.js (ADR-0201)
// Orbit navigation + Cube panorama renderer (~3189 lines)
// Closure deps bridged via window._kgShared
(function(window) {
    'use strict';
    var S = window._kgShared;

    function shouldRenderPanoramaCube(farLod) {
        var hasCube = (S.kgPanoramaCube.dimensions || []).length > 0;
        if (!hasCube) return false;
        if (shouldDockKgSteeringWheel()) return true;
        if (S.kgCurrentOnionMode() === 'sliceFocus' || S.kgCurrentOnionMode() === 'nodeFocus') return true;
        if (S.kgCurrentOnionMode() === 'faceFocus') return true;
        // ADR-0050 P67 · panorama 态画布中央只能有"魔方+环"，知识网仅在用户主动拖时由 mapOnion 展开；
        // 魔方在 panorama 态始终可见作为 3D 导航界面；ReactFlow 遮挡由 isPanoramaMode() 独立判断
        if (S.kgCurrentOnionMode() === 'panorama') return true;
        return S.kgMapFilter === 'all' && (currentSemanticZoomLevel() === 'far' || farLod);
    }

    function hideKgPanoramaCube() {
        var target = document.getElementById('kg-panorama-cube');
        if (target) target.hidden = true;
    }

    function hideDeprecatedMiniNav() {
        // Deprecated 2D mini nav has no DOM host; slice mode uses the latest docked 3D steering wheel.
    }

    function shouldDockKgSteeringWheel() {
        if (!S.kgCurrentSlice) return false;
        return S.kgCurrentSlice.id !== 'panorama' && S.kgCurrentSlice.kind !== 'panorama';
    }

    function findKgCubeContext(filter) {
        var dimensions = S.kgPanoramaCube.dimensions || [];
        for (var i = 0; i < dimensions.length; i += 1) {
            var face = dimensions[i] || {};
            if ((face.filter || 'all') === filter) return { face: face, slice: null };
            var slices = face.slices || [];
            for (var j = 0; j < slices.length; j += 1) {
                if ((slices[j].filter || 'all') === filter) return { face: face, slice: slices[j] };
            }
        }
        return null;
    }

    function renderKgCubelet(face, slice) {
        var layer = Math.max(1, Math.min(3, Number(slice.cubelet_layer) || 1));
        var label = String(slice.short_label || slice.title || '切片').slice(0, 4);
        var labelHtml = label.length > 2 ? '<i>' + S.escapeHtml(label.slice(0, 2)) + '</i><i>' + S.escapeHtml(label.slice(2)) + '</i>' : S.escapeHtml(label);
        return '<button class="kg-cubelet" type="button" data-depth-layer="' + layer + '" data-kg-cube-slice="' + S.escapeHtml(slice.filter || 'all') + '" data-kg-cube-label="' + S.escapeHtml(label) + '" title="' + S.escapeHtml(face.title || '') + ' / ' + S.escapeHtml(slice.title || '') + '">' +
            '<b>' + labelHtml + '</b><span>' + S.escapeHtml(String(slice.count == null ? 0 : slice.count)) + ' 项</span></button>';
    }

    function kgDynamicFaceLabel(face) {
        var labels = ((S.kgOnionViewModel.cube || {}).dynamic_labels || []);
        var hit = labels.find(function(item) { return String(item.face_id || '') === String((face && (face.id || face.key)) || ''); });
        return (hit && hit.label) ? String(hit.label) : String((face && (face.title || face.label)) || '维度');
    }

    function activeKgOrbitFace(dimensions) {
        var faces = dimensions || [];
        var targetFace = S.kgCubeActiveFace === 'panorama' ? (S.kgCubePanoramaFaces[0] || 'content') : S.kgCubeActiveFace;
        return faces.find(function(face) { return ((face.id || face.key) || '') === targetFace; }) || faces[0] || { id: 'content', title: '内容', slices: [] };
    }

    // ADR-0081 · 从 kgPanoramaCube.dimensions 动态重建 face rotation 映射
    // 解决不同领域 KG（road/disease/...）注入自定义维度 ID 后，
    // kgCubeFaceRotations 仍使用系统硬编码 ID 导致 nearestKgCubeFace → activeKgOrbitFace 断裂的问题。
    // 调用方：injectKgCubeFaces() 设置 dimensions 后调用此函数闭环。
    function syncKgCubeFaceRotations() {
        var dims = (S.kgPanoramaCube && S.kgPanoramaCube.dimensions) || [];
        if (!dims.length) return;
        var faces = dims.slice(0, 6);
        var yRotations = [0, -90, 180, 90];   // 4 个侧面（前/右/后/左）
        var xRotations = [-90, 90];            // 顶面 + 底面
        var rotations = { panorama: { x: -38, y: 42 } };
        faces.forEach(function(face, i) {
            var faceId = face.id || face.key || ('dim-' + i);
            if (i < 4) {
                rotations[faceId] = { x: 0, y: yRotations[i] };
            } else {
                rotations[faceId] = { x: xRotations[i - 4], y: 0 };
            }
        });
        // 覆盖只读 getter（kg_shared_state.js 注册时 configurable: true）
        Object.defineProperty(S, 'kgCubeFaceRotations', {
            get: function() { return rotations; },
            enumerable: true,
            configurable: true
        });
        // 同步 panorama 三面（取前 3 个维度）
        var panoramaIds = faces.slice(0, 3).map(function(f) { return f.id || f.key || ''; });
        Object.defineProperty(S, 'kgCubePanoramaFaces', {
            get: function() { return panoramaIds; },
            enumerable: true,
            configurable: true
        });
    }

    function resetKgOrbitExpansion() {
        S.kgOrbitPan = { x: 0, y: 0 };
        S.kgOrbitExpansion = 0;
        S.kgOrbitFocusId = '';
        S.kgOrbitExpandLevel = 0;              // Bug#3: 面切换时收拢旧展开层，防止多面叠加
        _kgActiveExpandedFaceId = null;
        _kgLastValidFocusAngle = null;       // ADR-0081 · 重置方向记忆，避免旧方向污染新面
        // 清旧展开层 DOM（keep orbit cluster 原节点不变）
        var cluster = document.querySelector('.kg-orbit-cluster');
        if (cluster) cluster.querySelectorAll('.kg-orbit-expanded-child').forEach(function(el) { el.remove(); });
        var edgeSvg = document.getElementById('kg-expand-edges-svg');
        if (edgeSvg) edgeSvg.innerHTML = '';
    }

    // Bug#3 单面锁：记录当前已展开的面 id（panorama 或具体 faceId）
    //   - panorama 模式下不展开
    //   - face 模式下展开前检查：同面不重建；异面先清旧面再展开
    var _kgActiveExpandedFaceId = null;

    // Ghost 子节点预览：画布拖动时展开焦点方向 L1 节点的下一级子节点（多层）
    // 设计契约：docs/platform/20260509_KG_CANVAS_DRAG_GHOST_CHILDREN_DESIGN_DELTA.md v1.1
    var _kgGhostParentIds = new Set();
    var _kgGhostDepth = 0;
    var _kgLastGhostFocusAngle = null;  // 最后一次 ghost 计算的焦点角，供 pointerup 时 persistent 复用
    var _kgLastValidFocusAngle = null;  // ADR-0081 · 最后一次有效的展开方向角，防止方向丢失时全周展开

    // 持久展开状态机：层数不设上限，每70px递进一步，拆到无孩子为止
    // 设计文档: 20260509_KG_PERSISTENT_EXPANSION_HOTZONE_EDGES_DESIGN.md v2.1
    var KG_EXPAND_HOT_RADIUS = 40;     // 热区半径（px）：魔方在此范围内→收拢（v2.1: 60→40 降低触发门槛）
    var KG_EXPAND_STEP = 70;           // 每步长对应多展开一层（步长较密便于微调）
    // kgOrbitExpandLevel moved to settings_kg_page.js; access via S.kgOrbitExpandLevel
    var _kgExpandingFromPointerup = false;  // 标记 persistent render 是在 pointerup 时触发（使用 ghost 角度）
    var _kgDragExpansionLastCall = 0;       // F2: debounce 拖拽推理展开，防快速连击重复 API 调用

    // 从 S.kgNavigationPan 反算展开焦点角（deg）：cube 位移方向取反，对应"视窗往左拖=右侧进入焦点"
    // 若在 pointerup 上下文中，优先复用 _kgLastGhostFocusAngle 以消除 ghost→persistent 位置跳变
    function kgExpansionFocusAngle() {
        if (_kgExpandingFromPointerup && _kgLastGhostFocusAngle !== null) {
            _kgLastValidFocusAngle = _kgLastGhostFocusAngle;
            return _kgLastGhostFocusAngle;
        }
        var dx = S.kgNavigationPan.x;
        var dy = S.kgNavigationPan.y;
        if (Math.sqrt(dx * dx + dy * dy) < 4) {
            // ADR-0081 · 方向丢失时回退到最后有效方向，防止全周围绕式展开
            return _kgLastValidFocusAngle;
        }
        var angle = Math.atan2(dy, dx) * 180 / Math.PI + 180;
        _kgLastValidFocusAngle = angle;
        return angle;
    }

    // 检测魔方是否在热区，更新展开档位并重渲
    // 设计文档: 20260509_KG_PERSISTENT_EXPANSION_HOTZONE_EDGES_DESIGN.md v2.1
    // v2.1 变更：panorama 与 faceFocus 均支持持久展开；面锁只在 faceFocus 模式介入
    function kgCheckHotzoneAndUpdateExpand() {
        if (S.kgCurrentOnionMode() !== 'panorama' && S.kgCurrentOnionMode() !== 'faceFocus') return;
        var currentFaceId = S.kgCubeActiveFace || 'panorama';
        // 面切换校验：仅在 faceFocus 模式下介入；panorama 使用 'panorama' 作为 faceId 跟踪，不触发清除
        if (S.kgCurrentOnionMode() === 'faceFocus'
                && currentFaceId !== _kgActiveExpandedFaceId
                && _kgActiveExpandedFaceId !== null) {
            // faceFocus 面切换：收拢旧展开
            S.kgOrbitExpandLevel = 0;
            var clusterOld = document.querySelector('.kg-orbit-cluster');
            if (clusterOld) clusterOld.querySelectorAll('.kg-orbit-expanded-child').forEach(function(el) { el.remove(); });
            var edgeSvgOld = document.getElementById('kg-expand-edges-svg');
            if (edgeSvgOld) edgeSvgOld.innerHTML = '';
        }
        var cube = document.getElementById('kg-panorama-cube');
        var canvas = document.getElementById('kg-map-canvas');
        if (!cube || !canvas || cube.hidden) { S.kgOrbitExpandLevel = 0; _kgActiveExpandedFaceId = null; return; }
        var cubeRect   = cube.getBoundingClientRect();
        var canvasRect = canvas.getBoundingClientRect();
        var cubeCx = cubeRect.left + cubeRect.width  / 2;
        var cubeCy = cubeRect.top  + cubeRect.height / 2;
        var canvasCx = canvasRect.left + canvasRect.width  / 2;
        var canvasCy = canvasRect.top  + canvasRect.height / 2;
        var dist = Math.sqrt(Math.pow(cubeCx - canvasCx, 2) + Math.pow(cubeCy - canvasCy, 2));
        var newLevel = dist < KG_EXPAND_HOT_RADIUS ? 0
            : Math.max(1, Math.floor((dist - KG_EXPAND_HOT_RADIUS) / KG_EXPAND_STEP) + 1);
        if (newLevel !== S.kgOrbitExpandLevel || currentFaceId !== _kgActiveExpandedFaceId) {
            S.kgOrbitExpandLevel = newLevel;
            _kgActiveExpandedFaceId = currentFaceId;
            // 断点4卫语：pointerup 上下文中若无方向信息，跳过渲染防止全周随机展开
            if (_kgExpandingFromPointerup && _kgLastGhostFocusAngle === null) return;
            kgOrbitExpandedRender();
        } else if (S.kgOrbitExpandLevel > 0) {
            // 档位未变，但方向可能因新一轮拖拽而更新，需重渲焦点锥
            if (_kgExpandingFromPointerup && _kgLastGhostFocusAngle === null) return;
            kgOrbitExpandedRender();
        }
    }

    // 拖动推理展开：方向判定 + API 拉取 + 合并 + 渲染（v0.2 新增 · 2026-05-22）
    // 串通 directionPeelAction 方向判定 → S.expandNodeNeighborhood subgraph API → S.mergeKgSubgraph → S.renderKgMap 链路
    function triggerDragReasoningExpansion() {
        // F2: 300ms debounce 防快速连击重复 API 调用（每次调用 _kgSubgraphAbortInflight 会杀死上一个请求）
        var now = Date.now();
        if (now - _kgDragExpansionLastCall < 300) return;
        _kgDragExpansionLastCall = now;

        if (S.kgCurrentOnionMode() !== 'panorama' && S.kgCurrentOnionMode() !== 'faceFocus') return;
        if (S.kgOrbitExpandLevel < 1) return;
        // 从 S.kgNavigationPan 反算方向，确定焦点 faceId
        var dx = S.kgNavigationPan.x;
        var dy = S.kgNavigationPan.y;
        if (Math.sqrt(dx * dx + dy * dy) < 8) return;
        // 利用 directionPeelAction 的相同逻辑判断方向面
        var peelResult = window.KgInteractionController.directionPeelAction({
            dx: dx, dy: dy,
            threshold: 80,
            diagonalEnabled: true
        });
        if (!peelResult || peelResult.action !== 'peel' || !peelResult.faceId) return;
        // 从焦点方向选取最近的 L1 orbit 节点作为 subgraph 入口
        var cluster = document.querySelector('.kg-orbit-cluster');
        if (!cluster) return;
        var l1Nodes = Array.prototype.slice.call(
            cluster.querySelectorAll('[data-kg-orbit-node]:not([data-kg-orbit-ghost])[data-kg-orbit-layer="1"]')
        );
        if (!l1Nodes.length) return;
        var focusAngleDeg = kgExpansionFocusAngle();
        if (focusAngleDeg === null) return;
        var candidates = l1Nodes.map(function(el) {
            var ox = Number(el.getAttribute('data-orbit-x') || el.dataset.orbitX || 0);
            var oy = Number(el.getAttribute('data-orbit-y') || el.dataset.orbitY || 0);
            var nodeAngle = Math.atan2(oy, ox) * 180 / Math.PI;
            return { el: el, diff: Math.abs(_kgAngleDiff(nodeAngle, focusAngleDeg)), id: el.getAttribute('data-kg-orbit-node') || '' };
        }).filter(function(c) { return c.diff <= 75 && c.id; });
        candidates.sort(function(a, b) { return a.diff - b.diff; });
        if (!candidates.length) return;
        var focusNodeId = candidates[0].id;
        var depth = Math.min(6, S.kgOrbitExpandLevel + 1);  // +1 给 backend 多一点展开余地
        S.expandNodeNeighborhood(focusNodeId, depth).then(function(data) {
            if (data) {
                S.renderKgMap(false);
                kgOrbitExpandedRender();
            }
        });
    }

    // 持久展开渲染：方向锥形展开（与 ghost 共用焦点角逻辑，只展开焦点方向 ±75° 内的 L1 父节点子层）
    // 设计变更：2026-05-10 全周→方向锥形，详见 20260509_KG_PERSISTENT_EXPANSION_HOTZONE_EDGES_DESIGN.md §3.1
    function kgOrbitExpandedRender() {
        var cluster = document.querySelector('.kg-orbit-cluster');
        // 清旧展开层 + 边线
        if (cluster) cluster.querySelectorAll('.kg-orbit-expanded-child').forEach(function(el) { el.remove(); });
        var edgeSvg = document.getElementById('kg-expand-edges-svg');
        if (edgeSvg) edgeSvg.innerHTML = '';
        if (S.kgOrbitExpandLevel === 0 || !cluster) return;
        var l1Nodes = Array.prototype.slice.call(
            cluster.querySelectorAll('[data-kg-orbit-node]:not([data-kg-orbit-ghost]):not([data-kg-expand-child])[data-kg-orbit-layer="1"]')
        );
        if (!l1Nodes.length) return;

        // 方向锥形：从 S.kgNavigationPan 反算焦点角，筛选 ±75° 内最近 1~2 个 L1 父节点
        var focusAngleDeg = kgExpansionFocusAngle();
        var l1Parents;
        if (focusAngleDeg !== null) {
            var candidates = l1Nodes.map(function(el) {
                var ox = Number(el.getAttribute('data-orbit-x') || el.dataset.orbitX || 0);
                var oy = Number(el.getAttribute('data-orbit-y') || el.dataset.orbitY || 0);
                var nodeAngle = Math.atan2(oy, ox) * 180 / Math.PI;
                var diff = Math.abs(_kgAngleDiff(nodeAngle, focusAngleDeg));
                return { el: el, diff: diff, ox: ox, oy: oy, nodeAngle: nodeAngle };
            }).filter(function(c) { return c.diff <= 75; });
            candidates.sort(function(a, b) { return a.diff - b.diff; });
            var selected = candidates.slice(0, 2);
            if (!selected.length) return;   // 焦点方向无匹配 L1 节点，不渲染
            l1Parents = selected.map(function(c) {
                return {
                    id: c.el.getAttribute('data-kg-orbit-node') || '',
                    angle: c.nodeAngle,
                    radius: Math.sqrt(c.ox * c.ox + c.oy * c.oy),
                    el: c.el
                };
            });
        } else {
            // 无方向（不应执行到此处，level=0 已提前 return），兜底全取
            l1Parents = l1Nodes.map(function(el) {
                var ox = Number(el.getAttribute('data-orbit-x') || el.dataset.orbitX || 0);
                var oy = Number(el.getAttribute('data-orbit-y') || el.dataset.orbitY || 0);
                return { id: el.getAttribute('data-kg-orbit-node') || '', angle: Math.atan2(oy, ox) * 180 / Math.PI, radius: Math.sqrt(ox * ox + oy * oy), el: el };
            });
        }

        // 相邻父节点角度碰撞检测：若两个 L1 父节点角差 < 50°，子节点扇形必然重叠，降为只展开最近1个
        if (l1Parents.length === 2) {
            var angleDiff = Math.abs(_kgAngleDiff(l1Parents[0].angle, l1Parents[1].angle));
            if (angleDiff < 50) l1Parents = [l1Parents[0]];
        }

        var layerParents = l1Parents;
        var allInjected = [];
        var globalSeenChildIds = new Set();  // 跨父节点全局去重（防止同一子节点被多个父节点重复展开）
        for (var d = 1; d <= S.kgOrbitExpandLevel; d++) {
            var result = _kgExpandedRenderLayer(cluster, layerParents, d, globalSeenChildIds);
            allInjected = allInjected.concat(result.injected);
            layerParents = result.nextParents;
            if (!layerParents.length) break;
        }
        // 渲染边线
        allInjected.forEach(function(item) { renderKgExpandEdge(item.parentEl, item.childEl); });
        // G-3 修复：注入后为展开子节点补绑 hover 弹窗（静态绑定在注入前执行，无法覆盖动态子节点）
        var _expandCluster = document.querySelector('.kg-orbit-cluster');
        if (_expandCluster) bindKgNodeHover(_expandCluster);
    }

    // 单层展开渲染（方向锥形），返回 { injected, nextParents }
    // globalSeenIds：跨父节点全局去重 Set（同一子节点不被多个父节点重复展开）
    function _kgExpandedRenderLayer(cluster, parents, depth, globalSeenIds) {
        if (!parents.length || depth < 1) return { injected: [], nextParents: [] };
        var maxPerParent = Math.max(2, 4 - Math.min(depth, 4));   // 深层少出节点，避免拥挤
        // 动态步长：基础大间距逐层稍缩，适配任意深度
        var radiusStep   = Math.max(52, 141 - depth * 24);
        var spreadDeg    = 50 + (depth - 1) * 20;   // d1=50°, d2=70°, d3=90° — 对齐设计规格 v1.2
        // ADR-0082 · 移除深度→透明度衰减（G2 修复 · 2026-05-25）
        // 洋葱年轮=导航工具（不是展示天花板），深层节点不应被视觉弱化
        var opacityVal   = 0.88;  // 统一不透明度，不随 depth 递减
        var scaleVal     = Math.max(0.52, 1.04 - depth * 0.12);  // 保留尺寸递减作为视觉层次
        var injected = [];
        var nextParents = [];
        // 收集已渲染的固有 orbit 节点 id（去重：不与 L1 环上节点重复）
        var existingOrbitIds = new Set();
        cluster.querySelectorAll('[data-kg-orbit-node]:not([data-kg-expand-child]):not([data-kg-orbit-ghost])').forEach(function(el) {
            var id = el.getAttribute('data-kg-orbit-node');
            if (id) existingOrbitIds.add(id);
        });
        if (!globalSeenIds) globalSeenIds = new Set();  // 兼容旧调用路径
        parents.forEach(function(parent) {
            var children = _kgGhostChildrenOf(parent.id, depth).slice(0, maxPerParent);
            if (!children.length) return;
            var ghostRadius = parent.radius + radiusStep;
            // 过滤掉重复节点后再计算角度，避免 i/length 偏移受过滤影响
            var validChildren = children.filter(function(child) {
                var cid = String(child.id || '');
                return !existingOrbitIds.has(cid) && !globalSeenIds.has(cid);
            });
            validChildren.forEach(function(child, i) {
                var cid = String(child.id || '');
                globalSeenIds.add(cid);
                var total = validChildren.length;
                var angleOffset = total > 1 ? -spreadDeg / 2 + (spreadDeg / (total - 1)) * i : 0;
                var gAngleDeg = parent.angle + angleOffset;
                var gAngleRad = gAngleDeg * Math.PI / 180;
                var gx = (ghostRadius * Math.cos(gAngleRad)).toFixed(1);
                var gy = (ghostRadius * Math.sin(gAngleRad)).toFixed(1);
                var btn = document.createElement('button');
                btn.className = 'kg-orbit-node kg-orbit-expanded-child';
                btn.type = 'button';
                btn.setAttribute('data-kg-expand-child', '1');
                btn.setAttribute('data-kg-expand-depth', String(depth));
                btn.setAttribute('data-kg-orbit-node', cid);
                btn.setAttribute('data-orbit-x', gx);
                btn.setAttribute('data-orbit-y', gy);
                btn.style.setProperty('--orbit-x', gx + 'px');
                btn.style.setProperty('--orbit-y', gy + 'px');
                btn.style.setProperty('--orbit-scale', scaleVal.toFixed(2));
                btn.style.setProperty('--orbit-opacity', opacityVal.toFixed(2));
                btn.style.setProperty('--orbit-z', '1');
                btn.innerHTML = '<b>' + S.escapeHtml((child.title || '').slice(0, 5)) + '</b>';
                cluster.appendChild(btn);
                btn.addEventListener('contextmenu', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    var n = S.kgNodeFromElement(btn);
                    if (n) S.showContextMenu(e, 'node', { node: n });
                });
                injected.push({ parentEl: parent.el || null, childEl: btn });
                nextParents.push({ id: cid, angle: gAngleDeg, radius: ghostRadius, el: btn });
            });
        });
        return { injected: injected, nextParents: nextParents };
    }

    // 渲染一条展开边线（父→子，贝塞尔曲线）
    function renderKgExpandEdge(parentEl, childEl) {
        var svg = document.getElementById('kg-expand-edges-svg');
        if (!svg || !parentEl || !childEl) return;
        try {
            var svgRect = svg.getBoundingClientRect();
            var pRect = parentEl.getBoundingClientRect();
            var cRect = childEl.getBoundingClientRect();
            var x1 = pRect.left + pRect.width  / 2 - svgRect.left;
            var y1 = pRect.top  + pRect.height / 2 - svgRect.top;
            var x2 = cRect.left + cRect.width  / 2 - svgRect.left;
            var y2 = cRect.top  + cRect.height / 2 - svgRect.top;
            var mx = (x1 + x2) / 2;
            var my = (y1 + y2) / 2 - 16;
            var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            path.setAttribute('d', 'M' + x1 + ',' + y1 + ' Q' + mx + ',' + my + ' ' + x2 + ',' + y2);
            path.setAttribute('class', 'kg-expand-edge');
            svg.appendChild(path);
        } catch (e) {}
    }

    // Ghost 边线渲染（拖拽中跟随，用独立 SVG 层防与持久边线串扰）
    function _kgGhostRenderEdge(parentEl, childEl) {
        var svg = document.getElementById('kg-ghost-edges-svg');
        if (!svg || !parentEl || !childEl) return;
        try {
            var svgRect = svg.getBoundingClientRect();
            var pRect = parentEl.getBoundingClientRect();
            var cRect = childEl.getBoundingClientRect();
            var x1 = pRect.left + pRect.width  / 2 - svgRect.left;
            var y1 = pRect.top  + pRect.height / 2 - svgRect.top;
            var x2 = cRect.left + cRect.width  / 2 - svgRect.left;
            var y2 = cRect.top  + cRect.height / 2 - svgRect.top;
            var mx = (x1 + x2) / 2;
            var my = (y1 + y2) / 2 - 16;
            var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            path.setAttribute('d', 'M' + x1 + ',' + y1 + ' Q' + mx + ',' + my + ' ' + x2 + ',' + y2);
            path.setAttribute('class', 'kg-ghost-edge');
            svg.appendChild(path);
        } catch (e) {}
    }

    function _kgAngleDiff(a, b) {
        var d = ((a - b + 540) % 360) - 180;
        return d;
    }

    // ── 节点 Hover 知识摘要弹窗 ──────────────────────────────────────────────
    // 设计契约：docs/platform/20260509_KG_NODE_OBSERVABILITY_HOVER_DESIGN.md
    var _kgPopoverTimer = null;
    var _kgPopoverHideTimer = null;

    function kgFindNodeById(nodeId) {
        if (!nodeId) return null;
        var dims = (S.kgPanoramaCube && S.kgPanoramaCube.dimensions) || [];
        for (var i = 0; i < dims.length; i++) {
            var slices = (dims[i].slices || dims[i].nodes || []);
            for (var j = 0; j < slices.length; j++) {
                var n = slices[j];
                if (String(n.id || n.filter || '') === String(nodeId)) return n;
                if (n.nodes) { for (var k = 0; k < n.nodes.length; k++) { if (String(n.nodes[k].id || '') === String(nodeId)) return n.nodes[k]; } }
            }
        }
        return null;
    }

    function getKgNodeSummary(nodeId) {
        var node = kgFindNodeById(nodeId);
        if (!node) return null;
        return {
            title:   node.display_name || node.title || node.label || node.id || nodeId,
            summary: node.summary || node.description || node.doc_excerpt || '',
            domain:  node.cluster || node.kind || node.type || '',
            source:  node.source_path || node.source_ref || '',
            tags:    node.tags || []
        };
    }

    function showKgNodePopover(anchorEl, nodeId) {
        clearTimeout(_kgPopoverTimer);
        clearTimeout(_kgPopoverHideTimer);
        _kgPopoverTimer = setTimeout(function() {
            var popover = document.getElementById('kg-node-popover');
            if (!popover) return;
            var data = getKgNodeSummary(nodeId);
            var title = data ? data.title : (nodeId || '');
            var summary = data ? (data.summary || '') : '';
            var domain  = data ? (data.domain || '') : '';
            var source  = data ? (data.source || '') : '';
            var tags    = data ? (data.tags || []) : [];
            if (!title) { popover.hidden = true; return; }
            var tagsHtml = tags.slice(0, 5).map(function(t) { return '<span class="kg-node-popover-tag">' + S.escapeHtml(String(t)) + '</span>'; }).join('');
            popover.innerHTML = (domain ? '<div class="kg-node-popover-domain">' + S.escapeHtml(domain) + '</div>' : '')
                + '<div class="kg-node-popover-title">' + S.escapeHtml(title) + '</div>'
                + (summary ? '<p class="kg-node-popover-summary">' + S.escapeHtml(summary.slice(0, 140)) + '</p>' : '')
                + (tagsHtml ? '<div class="kg-node-popover-tags">' + tagsHtml + '</div>' : '')
                + (source ? '<div class="kg-node-popover-source">' + S.escapeHtml(source.split('/').pop() || source) + '</div>' : '');
            popover.hidden = false;
            // 定位
            var rect = anchorEl.getBoundingClientRect();
            var pw = 240;
            var left = rect.left + rect.width / 2 - pw / 2;
            var top  = rect.top - 8;
            if (left + pw > window.innerWidth - 8) left = window.innerWidth - pw - 8;
            if (left < 8) left = 8;
            popover.style.left = left + 'px';
            popover.style.top  = (top - (popover.offsetHeight || 120)) + 'px';
            popover.style.opacity = '1';
        }, 120);
    }

    function scheduleKgPopoverHide() {
        clearTimeout(_kgPopoverTimer);
        clearTimeout(_kgPopoverHideTimer);
        _kgPopoverHideTimer = setTimeout(function() {
            var popover = document.getElementById('kg-node-popover');
            if (popover && !popover.matches(':hover')) { popover.style.opacity = '0'; setTimeout(function() { popover.hidden = true; }, 120); }
        }, 200);
    }

    function bindKgNodeHover(cluster) {
        if (!cluster) return;
        cluster.querySelectorAll('.kg-orbit-node,.kg-orbit-expanded-child').forEach(function(btn) {
            if (btn.dataset.kgHoverBound) return;
            btn.dataset.kgHoverBound = '1';
            var nodeId = btn.getAttribute('data-kg-orbit-node') || btn.getAttribute('data-kg-node-id') || '';
            btn.addEventListener('mouseenter', function() { showKgNodePopover(btn, nodeId); });
            btn.addEventListener('mouseleave', function() { scheduleKgPopoverHide(); });
        });
        // 弹窗 mouseleave 也触发隐藏
        var popover = document.getElementById('kg-node-popover');
        if (popover && !popover.dataset.kgHoverBound) {
            popover.dataset.kgHoverBound = '1';
            popover.addEventListener('mouseleave', scheduleKgPopoverHide);
        }
    }

    // ── 点击节点 → 治理卡 Dot 响应 ─────────────────────────────────────────
    // 设计契约: docs/platform/20260509_KG_NODE_OBSERVABILITY_HOVER_DESIGN.md §4
    var kgSelectedNodeForGovernance = null;

    function onKgOrbitNodeGovernanceSelect(nodeId) {
        kgSelectedNodeForGovernance = nodeId || null;
        refreshKgGovernanceDotsForNode(nodeId);
    }

    function refreshKgGovernanceDotsForNode(nodeId) {
        var statusRoot = document.querySelector('.kg-engine-status');
        if (!statusRoot) return;
        var node = nodeId ? kgFindNodeById(nodeId) : null;

        // 取节点满足的治理维度集合
        var satisfied = new Set();
        if (node) {
            (node.seven_eleven || []).forEach(function(d) { satisfied.add(d); });
            var nc = node.nine_can || {};
            (nc.satisfied || []).forEach(function(d) { satisfied.add(d); });
            var tg = node.trust_gates || {};
            (tg.satisfied || []).forEach(function(d) { satisfied.add(d); });
        }

        if (!nodeId || !node) {
            // 无选中节点：恢复全彩色
            statusRoot.classList.remove('kg-governance-node-selected');
            statusRoot.querySelectorAll('.kg-engine-dot').forEach(function(dot) {
                dot.classList.remove('kg-dot-satisfied');
            });
            var badge = document.getElementById('kg-node-governance-badge');
            if (badge) badge.remove();
            return;
        }

        // 选中状态：所有 dot 先灰化，满足的 dot 彩色
        statusRoot.classList.add('kg-governance-node-selected');
        statusRoot.querySelectorAll('.kg-engine-dot').forEach(function(dot) {
            var filter = dot.getAttribute('data-kg-map-filter') || '';
            var dimName = filter.replace('九可:', '');
            var isSatisfied = satisfied.has(filter) || satisfied.has(dimName);
            dot.classList.toggle('kg-dot-satisfied', isSatisfied);
        });

        // 显示当前节点标签
        var badge = document.getElementById('kg-node-governance-badge');
        var nodeTitle = (node && (node.display_name || node.title || node.label || nodeId)) || nodeId;
        if (!badge) {
            badge = document.createElement('div');
            badge.id = 'kg-node-governance-badge';
            badge.className = 'kg-node-governance-badge';
            statusRoot.parentElement && statusRoot.parentElement.insertBefore(badge, statusRoot);
        }
        badge.textContent = '节点: ' + nodeTitle;
    }

    function bindKgNodeGovernanceClick(cluster) {
        if (!cluster) return;
        cluster.querySelectorAll('.kg-orbit-node:not([data-kg-gov-click-bound])').forEach(function(btn) {
            btn.setAttribute('data-kg-gov-click-bound', '1');
            btn.addEventListener('click', function() {
                var nodeId = btn.getAttribute('data-kg-orbit-node') || '';
                if (!nodeId) return;
                // 如果同一节点再次点击 → 取消选中
                if (kgSelectedNodeForGovernance === nodeId) {
                    onKgOrbitNodeGovernanceSelect(null);
                } else {
                    onKgOrbitNodeGovernanceSelect(nodeId);
                }
            });
        });
    }

    // slice_id 到 map node type 的映射（前端 L4 atom 兜底：从 S.kgMapData.nodes 动态取样）
    var _KG_SLICE_TYPE_HINTS = {
        content_code: ['code', 'module'], content_doc: ['doc'], content_log: ['event'],
        content_config: ['config'], content_sop: ['doc'], content_rule: ['doc'],
        biz_siqqis_core: ['module', 'doc'], biz_onetake: ['feature', 'doc'], biz_meiyu: ['doc'],
        biz_shiliao: ['doc'], biz_open: ['api', 'doc'], biz_settings: ['doc', 'module'],
        tech_taiji: ['module', 'doc'], tech_firewall: ['module', 'doc'],
        tech_user: ['module', 'api'], tech_kg: ['doc', 'module'],
        tech_dws: ['doc', 'module'], tech_runtime: ['module'],
        gov_711: ['doc'], gov_nine_can: ['doc'], gov_three_iron: ['doc'],
        gov_human: ['doc'], gov_dry_run: ['doc'], gov_events: ['event'],
        state_ready: ['doc', 'module'], state_candidate: ['doc'], state_source: ['doc'],
        state_verify: ['doc'], state_owner: ['doc'], state_train: ['doc'],
        time_recent: ['event', 'doc'], time_repair: ['doc'], time_stale: ['doc'],
        time_replay: ['event'], time_publish: ['doc'], time_archive: ['doc']
    };

    // 从 parentId（可能是 face-entry:XXX 或 orbit shell id）取原始子节点列表
    // ID 对齐说明：
    //   全景 L1 节点 id = "face-entry:content"，orbit_shell 里对应 parent_id = "face:content"
    //   fallback 返回的 slice id = "slice_all"（无前缀），orbit_shell 里 parent_id = "slice:slice_all"
    //   L4 兜底：chain:* 节点从 S.kgMapData.nodes 动态取样知识原子（不依赖后端 orbit_shell L4 数据）
    function _kgGhostChildrenOf(parentId, depth) {
        var rawChildren = kgOrbitShellChildrenOf(parentId);
        // 规范化 1：face-entry:X → face:X（全景 L1 orbit 与 orbit_shell 的前缀不一致）
        if (!rawChildren.length && parentId.indexOf('face-entry:') === 0) {
            rawChildren = kgOrbitShellChildrenOf('face:' + parentId.slice('face-entry:'.length));
        }
        // 规范化 2：原始 slice id（无冒号前缀）→ slice:X（fallback 返回的 id 缺 slice: 前缀）
        if (!rawChildren.length && parentId.indexOf(':') === -1) {
            rawChildren = kgOrbitShellChildrenOf('slice:' + parentId);
        }
        // L4 兜底：chain:sliceId:relation → 从 S.kgMapData.nodes 按 slice type 动态取 3 个知识原子
        // 这使得即使后端 orbit_shell 无 level=3 节点，前端也能展开第四层（洋葱心）
        if (!rawChildren.length && parentId.indexOf('chain:') === 0) {
            var chainParts = parentId.split(':');  // ['chain', 'sliceId', 'relation']
            var sliceId = chainParts[1] || '';
            var typeHints = _KG_SLICE_TYPE_HINTS[sliceId] || [];
            var mapNodes = (typeof S.kgMapData !== 'undefined' && S.kgMapData && S.kgMapData.nodes) || [];
            var candidates = mapNodes.filter(function(n) {
                return !typeHints.length || typeHints.indexOf(String(n.type || '').toLowerCase()) !== -1;
            });
            if (!candidates.length) candidates = mapNodes;
            candidates = candidates.slice().sort(function(a, b) { return (b.degree || 0) - (a.degree || 0); });
            rawChildren = candidates.slice(0, 3).map(function(n, i) {
                var atomTitle = String(n.label || n.title || n.id || '知识点');
                if (atomTitle.length > 8) atomTitle = atomTitle.slice(0, 8);
                return { id: 'atom:' + parentId + ':' + (n.id || i), title: atomTitle, role: 'knowledge_atom' };
            });
        }
        // 兜底：face-entry depth=1 时从 panorama face.slices 合成子节点
        if (!rawChildren.length && depth === 1 && parentId.indexOf('face-entry:') === 0) {
            var faceId = parentId.replace('face-entry:', '');
            var src = activeKgGraphSource();
            var dimFaces = (src && src.dimensions) || (S.kgPanoramaCube.dimensions || []);
            var face = dimFaces.find(function(f) { return String(f.id || '') === faceId; });
            var slices = kgFaceSlices(face || { id: faceId });
            rawChildren = slices.slice(0, 4).map(function(sl) {
                return { id: sl.id || ('ghost:' + faceId + ':' + sl.title), title: sl.short_label || sl.title || '', role: 'slice' };
            });
        }
        return rawChildren;
    }

    // 在 cluster 中注入一圈 ghost 节点，返回注入的子节点 id 列表（供递归下一层使用）
    // globalSeenIds：跨父节点全局去重 Set，防止同一子节点被多个父节点重复展开
    function _kgGhostRenderLayer(cluster, parents, depth, globalSeenIds) {
        if (!parents.length || depth < 1) return [];
        var maxPerParent = Math.max(2, 4 - Math.min(depth, 4));         // d1→3, d2→2, d3→2
        // 动态步长：基础大间距逐层稍缩，适配任意深度
        var radiusStep = Math.max(52, 141 - depth * 24);
        var spreadDeg = 50 + (depth - 1) * 20;   // d1=50°, d2=70°, d3=90° — 对齐设计规格 v1.2
        // ADR-0082 · 移除深度→透明度衰减（G2 修复 · 2026-05-25）
        var opacityVal = 0.88;  // 统一不透明度
        var scaleVal = Math.max(0.52, 1.00 - depth * 0.12);  // 保留尺寸递减
        // 去重：收集已渲染的固有 orbit 节点 id
        var existingOrbitIds = new Set();
        cluster.querySelectorAll('[data-kg-orbit-node]:not([data-kg-orbit-ghost])').forEach(function(el) {
            var id = el.getAttribute('data-kg-orbit-node');
            if (id) existingOrbitIds.add(id);
        });
        if (!globalSeenIds) globalSeenIds = new Set();
        var nextParents = [];
        parents.forEach(function(parent) {
            var children = _kgGhostChildrenOf(parent.id, depth).slice(0, maxPerParent);
            if (!children.length) return;
            var ghostRadius = parent.radius + radiusStep;
            // 先过滤重复节点，再计算扇形角度偏移
            var validChildren = children.filter(function(child) {
                var cid = String(child.id || '');
                return !existingOrbitIds.has(cid) && !globalSeenIds.has(cid);
            });
            validChildren.forEach(function(child, i) {
                var cid = String(child.id || '');
                globalSeenIds.add(cid);
                var total = validChildren.length;
                var angleOffset = total > 1 ? -spreadDeg / 2 + (spreadDeg / (total - 1)) * i : 0;
                var ghostAngleDeg = parent.angle + angleOffset;
                var ghostAngleRad = ghostAngleDeg * Math.PI / 180;
                var gx = (ghostRadius * Math.cos(ghostAngleRad)).toFixed(1);
                var gy = (ghostRadius * Math.sin(ghostAngleRad)).toFixed(1);
                var btn = document.createElement('button');
                btn.className = 'kg-orbit-node kg-orbit-ghost-child';
                btn.type = 'button';
                btn.setAttribute('data-kg-orbit-ghost', '1');
                btn.setAttribute('data-kg-ghost-depth', String(depth));
                btn.setAttribute('data-orbit-x', gx);
                btn.setAttribute('data-orbit-y', gy);
                btn.style.setProperty('--orbit-x', gx + 'px');
                btn.style.setProperty('--orbit-y', gy + 'px');
                btn.style.setProperty('--orbit-scale', scaleVal.toFixed(2));
                btn.style.setProperty('--orbit-opacity', opacityVal.toFixed(2));
                btn.style.setProperty('--orbit-z', '1');
                btn.innerHTML = '<b>' + S.escapeHtml((child.title || '').slice(0, 5)) + '</b>';
                cluster.appendChild(btn);
                // Ghost 连线跟动：每注入一个 ghost 子节点立即画父→子的边线
                if (parent.el && btn) {
                    var parentEl = parent.el;
                    // 优先用注入时的引用；若无则从 DOM 回查（跨层父可能是 ghost 自身）
                    if (!parentEl || !parentEl.getAttribute) {
                        parentEl = cluster.querySelector('[data-kg-orbit-node="' + parent.id + '"]');
                    }
                    if (parentEl) _kgGhostRenderEdge(parentEl, btn);
                }
                nextParents.push({ id: cid, angle: ghostAngleDeg, radius: ghostRadius, el: btn });
            });
        });
        return nextParents;
    }

    function kgOrbitGhostUpdate(clientX, clientY) {
        if (S.kgCurrentOnionMode() !== 'panorama' && S.kgCurrentOnionMode() !== 'faceFocus') return;
        if (!S.kgMapPanning) return;
        // BUGFIX: 用 S.kgNavigationPan（魔方累位移）替代鼠标增量，确保方向/距离与持久展开一致
        var dx = S.kgNavigationPan.x;
        var dy = S.kgNavigationPan.y;
        var dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < 20) { kgOrbitGhostClear(); return; }

        // 视窗语义：魔方往右偏 → 右侧 L1 节点离中心更近 → 焦点在魔方位移方向 +180°
        var focusAngleDeg = Math.atan2(dy, dx) * 180 / Math.PI + 180;
        _kgLastGhostFocusAngle = focusAngleDeg;  // 记录供 pointerup persistent render 复用

        // C1 fix · Ghost 预览三档（设计文档 20260509 three-tier ghost preview）
        // [20, 80) → 深度1（L2 ghost）；[80, 150) → 深度2（L2+L3）；≥150 → 深度3（L2+L3+L4）
        var ghostDepth;
        if (dist < 20) {
            kgOrbitGhostClear(); return;
        } else if (dist < 80) {
            ghostDepth = 1;
        } else if (dist < 150) {
            ghostDepth = 2;
        } else {
            ghostDepth = 3;
        }
        if (ghostDepth === 0) { kgOrbitGhostClear(); return; }

        var cluster = document.querySelector('.kg-orbit-cluster');
        if (!cluster) return;
        var l1Nodes = Array.prototype.slice.call(cluster.querySelectorAll('[data-kg-orbit-node]:not([data-kg-orbit-ghost])[data-kg-orbit-layer="1"]'));
        if (!l1Nodes.length) return;

        // 选出焦点方向 ±75° 内最近 1~2 个 L1 节点
        var candidates = l1Nodes.map(function(el) {
            var ox = Number(el.dataset.orbitX || 0);
            var oy = Number(el.dataset.orbitY || 0);
            var nodeAngle = Math.atan2(oy, ox) * 180 / Math.PI;
            var diff = Math.abs(_kgAngleDiff(nodeAngle, focusAngleDeg));
            return { el: el, diff: diff, angle: nodeAngle, ox: ox, oy: oy };
        }).filter(function(c) { return c.diff <= 75; });
        candidates.sort(function(a, b) { return a.diff - b.diff; });
        var selected = candidates.slice(0, 2);

        // 防抖：父节点集合 + 深度都没变则跳过
        var newParentIds = new Set(selected.map(function(c) { return c.el.getAttribute('data-kg-orbit-node') || ''; }));
        var same = (ghostDepth === _kgGhostDepth) && (newParentIds.size === _kgGhostParentIds.size);
        if (same) {
            newParentIds.forEach(function(id) { if (!_kgGhostParentIds.has(id)) same = false; });
        }
        if (same) return;

        // 清除旧 ghost，注入新 ghost（多层）
        cluster.querySelectorAll('.kg-orbit-ghost-child').forEach(function(el) { el.remove(); });
        // 同步清 ghost 边线
        var ghostEdges = document.getElementById('kg-ghost-edges-svg');
        if (ghostEdges) ghostEdges.innerHTML = '';
        _kgGhostParentIds = newParentIds;
        _kgGhostDepth = ghostDepth;
        if (!selected.length) return;

        // 构建 L1 父节点描述供递归使用
        var l1Parents = selected.map(function(c) {
            var parentRadius = Math.sqrt(c.ox * c.ox + c.oy * c.oy);
            return { id: c.el.getAttribute('data-kg-orbit-node') || '', angle: c.angle, radius: parentRadius };
        });

        // 相邻父节点角度碰撞检测：两节点角差 < 50° → 降为 1 个
        if (l1Parents.length === 2) {
            var angleDiff = Math.abs(_kgAngleDiff(l1Parents[0].angle, l1Parents[1].angle));
            if (angleDiff < 50) l1Parents = [l1Parents[0]];
        }

        // 逐层渲染，每层输出作为下层父节点
        var layerParents = l1Parents;
        var ghostGlobalSeenIds = new Set();  // ghost 跨父节点全局去重
        for (var d = 1; d <= ghostDepth; d++) {
            layerParents = _kgGhostRenderLayer(cluster, layerParents, d, ghostGlobalSeenIds);
            if (!layerParents.length) break;
        }
    }

    function kgOrbitGhostClear() {
        var cluster = document.querySelector('.kg-orbit-cluster');
        _kgGhostParentIds = new Set();
        _kgGhostDepth = 0;
        // 清 ghost 边线
        var ghostEdgeSvg = document.getElementById('kg-ghost-edges-svg');
        if (ghostEdgeSvg) ghostEdgeSvg.innerHTML = '';
        if (!cluster) return;
        var ghosts = Array.prototype.slice.call(cluster.querySelectorAll('.kg-orbit-ghost-child'));
        if (!ghosts.length) return;
        ghosts.forEach(function(el) { el.classList.add('fading'); });
        setTimeout(function() { ghosts.forEach(function(el) { if (el.parentNode) el.remove(); }); }, 160);
    }

    function activeKgGraphSource() {
        return (S.kgGraphSources.sources || []).find(function(source) {
            return String(source.id || '') === String(S.kgActiveGraphSourceId || '');
        }) || null;
    }

    function renderKgGraphSourceSwitch() {
        var target = document.getElementById('kg-graph-source-switch');
        if (!target) return;
        var sources = S.kgGraphSources.sources || [];
        if (!sources.length) {
            target.innerHTML = '';
            return;
        }
        var activeSource = activeKgGraphSource() || sources[0] || {};
        var activeLabel = activeSource.title || activeSource.id || '系统 KG';
        var menu = sources.map(function(source) {
            var status = source.status || 'pending';
            var active = String(source.id || '') === String(S.kgActiveGraphSourceId || '');
            // F3 修复 (2026-05-14): 仅 pending 状态完全 disabled；preview 可点击带 toast 提示
            var disabled = status === 'pending' ? ' disabled' : '';
            var wipAttr = status !== 'ready' ? ' data-wip="' + S.escapeHtml(status === 'preview' ? 'planned-preview' : 'planned-next') + '" aria-disabled="' + (status === 'pending' ? 'true' : 'false') + '"' : '';
            return '<button type="button" data-kg-graph-source="' + S.escapeHtml(source.id || '') + '" data-kg-graph-source-status="' + S.escapeHtml(status) + '" class="' + (active ? 'active' : '') + (status === 'preview' ? ' preview' : '') + '"' + disabled + wipAttr + ' title="' + S.escapeHtml(source.copy || '') + '">' +
                S.escapeHtml(source.title || source.id || '图谱源') + (status === 'ready' ? '' : '<small>' + S.escapeHtml(status) + '</small>') +
                '</button>';
        }).join('');
        target.innerHTML = '<details class="kg-source-dropdown" data-kg-source-dropdown><summary><span>当前图谱</span><b>' + S.escapeHtml(activeLabel) + '</b><i>▾</i></summary><div class="kg-nav-menu">' + menu + '</div></details>';
    }

    function bindKgGraphSourceSwitch() {
        var target = document.getElementById('kg-graph-source-switch');
        if (!target || target.dataset.kgSourceBound === '1') return;
        target.dataset.kgSourceBound = '1';
        target.addEventListener('click', function(event) {
            var button = event.target.closest('[data-kg-graph-source]');
            if (!button || button.disabled) return;
            // F3 修复 (2026-05-14): preview 状态提示但不切换
            var sourceStatus = button.getAttribute('data-kg-graph-source-status') || '';
            if (sourceStatus === 'preview') {
                if (typeof S.appendKgAskMessage === 'function') {
                    S.appendKgAskMessage('assistant', '<div class="kg-ask-card-title">图谱源预览</div><div>' + S.escapeHtml(button.getAttribute('title') || '该图谱源正在预览接入中') + '</div>');
                }
                return;
            }
            S.kgActiveGraphSourceId = button.getAttribute('data-kg-graph-source') || S.kgActiveGraphSourceId;
            var source = activeKgGraphSource();
            S.kgOrbitShell = (source && source.orbit_shell) || S.kgPanoramaCube.orbit_shell || {};
            resetKgOrbitExpansion();
            renderKgGraphSourceSwitch();
            S.renderKgMap();
        });
    }

    function kgOrbitShellNodeById(id) {
        return (S.kgOrbitShell.nodes || []).find(function(node) { return String(node.id || '') === String(id || ''); }) || null;
    }

    function kgOrbitShellChildrenOf(id) {
        // ADR-20260713 · panorama face-entry 桥接：face-entry:space → 该面 L1 真实 shell 节点
        // 全景拖拽时 face-entry 节点是合成锚点，真实子节点在 orbit shell 中按 face_id 分组
        if (typeof id === 'string' && id.indexOf('face-entry:') === 0) {
            var bridgeFaceId = id.slice('face-entry:'.length);
            return (S.kgOrbitShell.nodes || []).filter(function(node) {
                return Number(node.level || 1) === 1
                    && String(node.parent_id || '') === ''
                    && String(node.face_id || '') === bridgeFaceId;
            });
        }
        return (S.kgOrbitShell.nodes || []).filter(function(node) { return String(node.parent_id || '') === String(id || ''); });
    }

    var kgFaceFallbackSlices = {
        content: ['主题脉络', '知识颗粒', '素材结构', '语义标签', '内容边界'],
        business: ['用户目标', '场景任务', '价值路径', '角色关系', '交付结果'],
        technical: ['前端组件', '接口入口', '状态流转', '渲染层', '测试守门'],
        governance: ['责任边界', '可信闸门', '确认状态', '治理队列', '复盘沉淀'],
        state: ['健康状态', '运行信号', '告警趋势', '刷新节律', '恢复动作'],
        time: ['近期变化', '版本节点', '证据时间', '演进阶段', '保鲜周期', '历史趋势', '季节性', '养护周期', '寿命预测'],
        // ADR-20260713-C · 道路KG面6→9切片扩展：每面9个方块对应魔方3×3网格
        causal: ['重载交通', '温度变化', '路基强度', '施工质控', '排水系统', '日常养护', '材料老化', '设计缺陷', '环境侵蚀'],
        metrics: ['PCI指标', 'RQI指标', 'RDI指标', 'SRI指标', 'PSSI指标', 'PQI综合', '病害密度', '修补率', '衰减速率'],
        indicator: ['PCI指标', 'RQI指标', 'RDI指标', 'SRI指标', 'PSSI指标', 'PQI综合', '病害密度', '修补率', '衰减速率'],
        spatial: ['路段分布', '路网拓扑', '地理区位', '交通荷载', '气候分区', '养护布局', '材料圈', '行政边界', '高程地形'],
        space: ['路段分布', '路网拓扑', '地理区位', '交通荷载', '气候分区', '养护布局', '材料圈', '行政边界', '高程地形'],
        solution: ['铣刨重铺', '薄层罩面', '微表处', '就地热再生', '路基注浆', '裂缝封灌', '排水改造', '加铺层', '日常保养'],
        evidence: ['检测报告', '取芯数据', '弯沉检测', '探地雷达', '图像识别', '人工巡检', '历史记录', '实验数据', '专家意见']
    };

    function kgFallbackSlicesForFace(face) {
        var faceId = String((face && face.id) || 'content');
        var titles = kgFaceFallbackSlices[faceId] || kgFaceFallbackSlices.content;
        return titles.map(function(title, index) {
            return {
                id: 'front:' + faceId + ':' + index,
                title: title,
                short_label: title.slice(0, 4),
                filter: 'front:' + faceId + ':' + index,
                cubelet_layer: index < 4 ? 1 : (index < 8 ? 2 : 3),
                count: 3
            };
        });
    }

    function kgFaceSlices(face) {
        var slices = ((face && face.slices) || []).filter(function(slice) {
            return slice && (slice.title || slice.short_label || slice.filter || slice.id);
        });
        return slices.length ? slices : kgFallbackSlicesForFace(face || {});
    }

    function kgFrontChildrenForOrbitNode(nodeId, face) {
        if (!nodeId) return [];
        var faceId = String((face && face.id) || S.kgCubeActiveFace || 'content');
        var cleanId = String(nodeId).replace(/^slice:/, '').replace(/^front:/, '');
        var base = (kgFaceFallbackSlices[faceId] || kgFaceFallbackSlices.content).slice(0, 3);
        return base.map(function(title, index) {
            return {
                id: 'front-child:' + cleanId + ':' + index,
                title: title,
                short_label: title.slice(0, 4),
                filter: 'front-child:' + cleanId + ':' + index,
                parent_id: nodeId,
                face_id: faceId,
                role: 'front_leaf',
                level: 2 + index % 2,
                count: 0
            };
        });
    }

    var kgOrbitSectors = [
        { id: 'capability', title: '能力', start: -154, end: -116, radius: 232, keywords: ['SIQQIS_CORE','引擎','能力','智能体','agent','engine'] },
        { id: 'doc', title: '文档', start: -112, end: -76, radius: 244, keywords: ['文档','SOP','规则','设计','doc','md'] },
        { id: 'code', title: '代码', start: -70, end: -34, radius: 236, keywords: ['代码','函数','模块','api','service','script'] },
        { id: 'governance', title: '治理', start: -24, end: 14, radius: 230, keywords: ['治理','711','九可','三铁律','确认','责任'] },
        { id: 'evidence', title: '证据', start: 26, end: 64, radius: 246, keywords: ['证据','来源','校验','追溯','验证'] },
        { id: 'event', title: '事件', start: 76, end: 114, radius: 238, keywords: ['事件','时间','回放','新近','变化'] },
        { id: 'business', title: '业务', start: 126, end: 164, radius: 232, keywords: ['业务','美育','史料','OneTake','开放平台'] },
        { id: 'risk', title: '缺口', start: 176, end: 214, radius: 248, keywords: ['缺','待','风险','过期','blocked'] },
        { id: 'reuse', title: '复用', start: 226, end: 264, radius: 240, keywords: ['复用','通用','训练','激活','持续'] }
    ];

    function kgOrbitSectorForSlice(slice, index) {
        var text = [slice.title, slice.short_label, slice.filter, slice.id].join(' ');
        for (var i = 0; i < kgOrbitSectors.length; i += 1) {
            var sector = kgOrbitSectors[i];
            if ((sector.keywords || []).some(function(keyword) { return text.indexOf(keyword) >= 0; })) return sector;
        }
        return kgOrbitSectors[index % kgOrbitSectors.length];
    }

    function kgOrbitSectorAngle(sector, localIndex, localCount) {
        var count = Math.max(1, localCount || 1);
        var t = (localIndex + 1) / (count + 1);
        return Number(sector.start) + (Number(sector.end) - Number(sector.start)) * t;
    }

    function kgSingleFaceOrbitAngle(index, total) {
        var count = Math.max(1, total || 1);
        return -90 + (360 / count) * index;
    }

    function kgOrbitShellSectorById(id) {
        var sectors = (S.kgOrbitShell.sectors || []);
        return sectors.find(function(sector) { return String(sector.id || sector.title || '') === String(id || ''); }) || null;
    }

    // ADR-0135 · 撤回 D-1 · orbit 年轮=导航工具（不是展示天花板）
    // 洋葱剥壳无上限：level 几就画几圈，每圈半径 = 184 + (level-1) * 42
    function kgOrbitShellRingForLevel(level) {
        var normalized = Math.max(1, Number(level || 1));
        var ring = (S.kgOrbitShell.rings || []).find(function(item) { return Number(item.level || 0) === normalized; });
        return ring || { level: normalized, radius: 184 + (normalized - 1) * 42 };
    }

    function kgOrbitDisplayRadius(level, rawRadius) {
        var normalized = Math.max(1, Number(level || 1));
        var fallback = 184 + (normalized - 1) * 42;
        var candidate = Number(rawRadius || fallback);
        return candidate;
    }

    // ADR-0135 F2 · 视口几何中心最近节点探测（拖动剥洋葱 focus 用）
    function _kgViewportCenterNearestNode() {
        var canvas = document.getElementById('kg-map-canvas');
        if (!canvas) return null;
        var rect = canvas.getBoundingClientRect();
        var cx = rect.left + rect.width / 2;
        var cy = rect.top + rect.height / 2;
        // 若 ReactFlow 模式，反算视口中心到 SVG/ReactFlow 坐标
        var nodes = (S.kgMapData && S.kgMapData.nodes) || [];
        if (!nodes.length && S.kgMapFocus) return S.kgMapFocus.id;
        var best = null;
        var bestDist = Infinity;
        for (var i = 0; i < nodes.length; i++) {
            var n = nodes[i];
            var nx = Number(n.viewport_x) || (n.x || 0);
            var ny = Number(n.viewport_y) || (n.y || 0);
            var dx = nx - cx;
            var dy = ny - cy;
            var d = dx * dx + dy * dy;
            if (d < bestDist) { bestDist = d; best = n.id; }
        }
        return best || (S.kgMapFocus ? S.kgMapFocus.id : null);
    }

    function kgOrbitShellNodePool(dimensions) {
        var shellNodes = (S.kgOrbitShell.nodes || []);
        var face = activeKgOrbitFace(dimensions);
        var activeFaceId = face.id || face.key || 'content';
        // ADR-0248 · 当 dimensions 为空（如 settings_kg_page.js 双载覆盖）时，
        // 降级使用当前激活面 ID（kgCubeActiveFace），确保 demo 壳数据正确匹配面。
        if ((!dimensions || !dimensions.length) && S.kgCubeActiveFace && S.kgCubeActiveFace !== 'panorama') {
            activeFaceId = S.kgCubeActiveFace;
        }
        var focusNode = kgOrbitShellNodeById(S.kgOrbitFocusId);
        var focusChildren = focusNode ? kgOrbitShellChildrenOf(focusNode.id) : [];
        if (!shellNodes.length) return [];
        if (focusNode && focusChildren.length) {
            var keep = {};
            shellNodes.filter(function(node) { return node.parent_id === ('face:' + activeFaceId) || node.face_id === activeFaceId; }).forEach(function(node) { keep[node.id] = true; });
            keep[focusNode.id] = true;
            focusChildren.forEach(function(node) { keep[node.id] = true; });
            return shellNodes.filter(function(node) { return keep[node.id]; }).slice(0, 64);
        }
        if (S.kgCubeActiveFace === 'panorama') {
            // ADR-0135 · 全景态不阻断 orbit shell；以视口中心最近节点作为剥洋葱 focus
            // 但不渲染 dimensions 字典节点（避免与全景全图节点重复）
            var vpFocusId = _kgViewportCenterNearestNode();
            if (vpFocusId) S.kgOrbitFocusId = vpFocusId;
            if (!S.kgOrbitFocusId) return [];
            var vpFocus = kgOrbitShellNodeById(S.kgOrbitFocusId);
            if (!vpFocus) {
                // 以 mapData 节点构建假 shell 节点
                var fNode = S.kgFindNode(S.kgOrbitFocusId);
                if (!fNode) return [];
                vpFocus = { id: fNode.id, title: fNode.label || fNode.id, level: 1, role: 'focus', parent_id: 'panorama' };
                S.kgOrbitShell.nodes = S.kgOrbitShell.nodes || [];
                S.kgOrbitShell.nodes.push(vpFocus);
            }
            return [vpFocus];
        }
        // ADR-0248 · 放宽截断上限：旧版 20 限制 L1+L2 共两环，现升至 60 覆盖 L1-L3 三环，
        // 剩余深层节点由拖拽触发的 kgOrbitExpandedRender 按需展开。
        return shellNodes.filter(function(node) {
            return node.role !== 'dimension' && (node.parent_id === ('face:' + activeFaceId) || node.face_id === activeFaceId);
        }).slice(0, 60);
    }

    function buildKgOrbitShellNodes(dimensions) {
        var pool = kgOrbitShellNodePool(dimensions || []);
        if (!pool.length) return null;
        // 标签去重：统计同一扇区下同为第一层的节点数，多于一则加序号
        var sectorFirstCount = {};
        pool.forEach(function(raw) {
            var sId = raw.sector || 'misc';
            var level = Number(raw.level || 1);
            if (level === 1) sectorFirstCount[sId] = (sectorFirstCount[sId] || 0) + 1;
        });
        if (S.kgCubeActiveFace !== 'panorama') {
            return pool.map(function(raw, index) {
                var level = Math.max(1, Number(raw.level || 1));
                var ring = kgOrbitShellRingForLevel(level);
                var sector = kgOrbitShellSectorById(raw.sector) || kgOrbitSectorForSlice(raw, index);
                var rawTitle = raw.title || '切面';
                var sectorTitle = sector.title || raw.sector || '';
                // 同扇区同层多个节点→追加序号防重复
                var dedupTitle = rawTitle;
                if (level === 1 && (sectorFirstCount[sectorTitle] || 0) > 1) {
                    var sameIdx = pool.filter(function(p, pi) { return pi < index && (p.sector || 'misc') === sectorTitle && Number(p.level || 1) === 1; }).length;
                    dedupTitle = rawTitle + '·' + (sameIdx + 1);
                }
                return {
                    id: raw.id || ('shell:' + index),
                    title: dedupTitle,
                    type: '切面',
                    layer: level,
                    sector: sector.title || raw.sector || '',
                    why: raw.why || '来自当前图谱源 orbit_shell 的年轮切面。',
                    filter: raw.filter || 'all',
                    face: raw.face_id || '',
                    parentId: raw.parent_id || '',
                    role: raw.role || 'slice',
                    expandable: kgOrbitShellChildrenOf(raw.id || '').length > 0 || kgOrbitFilterHasNodes(raw.filter || 'all'),
                    angle: raw.angle == null ? kgSingleFaceOrbitAngle(index, pool.length) : Number(raw.angle),
                    radius: kgOrbitDisplayRadius(level, ring.radius)
                };
            });
        }
        var grouped = {};
        pool.forEach(function(node, index) {
            var level = Math.max(1, Number(node.level || 1));
            var sector = kgOrbitShellSectorById(node.sector) || kgOrbitSectorForSlice(node, index);
            var key = 'L' + level + ':' + (sector.id || sector.title || 'misc');
            if (!grouped[key]) grouped[key] = [];
            grouped[key].push({ node: node, index: index, level: level, sector: sector });
        });
        var nodes = [];
        Object.keys(grouped).forEach(function(key) {
            var items = grouped[key];
            items.forEach(function(item, localIndex) {
                var raw = item.node;
                var ring = kgOrbitShellRingForLevel(item.level);
                var angle = raw.angle == null ? kgOrbitSectorAngle(item.sector, localIndex, items.length) : Number(raw.angle);
                nodes.push({
                    id: raw.id || ('shell:' + item.index),
                    title: raw.title || '切面',
                    type: raw.role === 'dimension' ? '主切面' : '切面',
                    layer: item.level,
                    sector: item.sector.title || raw.sector || '',
                    why: raw.why || '来自当前图谱源 orbit_shell 的年轮切面。',
                    filter: raw.filter || 'all',
                    face: raw.face_id || '',
                    parentId: raw.parent_id || '',
                    role: raw.role || 'slice',
                    expandable: raw.role === 'dimension' || kgOrbitShellChildrenOf(raw.id || '').length > 0 || kgOrbitFilterHasNodes(raw.filter || 'all'),
                    angle: angle,
                    radius: kgOrbitDisplayRadius(item.level, ring.radius)
                });
            });
        });
        return nodes;
    }

    function kgOrbitLayerForSlice(slice, index) {
        var raw = Number(slice.level || slice.depth || slice.layer || 0);
        return Math.max(1, Math.min(3, raw || (index < 3 ? 1 : 2)));
    }

    function buildKgOrbitNodes(dimensions) {
        var faces = (dimensions || []).slice(0, 6);
        // ADR-20260713-E · panorama 判断仅依赖洋葱状态机（kgCurrentOnionMode），
        //   不依赖 kgCubeActiveFace（该变量在面聚焦过渡态可能仍为 'panorama'）。
        if (S.kgCurrentOnionMode() === 'panorama') {
            return buildKgPanoramaOrbitNodes(faces);
        }
        var face = activeKgOrbitFace(faces);
        if (S.kgOrbitFocusId) {
            var focusNode = kgOrbitShellNodeById(S.kgOrbitFocusId);
            var children = focusNode ? kgOrbitShellChildrenOf(focusNode.id) : [];
            var fallbackChildren = (!focusNode && !children.length) ? kgFrontChildrenForOrbitNode(S.kgOrbitFocusId, face) : [];
            var childNodes = (children.length ? children : fallbackChildren).slice(0, 12);
            if (childNodes.length) {
                return childNodes.map(function(raw, index) {
                    var level = Math.max(2, Number(raw.level || 2));
                    var ring = kgOrbitShellRingForLevel(level);
                    var sector = kgOrbitShellSectorById(raw.sector) || kgOrbitSectorForSlice(raw, index);
                    return {
                        id: raw.id || ('front-child:' + index),
                        title: raw.title || raw.short_label || '子切片',
                        type: '子切片',
                        layer: level,
                        sector: sector.title || raw.sector || '',
                        why: raw.why || '当前切片的下一圈知识节点。',
                        filter: raw.filter || 'all',
                        face: raw.face_id || face.id || '',
                        parentId: raw.parent_id || S.kgOrbitFocusId,
                        role: raw.role || 'front_leaf',
                        expandable: kgOrbitShellChildrenOf(raw.id || '').length > 0,
                        childrenCount: kgOrbitShellChildrenOf(raw.id || '').length,
                        angle: kgSingleFaceOrbitAngle(index, childNodes.length),
                        radius: kgOrbitDisplayRadius(level, ring.radius)
                    };
                });
            }
        }
        // ADR-20260713-C · 面聚焦态 orbit ring 应展示魔方面3×3网格（9个方块切片），
        //   而非 shell L1 节点。判断标准：非全景 + 无 orbit focus（未钻入具体节点）。
        //   shell 节点仅在 panorama / sliceFocus / nodeFocus 有 focusId 时作为数据源。
        var isFaceLevel = !S.kgOrbitFocusId && S.kgCubeActiveFace !== 'panorama';
        var shellNodes = null;
        if (!isFaceLevel) {
            shellNodes = buildKgOrbitShellNodes(dimensions || []);
        }
        if (shellNodes && shellNodes.length) return shellNodes;
        var nodes = [];
        var faceId = face.id || face.key || 'content';
        var faceTitle = face.title || face.label || '维度';
        var grouped = {};
        // ADR-20260713-F · 面聚焦态强制使用 fallback（9切片），因为实际 face.slices 可能只有6条
        var slicesForOrbit = isFaceLevel ? kgFallbackSlicesForFace(face || {}) : kgFaceSlices(face);
        slicesForOrbit.slice(0, 9).forEach(function(slice, sliceIndex) {
            var sector = kgOrbitSectorForSlice(slice, sliceIndex);
            if (!grouped[sector.id]) grouped[sector.id] = [];
            grouped[sector.id].push({ slice: slice, index: sliceIndex, sector: sector });
        });
        Object.keys(grouped).forEach(function(sectorId) {
            var items = grouped[sectorId];
            items.forEach(function(item, localIndex) {
                var slice = item.slice;
                var sector = item.sector;
                var angle = kgOrbitSectorAngle(sector, localIndex, items.length);
                var layer = kgOrbitLayerForSlice(slice, item.index);
                nodes.push({
                    id: 'slice:' + (slice.filter || slice.id || (faceId + '-' + item.index)),
                    title: slice.title || '切片',
                    type: faceTitle + '切片',
                    layer: layer,
                    sector: sector.title,
                    why: '属于“' + sector.title + '”扇区，用于解释当前' + faceTitle + '的下一层知识切面。',
                    filter: slice.filter || 'all',
                    face: faceId,
                    expandable: true,
                    childrenCount: Math.max(1, Number(slice.count || 0) || 3),
                    angle: kgSingleFaceOrbitAngle(item.index, kgFaceSlices(face).slice(0, 9).length),
                    radius: sector.radius + (layer - 1) * 24 + (localIndex % 2) * 8
                });
            });
        });
        return nodes.slice(0, 60);
    }

    function buildKgPanoramaOrbitNodes(faces) {
        return (faces || []).slice(0, 6).map(function(face, index) {
            var slices = kgFaceSlices(face);
            var representative = slices[0] || {};
            var title = representative.short_label || representative.title || kgDynamicFaceLabel(face);
            return {
                id: 'face-entry:' + (face.id || face.key || index),
                title: title,
                type: 'L1入口',
                layer: 1,
                sector: kgDynamicFaceLabel(face),
                why: '点击进入“' + kgDynamicFaceLabel(face) + '”的 360 度洋葱年轮。',
                filter: face.filter || (representative.filter || 'all'),
                face: face.id || face.key || '',
                parentId: '',
                role: 'face_entry',
                expandable: true,
                childrenCount: slices.length,
                angle: kgSingleFaceOrbitAngle(index, Math.max(1, (faces || []).slice(0, 6).length)),
                radius: 244
            };
        });
    }

    function buildKgOrbitLinks(nodes) {
        if ((S.kgOrbitShell.links || []).length) {
            var visibleIds = {};
            nodes.forEach(function(node) { visibleIds[node.id] = true; });
            return (S.kgOrbitShell.links || []).filter(function(link) {
                return visibleIds[link.source] && visibleIds[link.target];
            }).map(function(link) {
                return { source: link.source, target: link.target, relation: link.relation || 'orbit_shell' };
            });
        }
        var ids = {};
        nodes.forEach(function(node) { ids[node.id] = true; });
        var links = [];
        var semanticTargets = nodes.filter(function(node) { return node.id.indexOf('slice:') !== 0; }).map(function(node) { return node.id; });
        if (!semanticTargets.length) return links;
        nodes.filter(function(node) { return node.id.indexOf('slice:') === 0; }).forEach(function(slice, index) {
            var target = semanticTargets[index % semanticTargets.length];
            if (target) links.push({ source: slice.id, target: target, relation: 'slice->semantic' });
        });
        return links;
    }

    function renderKgOrbitSectorGuides(nodes) {
        var used = {};
        nodes.filter(function(node) { return node.sector && node.angle != null; }).forEach(function(node) {
            if (!used[node.sector]) used[node.sector] = { label: node.sector, angles: [] };
            used[node.sector].angles.push(Number(node.angle));
        });
        return Object.keys(used).map(function(key) {
            var guide = used[key];
            var angle = guide.angles.reduce(function(sum, item) { return sum + item; }, 0) / guide.angles.length;
            var rad = angle * Math.PI / 180;
            var x1 = 270 + Math.cos(rad) * 128;
            var y1 = 195 + Math.sin(rad) * 128;
            var x2 = 270 + Math.cos(rad) * 300;
            var y2 = 195 + Math.sin(rad) * 300;
            var tx = 270 + Math.cos(rad) * 318;
            var ty = 195 + Math.sin(rad) * 318;
            return '<line class="kg-orbit-sector-guide" x1="' + x1.toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) + '"></line>' +
                '<text class="kg-orbit-sector-label" x="' + tx.toFixed(1) + '" y="' + ty.toFixed(1) + '">' + S.escapeHtml(guide.label) + '</text>';
        }).join('');
    }

    // ADR-0082 · 移除距离→透明度衰减（G2 修复 · 2026-05-25）
    // 保留 scale 递减（远小近大），但 opacity 统一不衰减
    function scaleKgOrbitByDistance(distance) {
        var t = Math.max(0, Math.min(1, 1 - distance / 320));
        return {
            scale: 0.86 + t * 0.38,
            opacity: 0.88,
            z: Math.round(10 + t * 90)
        };
    }

    function applyKgOrbitLayout(cluster) {
        if (!cluster) return;
        var best = { id: '', distance: Infinity };
        cluster.querySelectorAll('[data-kg-orbit-node]').forEach(function(node) {
            var spread = 1 + S.kgOrbitExpansion;
            var x = Number(node.dataset.orbitX || 0) * spread + S.kgOrbitPan.x;
            var y = Number(node.dataset.orbitY || 0) * spread + S.kgOrbitPan.y;
            var distance = Math.sqrt(x * x + y * y);
            var visual = scaleKgOrbitByDistance(distance);
            node.style.setProperty('--orbit-pan-x', S.kgOrbitPan.x + 'px');
            node.style.setProperty('--orbit-pan-y', S.kgOrbitPan.y + 'px');
            node.style.setProperty('--orbit-expand', S.kgOrbitExpansion.toFixed(2));
            node.style.setProperty('--orbit-x', (Number(node.dataset.orbitX || 0) * spread).toFixed(1) + 'px');
            node.style.setProperty('--orbit-y', (Number(node.dataset.orbitY || 0) * spread).toFixed(1) + 'px');
            node.style.setProperty('--orbit-scale', visual.scale.toFixed(2));
            node.style.setProperty('--orbit-opacity', visual.opacity.toFixed(2));
            node.style.setProperty('--orbit-z', String(visual.z));
            if (distance < best.distance) best = { id: node.getAttribute('data-kg-orbit-node') || '', distance: distance };
        });
        var nodePositions = {};
        cluster.querySelectorAll('[data-kg-orbit-node]').forEach(function(node) {
            var spread = 1 + S.kgOrbitExpansion;
            var id = node.getAttribute('data-kg-orbit-node') || '';
            nodePositions[id] = {
                x: 310 + Number(node.dataset.orbitX || 0) * spread + S.kgOrbitPan.x,
                y: 215 + Number(node.dataset.orbitY || 0) * spread + S.kgOrbitPan.y
            };
        });
        cluster.querySelectorAll('[data-kg-orbit-link]').forEach(function(link) {
            var source = nodePositions[link.getAttribute('data-source') || ''];
            var target = nodePositions[link.getAttribute('data-target') || ''];
            if (!source || !target) return;
            link.setAttribute('x1', source.x.toFixed(1));
            link.setAttribute('y1', source.y.toFixed(1));
            link.setAttribute('x2', target.x.toFixed(1));
            link.setAttribute('y2', target.y.toFixed(1));
        });
        var activeFocusId = S.kgOrbitFocusId;
        cluster.querySelectorAll('[data-kg-orbit-node]').forEach(function(node) {
            node.classList.toggle('active', node.getAttribute('data-kg-orbit-node') === activeFocusId);
            node.setAttribute('data-kg-orbit-focus', node.getAttribute('data-kg-orbit-node') === activeFocusId ? '1' : '0');
        });
    }

    function focusKgOrbitNode(node, cluster) {
        if (!node) return;
        kgOrbitGhostClear();
        pulseKgNavigationTransition();
        S.kgOrbitFocusId = node.getAttribute('data-kg-orbit-node') || '';
        var focusNode = kgOrbitShellNodeById(S.kgOrbitFocusId);
        if (focusNode && kgOrbitShellChildrenOf(focusNode.id).length) {
            var graph = activeKgOrbitGraphData();
            S.kgMapFilter = (graph && graph.filter) || focusNode.filter || 'all';
            // PIT-034 fix: 确保通过合法状态机路径到达 sliceFocus
            // panorama/faceFocus → mapOnion → sliceFocus
            var currentMode = S.kgCurrentOnionMode();
            if (currentMode !== 'mapOnion' && currentMode !== 'sliceFocus') {
                S.setKgOnionMode('mapOnion', undefined, true);
            }
            S.setKgOnionMode('sliceFocus', node.getAttribute('data-kg-orbit-face') || S.kgCubeActiveFace || 'content');
            S.enterKgCurrentSlice(S.buildKgSlice('orbit-slice', {
                id: 'orbit:' + S.kgOrbitFocusId,
                title: '年轮切面 · ' + ((node.querySelector('b') && node.querySelector('b').textContent) || focusNode.title || S.kgOrbitFocusId),
                filter: S.kgMapFilter,
                profileFilter: S.kgMapFilter,
                nodes: (graph && graph.nodes) || [],
                nodeCount: graph ? graph.nodes.length : 0,
                edgeCount: graph ? graph.edges.length : 0,
                summary: '已把年轮切片咬合到中心知识网，可继续展开 L2/L3 或右键问谱。'
            }), { announce: false, render: false });
            S.kgOrbitPan = { x: 0, y: 0 };
            S.kgOrbitExpansion = 0;
            renderKgOrbitForActiveFace(document.getElementById('kg-panorama-cube'));
            S.renderKgMap(false);
            S.centerKgCurrentSliceAfterRender();
            return;
        }
        S.kgOrbitPan.x = -Number(node.dataset.orbitX || 0);
        S.kgOrbitPan.y = -Number(node.dataset.orbitY || 0);
        S.kgOrbitExpansion = 0;
        S.renderKgCanvasStrategy();
        renderKgOrbitForActiveFace(document.getElementById('kg-panorama-cube'));
        var nextCluster = document.querySelector('.kg-orbit-cluster');
        applyKgOrbitLayout(nextCluster || cluster || node.closest('.kg-orbit-cluster'));
    }

    function handleKgOrbitNodeClick(node, cluster) {
        if (!node) return;
        var nodeId = node.getAttribute('data-kg-orbit-node') || '';
        var role = node.getAttribute('data-kg-orbit-role') || '';
        var nodeType = (node.getAttribute('data-kg-orbit-type') || '').toLowerCase();
        if (role === 'dimension' || role === 'face_entry' || nodeId.indexOf('face:') === 0 || nodeId.indexOf('face-entry:') === 0) {
            // ADR-20260713-B-10 · P66 单击 face-entry orbit 节点仅视觉选中 · 不下钻
            //   之前调用 enterKgFaceFocusInline 会 setKgOnionMode('faceFocus') + renderKgPanoramaCube()
            //   导致 panorama → faceFocus 模式切换（完整下钻），违反 P66 三层交互合同。
            //   下钻唯二入口：双击该节点 → enterKgOnionDrillDown({kind:'face'}) / 右键菜单「展开切面」
            var faceId = node.getAttribute('data-kg-orbit-face') || nodeId.replace(/^face-entry:/, '').replace(/^face:/, '') || 'content';
            pulseKgNavigationTransition();
            S.kgOrbitFocusId = nodeId;
            document.querySelectorAll('[data-kg-orbit-node]').forEach(function(item) {
                var active = item.getAttribute('data-kg-orbit-node') === nodeId;
                item.classList.toggle('active', active);
                item.setAttribute('data-kg-orbit-focus', active ? '1' : '0');
            });
            // 仅旋转魔方面朝该维度，不改变 onionMode
            setKgCubeOrientation(faceId, 'main');
            S.kgOrbitPan.x = -Number(node.dataset.orbitX || 0);
            S.kgOrbitPan.y = -Number(node.dataset.orbitY || 0);
            S.kgOrbitExpansion = 0;
            applyKgOrbitLayout(node.closest('.kg-orbit-cluster'));
            return;
        }
        // ADR-0150 F-6: module 类型节点走 slice API 快路径（预计算切片 < 200ms）
        if (nodeType === 'module' && S.kgModuleIndex.length) {
            var titleEl = node.querySelector('b');
            var btnLabel = titleEl ? titleEl.textContent : nodeId;
            node.style.opacity = '0.6';
            S.fetchKgModuleSlice(nodeId).then(function(sliceData) {
                node.style.opacity = '';
                if (!sliceData) {
                    // 切片不可用，降级到原有 orbit 展开路径
                    if (kgOrbitShellChildrenOf(nodeId).length) { focusKgOrbitNode(node, cluster); return; }
                    expandKgOrbitNode(node);
                    return;
                }
                S.mergeKgSubgraph(sliceData.nodes || [], sliceData.edges || []);
                S.appendKgAskMessage('assistant', '<div class="kg-ask-card-title">模块切片展开 · ' +
                    S.escapeHtml(sliceData.module_id || btnLabel) + '</div>' +
                    '<div class="kg-evidence-line">' + (sliceData.nodes || []).length + ' 节点 · ' +
                    (sliceData.edges || []).length + ' 边 · ADR-0150 快路径</div>');
            });
            return;
        }
        if (kgOrbitShellChildrenOf(nodeId).length) {
            // ADR-20260713-B · P66 单击选中不下钻：有子节点的 orbit node 单击只做视觉高亮选中
            //   不调用 focusKgOrbitNode（会 setKgOnionMode sliceFocus → enterKgCurrentSlice 完整下钻）
            //   下钻唯二入口：双击该节点 / 右键菜单「展开切面」→ enterKgOnionDrillDown
            pulseKgNavigationTransition();
            S.kgOrbitFocusId = nodeId;
            document.querySelectorAll('[data-kg-orbit-node]').forEach(function(item) {
                var active = item.getAttribute('data-kg-orbit-node') === nodeId;
                item.classList.toggle('active', active);
                item.setAttribute('data-kg-orbit-focus', active ? '1' : '0');
            });
            // 居中视角到选中节点
            S.kgOrbitPan.x = -Number(node.dataset.orbitX || 0);
            S.kgOrbitPan.y = -Number(node.dataset.orbitY || 0);
            S.kgOrbitExpansion = 0;
            S.renderKgCanvasStrategy();
            renderKgOrbitForActiveFace(document.getElementById('kg-panorama-cube'));
            var nextCluster = document.querySelector('.kg-orbit-cluster');
            applyKgOrbitLayout(nextCluster || cluster || node.closest('.kg-orbit-cluster'));
            return;
        }
        if (node.getAttribute('data-kg-orbit-expandable') !== '1') {
            focusKgOrbitLeafNode(node);
            return;
        }
        expandKgOrbitNode(node);
    }

    function clearKgOrbitCenterPreview(cluster) {
        S.kgOrbitCenterPreviewId = '';
        renderKgOrbitAskPreview(null);
        var root = cluster || document.querySelector('.kg-orbit-cluster');
        if (!root) return;
        root.classList.remove('center-preview');
        root.querySelectorAll('[data-kg-orbit-node]').forEach(function(node) {
            node.classList.remove('center-preview');
            node.classList.remove('dragging');
            node.style.removeProperty('--orbit-drag-x');
            node.style.removeProperty('--orbit-drag-y');
            node.setAttribute('data-kg-orbit-center-preview', '0');
        });
    }

    function applyKgOrbitCenterPreview(node, cluster, dx, dy) {
        if (!node || !cluster) return false;
        node.style.setProperty('--orbit-drag-x', dx.toFixed(1) + 'px');
        node.style.setProperty('--orbit-drag-y', dy.toFixed(1) + 'px');
        var preview = window.KgInteractionController.orbitCenterPreviewState({
            nodeId: node.getAttribute('data-kg-orbit-node') || '',
            orbitX: node.dataset.orbitX,
            orbitY: node.dataset.orbitY,
            expansion: S.kgOrbitExpansion,
            panX: S.kgOrbitPan.x,
            panY: S.kgOrbitPan.y,
            dx: dx,
            dy: dy,
            threshold: 132
        });
        S.kgOrbitCenterPreviewId = preview.previewId;
        renderKgOrbitAskPreview({
            nodeId: preview.previewId || (node.getAttribute('data-kg-orbit-node') || ''),
            title: node.querySelector('b') ? node.querySelector('b').textContent : (node.getAttribute('data-kg-orbit-node') || '节点'),
            subtype: node.querySelector('span') ? node.querySelector('span').textContent : '',
            nearCenter: !!preview.nearCenter
        });
        cluster.classList.toggle('center-preview', preview.nearCenter);
        node.classList.toggle('center-preview', preview.nearCenter);
        node.setAttribute('data-kg-orbit-center-preview', preview.nearCenter ? '1' : '0');
        return preview.nearCenter;
    }

    function commitKgOrbitCenterPreview(node, cluster) {
        var shouldCommit = window.KgInteractionController.shouldCommitOrbitCenterPreview(
            node && node.getAttribute('data-kg-orbit-node'),
            S.kgOrbitCenterPreviewId
        );
        clearKgOrbitCenterPreview(cluster);
        if (shouldCommit) {
            S.appendKgAskMessage('assistant', '<div class="kg-ask-card-title">切片预览已确认</div><div class="kg-evidence-line">已按中心释放下钻：' + S.escapeHtml((node && node.querySelector('b') ? node.querySelector('b').textContent : '当前切片')) + '。</div><div class="kg-evidence-line">问谱台将跟进该切片的来源链、风险与推荐动作。</div>');
            handleKgOrbitNodeClick(node, cluster);
            return true;
        }
        applyKgOrbitLayout(cluster);
        return false;
    }

    function renderKgOrbitAskPreview(preview) {
        var log = document.getElementById('kg-ask-log');
        if (!log) return;
        var existing = document.getElementById('kg-ask-orbit-preview');
        if (!preview) {
            S.kgOrbitAskPreview = null;
            if (existing) existing.remove();
            return;
        }
        S.kgOrbitAskPreview = preview;
        S.hideKgAskEmpty();
        if (!existing) {
            existing = document.createElement('div');
            existing.id = 'kg-ask-orbit-preview';
            existing.className = 'kg-ask-msg preview';
            log.appendChild(existing);
        }
        var centerHint = preview.nearCenter ? '释放后将进入下钻并切到切片问谱。' : '继续拖向中心可进入切片下钻。';
        existing.innerHTML = '<div class="kg-ask-card-title">中心预览联动</div>' +
            '<div class="kg-evidence-line">当前节点：' + S.escapeHtml(preview.title || '切片节点') + '</div>' +
            '<div class="kg-evidence-line">切片类型：' + S.escapeHtml(preview.subtype || '知识切片') + '</div>' +
            '<div class="kg-evidence-line">' + centerHint + '</div>' +
            '<div class="kg-chip-row">' +
            '<span class="kg-chip">来源链预览</span><span class="kg-chip">风险预览</span><span class="kg-chip">推荐动作预览</span>' +
            '</div>';
        log.scrollTop = log.scrollHeight;
    }

    function snapKgOrbitFocus(cluster) {
        if (!cluster) return;
        var focus = cluster.querySelector('[data-kg-orbit-focus="1"]') || cluster.querySelector('[data-kg-orbit-node]');
        focusKgOrbitNode(focus, cluster);
    }

    function enterKgOrbitFocus(node) {
        if (!node) return;
        var face = node.getAttribute('data-kg-orbit-face') || 'content';
        var filter = node.getAttribute('data-kg-orbit-filter') || 'all';
        var type = node.getAttribute('data-kg-orbit-type') || '';
        var role = node.getAttribute('data-kg-orbit-role') || '';
        if (role === 'dimension' || type === '维度' || type === '主切面') {
            orientKgCubeFace(face, 'main');
            return;
        }
        if (type === '治理入口') {
            S.openKgGovernanceQueue(filter);
            return;
        }
        if (node.getAttribute('data-kg-orbit-expandable') !== '1') {
            focusKgOrbitLeafNode(node);
            return;
        }
        expandKgOrbitNode(node);
    }

    function expandKgOrbitNode(node) {
        if (!node) return;
        S.kgOrbitFocusId = node.getAttribute('data-kg-orbit-node') || '';
        var focusNode = kgOrbitShellNodeById(S.kgOrbitFocusId);
        var graph = activeKgOrbitGraphData();
        S.kgMapFilter = (graph && graph.filter) || (focusNode && focusNode.filter) || 'all';
        S.setKgOnionMode('sliceFocus', node.getAttribute('data-kg-orbit-face') || S.kgCubeActiveFace || 'content');
        S.enterKgCurrentSlice(S.buildKgSlice('orbit-slice', {
            id: 'orbit:' + S.kgOrbitFocusId,
            title: '年轮切面 · ' + ((node.querySelector('b') && node.querySelector('b').textContent) || (focusNode && focusNode.title) || S.kgOrbitFocusId),
            filter: S.kgMapFilter,
            profileFilter: S.kgMapFilter,
            nodes: (graph && graph.nodes) || [],
            nodeCount: graph ? graph.nodes.length : 0,
            edgeCount: graph ? graph.edges.length : 0,
            summary: '已把年轮切片咬合到中心知识网，可继续展开 L2/L3 或右键问谱。'
        }), { announce: false, render: false });
        S.resetKgSemanticFarView();
        S.renderKgMap(false);
        S.centerKgCurrentSliceAfterRender();
    }

    function focusKgOrbitLeafNode(node) {
        if (!node) return;
        pulseKgNavigationTransition();
        var nodeId = node.getAttribute('data-kg-orbit-node') || '';
        S.kgOrbitFocusId = nodeId;
        document.querySelectorAll('[data-kg-orbit-node]').forEach(function(item) {
            var active = item.getAttribute('data-kg-orbit-node') === nodeId;
            item.classList.toggle('active', active);
            item.setAttribute('data-kg-orbit-focus', active ? '1' : '0');
        });
        var titleEl = node.querySelector('b');
        var subEl = node.querySelector('span');
        var focusNode = kgOrbitShellNodeById(nodeId);
        var graph = activeKgOrbitGraphData();
        if (graph && graph.nodes.length) {
            S.kgMapFilter = graph.filter || S.kgMapFilter || 'all';
            S.setKgOnionMode('sliceFocus', node.getAttribute('data-kg-orbit-face') || S.kgCubeActiveFace || 'content');
            S.enterKgCurrentSlice(S.buildKgSlice('orbit-chain', {
                id: 'orbit:' + nodeId,
                title: '语义链切面 · ' + (titleEl ? titleEl.textContent : ((focusNode && focusNode.title) || nodeId)),
                filter: S.kgMapFilter,
                profileFilter: S.kgMapFilter,
                nodes: graph.nodes,
                nodeCount: graph.nodes.length,
                edgeCount: graph.edges.length,
                summary: '已把语义链样本子图投到中心知识网，避免 L2/L3 只剩空壳。'
            }), { announce: false, render: false });
            S.resetKgSemanticFarView();
            S.renderKgMap(false);
            S.centerKgCurrentSliceAfterRender();
            return;
        }
        S.kgMapFocus = {
            id: nodeId,
            label: titleEl ? titleEl.textContent : nodeId,
            type_label: '叶子知识切片',
            state_label: '只读选中',
            owner_label: '前端画布',
            summary: '这是叶子节点，没有下一层知识网；点击只选中，不触发下钻。',
            trust_gates: { traceable: true, verifiable: true, accountable: false, ready: false, missing: ['责任记录'] },
            nine_can: { satisfied: ['可视化', '可操作'], missing: [] },
            seven_eleven: ['自描述', '自验证'],
            degree: 0,
            atom_dimensions: {
                content_dimension: { type: subEl ? subEl.textContent : '切片', source_ref: nodeId },
                business_dimension: { label: 'KG 画布' },
                technical_dimension: { label: 'frontend_orbit_leaf' },
                accountability: { owner: 'frontend-kg' },
                timeline: { lifecycle: S.kgCurrentOnionMode() }
            }
        };
        S.renderKgCanvasStrategy();
        S.renderKgDrawer(S.kgMapFocus);
    }

    function bindKgOrbitDrag(cluster) {
        if (!cluster || cluster.dataset.kgOrbitBound === '1') return;
        cluster.dataset.kgOrbitBound = '1';
        cluster.addEventListener('pointerdown', function(event) {
            if (event.button != null && event.button !== 0) return;
            if (event.target && event.target.closest && event.target.closest('[data-kg-orbit-tool]')) return;
            // ADR-0050 P68 · 不在 pointerdown 阶段 preventDefault，否则 Chromium 会抑制随后的合成 click 事件，
            // 导致 orbit-node 的 click handler（face_entry → enterKgFaceFocusInline）从不触发。
            // 仅 stopPropagation 阻止冒泡到 cube-stage 启动 cube 旋转拖拽；真正发生位移时再在 move 内 preventDefault。
            event.stopPropagation();
            var draggedNode = event.target && event.target.closest ? event.target.closest('[data-kg-orbit-node]') : null;
            // ADR-0050 P68 · pointerId 锁住本次 drag，避免 stale 闭包污染
            var pointerId = event.pointerId;
            var startX = event.clientX;
            var startY = event.clientY;
            var startPan = { x: S.kgOrbitPan.x, y: S.kgOrbitPan.y };
            var startExpansion = S.kgOrbitExpansion;
            var moved = false;
            // ADR-0050 P68 · 入场不抢 dragging 视觉，避免单点击也带上 dragging 抖动；首个 move 才提升
            // WAVE-G G2 rename · _orbitMove/_orbitUp（区分于 cube rotation drag handlers）
            function _orbitMove(moveEvent) {
                if (moveEvent.pointerId !== pointerId) return;
                if (!moved) {
                    moved = true;
                    if (draggedNode) draggedNode.classList.add('dragging');
                    cluster.classList.add('dragging');
                    cluster.classList.toggle('expanding', !draggedNode);
                }
                if (moveEvent.cancelable) moveEvent.preventDefault();
                var dx = moveEvent.clientX - startX;
                var dy = moveEvent.clientY - startY;
                if (draggedNode) {
                    applyKgOrbitCenterPreview(draggedNode, cluster, dx, dy);
                    return;
                }
                var distance = Math.sqrt(dx * dx + dy * dy);
                S.kgOrbitPan.x = startPan.x + dx * 0.18;
                S.kgOrbitPan.y = startPan.y + dy * 0.18;
                S.kgOrbitExpansion = Math.max(0, Math.min(1.35, startExpansion + distance / 220));
                applyKgOrbitLayout(cluster);
                // ADR-0248 · 拖拽同步推进持久展开层——旧版只更新 kgOrbitExpansion 缩放，
                // 从未更新 kgOrbitExpandLevel，导致 kgOrbitExpandedRender 永远不被触发，
                // 用户无论拖多远也只看到 kgOrbitShellNodePool 截断的 L1+L2。
                S.kgNavigationPan.x = -(S.kgOrbitPan.x);
                S.kgNavigationPan.y = -(S.kgOrbitPan.y);
                var newExpandLevel = distance < KG_EXPAND_HOT_RADIUS ? 0
                    : Math.max(1, Math.floor((distance - KG_EXPAND_HOT_RADIUS) / KG_EXPAND_STEP) + 1);
                if (newExpandLevel !== S.kgOrbitExpandLevel) {
                    S.kgOrbitExpandLevel = newExpandLevel;
                    kgOrbitExpandedRender();
                }
            }
            function _orbitUp(upEvent) {
                if (upEvent && upEvent.pointerId !== pointerId) return;
                cluster.classList.remove('dragging');
                cluster.classList.remove('expanding');
                window.removeEventListener('pointermove', _orbitMove);
                window.removeEventListener('pointerup', _orbitUp);
                window.removeEventListener('pointercancel', _orbitUp);
                if (draggedNode && moved) {
                    draggedNode.dataset.kgOrbitDragSuppress = '1';
                    commitKgOrbitCenterPreview(draggedNode, cluster);
                    return;
                }
                if (moved) applyKgOrbitLayout(cluster);
            }
            window.addEventListener('pointermove', _orbitMove);
            window.addEventListener('pointerup', _orbitUp);
            window.addEventListener('pointercancel', _orbitUp);
        });
    }

    function renderKgOrbitTools() {
        return '';
    }

    // 节点健康度档位 → 驱动 data-kg-health 厚边颜色
    // 设计契约: docs/platform/20260509_KG_NODE_OBSERVABILITY_HOVER_DESIGN.md §3
    function kgNodeHealthTier(node) {
        if (!node) return 'none';
        var score = node.nine_can_score;
        if (score == null && node.nine_can) score = (node.nine_can.score || node.nine_can.coverage);
        if (score == null && node.trust_gates) score = ((node.trust_gates.satisfied || []).length / 9);
        if (score == null) return 'none';
        var n = Number(score);
        if (isNaN(n)) return 'none';
        return n >= 0.75 ? 'high' : n >= 0.45 ? 'medium' : 'low';
    }

    function renderKgOrbitCluster(dimensions) {
        var nodes = buildKgOrbitNodes(dimensions || []);
        var links = buildKgOrbitLinks(nodes);
        var face = activeKgOrbitFace(dimensions || []);
        var faceTitle = face.title || face.label || '维度';
        var maskHtml = '<defs><mask id="kg-orbit-line-mask"><rect x="-420" y="-320" width="1460" height="1070" fill="white"></rect><circle cx="310" cy="215" r="150" fill="black"></circle></mask></defs>';
        var guideHtml = renderKgOrbitSectorGuides(nodes);
        var linkHtml = '<svg class="kg-orbit-links" viewBox="0 0 620 430" aria-hidden="true">' + maskHtml + guideHtml + links.map(function(link) {
            return '<line class="kg-orbit-link" mask="url(#kg-orbit-line-mask)" data-kg-orbit-link="1" data-source="' + S.escapeHtml(link.source) + '" data-target="' + S.escapeHtml(link.target) + '" data-relation="' + S.escapeHtml(link.relation) + '"></line>';
        }).join('') + '</svg><div class="kg-orbit-inner-mask" aria-hidden="true"></div>';
        var toolsHtml = renderKgOrbitTools();
        return '<div class="kg-orbit-cluster" aria-label="应用图标式知识网" data-kg-orbit-face="' + S.escapeHtml(face.id || face.key || 'content') + '" data-kg-orbit-face-title="' + S.escapeHtml(faceTitle) + '">' + linkHtml + '<div class="kg-orbit-center-preview" aria-hidden="true">释放展开</div>' + toolsHtml + nodes.map(function(node) {
            var rad = node.angle * Math.PI / 180;
            var x = Math.cos(rad) * node.radius;
            var y = Math.sin(rad) * node.radius;
            var focus = S.kgOrbitFocusId === node.id ? ' data-kg-orbit-focus="1"' : ' data-kg-orbit-focus="0"';
            var layer = Number(node.layer || 1);
            var expandable = node.expandable === true;
            var tip = [node.title, 'L' + layer, node.sector ? ('扇区：' + node.sector) : '', expandable ? (node.why || '点击展开这一层知识切面。') : '叶子节点：点击只选中，不下钻。'].filter(Boolean).join(' · ');
            var subtype = node.sector ? ('L' + layer + ' · ' + node.sector) : ('L' + layer + ' · ' + node.type);
            // 健康度厚边颜色：设计契约 20260509_KG_NODE_OBSERVABILITY_HOVER_DESIGN.md §3
            var health = kgNodeHealthTier(node);
            var healthAttr = health ? ' data-kg-health="' + health + '"' : '';
            var clusterAttr = node.cluster ? ' data-kg-cluster="' + S.escapeHtml(node.cluster) + '"' : '';
            var clusterColorStyle = node.cluster ? ';--kg-cluster-color:' + kgClusterColor(node.cluster) : '';
            return '<button class="kg-orbit-node' + (expandable ? '' : ' leaf') + '" type="button" data-kg-orbit-node="' + S.escapeHtml(node.id) + '" data-kg-orbit-type="' + S.escapeHtml(node.type) + '" data-kg-orbit-role="' + S.escapeHtml(node.role || '') + '" data-kg-orbit-layer="' + layer + '" data-kg-orbit-sector="' + S.escapeHtml(node.sector || '') + '" data-kg-orbit-filter="' + S.escapeHtml(node.filter) + '" data-kg-orbit-face="' + S.escapeHtml(node.face) + '" data-kg-orbit-expandable="' + (expandable ? '1' : '0') + '" data-kg-orbit-children-count="' + Number(node.childrenCount || 0) + '" data-orbit-x="' + x.toFixed(1) + '" data-orbit-y="' + y.toFixed(1) + '"' + clusterAttr + ' style="--orbit-x:' + x.toFixed(1) + 'px;--orbit-y:' + y.toFixed(1) + 'px' + clusterColorStyle + '" title="' + S.escapeHtml(tip) + '"' + focus + healthAttr + '><b>' + S.escapeHtml(node.title) + '</b><span>' + S.escapeHtml(subtype) + '</span></button>';
        }).join('') + '</div>';
    }

    function kgPolarToCartesian(cx, cy, radius, angle) {
        var rad = (angle - 90) * Math.PI / 180;
        return {
            x: cx + radius * Math.cos(rad),
            y: cy + radius * Math.sin(rad)
        };
    }

    function describeKgFaceRingSector(startAngle, endAngle, innerRadius, outerRadius) {
        var outerStart = kgPolarToCartesian(110, 110, outerRadius, startAngle);
        var outerEnd = kgPolarToCartesian(110, 110, outerRadius, endAngle);
        var innerEnd = kgPolarToCartesian(110, 110, innerRadius, endAngle);
        var innerStart = kgPolarToCartesian(110, 110, innerRadius, startAngle);
        var largeArc = Math.abs(endAngle - startAngle) <= 180 ? '0' : '1';
        return 'M ' + outerStart.x.toFixed(1) + ' ' + outerStart.y.toFixed(1) +
            ' A ' + outerRadius + ' ' + outerRadius + ' 0 ' + largeArc + ' 1 ' + outerEnd.x.toFixed(1) + ' ' + outerEnd.y.toFixed(1) +
            ' L ' + innerEnd.x.toFixed(1) + ' ' + innerEnd.y.toFixed(1) +
            ' A ' + innerRadius + ' ' + innerRadius + ' 0 ' + largeArc + ' 0 ' + innerStart.x.toFixed(1) + ' ' + innerStart.y.toFixed(1) +
            ' Z';
    }

    function kgFaceBandLabelPlacement(config) {
        var midAngle = (Number(config.start) + Number(config.end)) / 2;
        var radialOffset = Number(kgTuneValue('face_label_radial_offset') || 0);
        var point = kgPolarToCartesian(110, 110, Number(config.labelRadius) + radialOffset, midAngle);
        var labelAngle = ((midAngle % 360) + 360) % 360;
        var rotation = labelAngle > 90 && labelAngle < 270 ? labelAngle + 180 : labelAngle;
        return {
            x: point.x,
            y: point.y,
            rotation: rotation
        };
    }

    // W2-2 · 领域色色轮（与 kg_lens_sphere3d.js CLUSTER_COLORS 对齐）
    // 设计契约: docs/platform/20260509_KG_LENS_INTEGRATION_DOMAIN_COLOR_DESIGN.md §2
    var KG_CLUSTER_COLOR_RING = [
        '#5f55d6', '#22c55e', '#f59e0b', '#ef4444', '#06b6d4',
        '#a855f7', '#f97316', '#84cc16', '#ec4899', '#14b8a6'
    ];
    function kgClusterColor(clusterName) {
        if (!clusterName) return KG_CLUSTER_COLOR_RING[0];
        var hash = 0;
        for (var i = 0; i < clusterName.length; i++) hash = (hash * 31 + clusterName.charCodeAt(i)) & 0x7fffffff;
        return KG_CLUSTER_COLOR_RING[hash % KG_CLUSTER_COLOR_RING.length];
    }

    function kgHexToRgba(hex, alpha) {
        var value = String(hex || '#ffffff').replace('#', '');
        if (value.length === 3) value = value.split('').map(function(ch) { return ch + ch; }).join('');
        var intValue = parseInt(value || 'ffffff', 16);
        var r = (intValue >> 16) & 255;
        var g = (intValue >> 8) & 255;
        var b = intValue & 255;
        return 'rgba(' + r + ',' + g + ',' + b + ',' + Math.max(0, Math.min(1, Number(alpha))) + ')';
    }

    function kgTuneValue(key) {
        return S.kgCubeTuning[key] == null ? S.kgCubeTuningDefaults[key] : S.kgCubeTuning[key];
    }

    function kgCubeTuningSnapshot() {
        return Object.keys(S.kgCubeTuningDefaults).reduce(function(acc, key) {
            acc[key] = kgTuneValue(key);
            return acc;
        }, {});
    }

    function readKgCubeStoredPresets() {
        var builtins = Object.keys(S.kgCubeBuiltinPresets).reduce(function(acc, name) {
            acc[name] = Object.assign({}, S.kgCubeBuiltinPresets[name]);
            return acc;
        }, {});
        try {
            var saved = JSON.parse(localStorage.getItem(S.kgCubeTuningPresetKey) || '{}');
            return Object.assign(builtins, saved && typeof saved === 'object' ? saved : {});
        } catch (err) {
            return builtins;
        }
    }

    function writeKgCubeStoredPresets(presets) {
        var custom = Object.keys(presets || {}).reduce(function(acc, name) {
            if (!S.kgCubeBuiltinPresets[name]) acc[name] = presets[name];
            return acc;
        }, {});
        localStorage.setItem(S.kgCubeTuningPresetKey, JSON.stringify(custom));
    }

    function loadKgCubeStoredActive() {
        try {
            var saved = JSON.parse(localStorage.getItem(S.kgCubeTuningStorageKey) || '{}');
            if (saved && typeof saved === 'object') {
                S.kgCubeTuning = Object.assign({}, S.kgCubeTuningDefaults, saved);
            }
        } catch (err) {}
    }

    function saveKgCubeStoredActive(root) {
        localStorage.setItem(S.kgCubeTuningStorageKey, JSON.stringify(kgCubeTuningSnapshot()));
        flashKgCubeTunerStatus(root, '✓ 已保存');
    }

    function flashKgCubeTunerStatus(root, text) {
        var host = document.getElementById('kg-cube-tuner-host');
        var target = host || root || document.getElementById('kg-panorama-cube');
        var status = target && target.querySelector('[data-kg-cube-save-status]');
        if (!status) return;
        status.textContent = text || '✓ 已保存';
        status.style.display = 'inline';
        window.setTimeout(function() { status.style.display = 'none'; }, 1600);
    }

    loadKgCubeStoredActive();

    function applyKgCubeTuning(root) {
        var target = root || document.getElementById('kg-panorama-cube');
        if (!target) return;
        var visualCubeletGap = Math.max(0, Math.min(0.24, Number(kgTuneValue('cubelet_gap')) + (Number(kgTuneValue('face_gap')) - Number(S.kgCubeTuningDefaults.face_gap)) * 0.006));
        var visualCubeletSize = Math.max(0.28, Math.min(0.86, Number(kgTuneValue('cubelet_size')) + (Number(kgTuneValue('face_padding')) - Number(S.kgCubeTuningDefaults.face_padding)) * -0.006));
        target.style.setProperty('--kg-cube-stage-size', kgTuneValue('stage_size') + 'px');
        target.style.setProperty('--kg-cube-docked-stage-size', Math.max(220, Number(kgTuneValue('docked_stage_size')) || 0) + 'px');
        target.style.setProperty('--kg-cube-face-gap', kgTuneValue('face_gap') + 'px');
        target.style.setProperty('--kg-cube-face-padding', kgTuneValue('face_padding') + 'px');
        target.style.setProperty('--kg-cube-face-radius', kgTuneValue('face_radius') + 'px');
        target.style.setProperty('--kg-cubelet-radius', kgTuneValue('cubelet_radius') + 'px');
        target.style.setProperty('--kg-cubelet-bg', kgHexToRgba(kgTuneValue('cubelet_bg'), 0.9));
        target.style.setProperty('--kg-cubelet-label-font-size', kgTuneValue('label_css_font_size') + 'px');
        target.style.setProperty('--kg-cubelet-label-color', kgTuneValue('label_text_color'));
        target.style.setProperty('--kg-cubelet-label-bg', kgHexToRgba(kgTuneValue('label_box_bg'), kgTuneValue('label_box_alpha')));
        target.style.setProperty('--kg-cubelet-label-border', kgHexToRgba(kgTuneValue('label_box_border'), kgTuneValue('label_box_border_alpha')));
        target.style.setProperty('--kg-cubelet-label-radius', kgTuneValue('css_label_radius') + 'px');
        target.style.setProperty('--kg-cubelet-label-padding', kgTuneValue('css_label_padding') + 'px');
        target.style.setProperty('--kg-cubelet-label-line-height', kgTuneValue('css_label_line_height'));
        target.style.setProperty('--kg-face-band-fill', kgHexToRgba(kgTuneValue('face_fill'), kgTuneValue('face_fill_alpha')));
        target.style.setProperty('--kg-face-band-stroke', kgHexToRgba(kgTuneValue('face_stroke'), kgTuneValue('face_stroke_alpha')));
        target.style.setProperty('--kg-face-band-active-fill', kgHexToRgba(kgTuneValue('face_active_fill'), kgTuneValue('face_active_fill_alpha')));
        target.style.setProperty('--kg-face-band-active-stroke', kgHexToRgba(kgTuneValue('face_active_stroke'), kgTuneValue('face_active_stroke_alpha')));
        target.style.setProperty('--kg-face-band-label-color', kgTuneValue('face_label_color'));
        target.style.setProperty('--kg-face-band-active-label-color', kgTuneValue('face_active_label_color'));
        target.style.setProperty('--kg-face-band-font-size', kgTuneValue('face_label_font_size') + 'px');
        target.style.setProperty('--kg-face-band-stroke-width', kgTuneValue('face_stroke_width'));
        target.style.setProperty('--kg-hit-area-scale', kgTuneValue('hit_area_scale'));
        target.style.setProperty('--kg-hit-area-offset-x', kgTuneValue('hit_area_offset_x') + 'px');
        target.style.setProperty('--kg-hit-area-offset-y', kgTuneValue('hit_area_offset_y') + 'px');
        target.style.setProperty('--kg-hit-area-stroke', kgHexToRgba(kgTuneValue('hit_area_stroke'), kgTuneValue('hit_area_stroke_alpha')));
        target.style.setProperty('--kg-hit-area-fill', kgHexToRgba(kgTuneValue('hit_area_fill'), kgTuneValue('hit_area_alpha')));
        target.style.setProperty('--kg-return-pill-top', kgTuneValue('return_pill_top') + 'px');
        target.style.setProperty('--kg-return-pill-x', kgTuneValue('return_pill_x') + 'px');
        target.style.setProperty('--kg-return-pill-height', kgTuneValue('return_pill_height') + 'px');
        target.style.setProperty('--kg-return-pill-font-size', kgTuneValue('return_pill_font_size') + 'px');
        target.style.setProperty('--kg-return-pill-padding-x', kgTuneValue('return_pill_padding_x') + 'px');
        target.style.setProperty('--kg-return-pill-radius', kgTuneValue('return_pill_radius') + 'px');
        target.style.setProperty('--kg-return-pill-border-width', kgTuneValue('return_pill_border_width') + 'px');
        var frame = target.querySelector('[data-kg-cube-debug-frame]');
        if (frame) frame.style.display = kgTuneValue('show_preview_frame') ? 'block' : 'none';
        var hitRing = target.querySelector('[data-kg-cube-hit-ring]');
        if (hitRing) {
            var hitSize = Math.round(Number(kgTuneValue('hit_area_scale') || 1) * 100) + '%';
            hitRing.style.width = hitSize;
            hitRing.style.height = hitSize;
            hitRing.style.display = kgTuneValue('show_hit_area') ? 'block' : 'none';
        }
        var hotzoneGrid = target.querySelector('[data-kg-cube-hotzone-grid]');
        if (hotzoneGrid) {
            hotzoneGrid.classList.toggle('is-hotzone-debug', !!kgTuneValue('show_hit_area'));
            hotzoneGrid.classList.toggle('show-labels', !!kgTuneValue('hit_area_show_labels'));
            hotzoneGrid.setAttribute('aria-hidden', kgTuneValue('show_hit_area') ? 'false' : 'true');
            hotzoneGrid.querySelectorAll('[data-kg-cube-hotzone]').forEach(function(btn) {
                var index = Number(btn.getAttribute('data-kg-cube-hotzone')) || 0;
                btn.setAttribute('style', kgHotzoneCellStyle(index));
            });
        }
        if (window.KgPanoramaCubeWebGL && window.KgPanoramaCubeWebGL.applyParams) {
            var webglPatch = {};
            ['cubelet_size','cubelet_gap','cube_scale','cube_opacity','cube_emissive','cube_active_emissive','cube_inactive_opacity','edge_opacity','label_char_limit','label_font_px','label_font_weight','label_line_gap','label_text_color','label_box_bg','label_box_alpha','label_box_border','label_box_border_alpha','label_box_radius','label_box_padding','label_box_stroke_width','pp_saturation','pp_contrast','pp_brightness','pp_vignette'].forEach(function(key) {
                webglPatch[key] = kgTuneValue(key);
            });
            webglPatch.cubelet_gap = visualCubeletGap;
            webglPatch.cubelet_size = visualCubeletSize;
            window.KgPanoramaCubeWebGL.applyParams(webglPatch);
        }
    }

    function kgFaceBandConfig(face, index, total, businessIndex) {
        var count = Math.max(1, total || 6);
        var step = 360 / count;
        var gap = count > 6 ? 3 : 7;
        var start = -90 + index * step + gap;
        var end = -90 + (index + 1) * step - gap;
        if (count === 6 && businessIndex >= 0) {
            start = -30 + (index - businessIndex) * 60;
            end = start + 60;
        }
        return {
            start: start,
            end: end,
            labelRadius: kgTuneValue('face_label_radius') || 85,
            innerRadius: kgTuneValue('face_inner_radius') || 80,
            outerRadius: kgTuneValue('face_outer_radius') || 102
        };
    }

    function kgFaceBandEntries(dimensions) {
        var faces = (dimensions || []).slice(0, 6);
        var active = activeKgOrbitFace(faces);
        if (S.kgCubeActiveFace !== 'panorama') {
            // ADR-0081 · 优先使用 active.slices 生成九面环；若无 slices 数据则根据 faces 数据自动生成 9 个默认切片入口
            if (active && (active.slices || []).length) {
                return (active.slices || []).slice(0, 9).map(function(slice, index) {
                    return {
                        id: 'slice-' + (slice.filter || slice.id || index),
                        title: slice.short_label || slice.title || '切片',
                        filter: slice.filter || 'all',
                        kind: 'slice'
                    };
                });
            }
            // 兜底：从所有 faces 生成 9 个虚拟切片扇区
            var sliceKind = active && active.id ? active.id : 'content';
            var sliceLabel = active && active.title ? String(active.title).slice(0, 3) : '切面';
            var defaultSlices = [];
            for (var si = 0; si < 9; si++) {
                defaultSlices.push({
                    id: 'slice-auto-' + sliceKind + '-' + (si + 1),
                    title: sliceLabel + (si + 1),
                    filter: active && active.filter ? active.filter : 'all',
                    kind: 'slice'
                });
            }
            return defaultSlices;
        }
        return faces.map(function(face) {
            return {
                id: face.id || face.key || '',
                title: face.title || face.label || '维度',
                filter: face.filter || 'all',
                kind: 'face'
            };
        });
    }

    function renderKgFaceBand(dimensions) {
        var entries = kgFaceBandEntries(dimensions);
        var businessIndex = entries.findIndex(function(entry) { return entry.id === 'business'; });
        var visualSegments = [];
        var hitSegments = [];
        entries.forEach(function(entry, index) {
            var entryId = entry.id || '';
            var active = (entry.kind === 'face' && entryId === S.kgCubeActiveFace) || (entry.kind === 'slice' && entry.filter === S.kgMapFilter) ? ' active' : '';
            var config = kgFaceBandConfig(entry, index, entries.length, businessIndex);
            var divider = kgPolarToCartesian(110, 110, 105, config.start - 2);
            var label = kgFaceBandLabelPlacement(config);
            var actionAttr = entry.kind === 'slice' ? (' data-kg-cube-slice="' + S.escapeHtml(entry.filter || 'all') + '" data-kg-face-band-slice="1"') : (' data-kg-cube-orient="' + S.escapeHtml(entryId) + '"');
            var sectorPath = describeKgFaceRingSector(config.start, config.end, config.innerRadius, config.outerRadius);
            visualSegments.push('<g class="kg-face-band-item' + active + '" data-kg-face-band-visual="1" aria-label="' + S.escapeHtml(entry.title || '切面') + '">' +
                '<path class="kg-face-band-segment" d="' + describeKgFaceRingSector(config.start, config.end, config.innerRadius, config.outerRadius) + '"></path>' +
                '<line class="kg-face-band-divider" x1="110" y1="110" x2="' + divider.x.toFixed(1) + '" y2="' + divider.y.toFixed(1) + '"></line>' +
                '<text class="kg-face-band-label" x="0" y="0" transform="translate(' + label.x.toFixed(1) + ' ' + label.y.toFixed(1) + ') rotate(' + label.rotation.toFixed(1) + ')">' + S.escapeHtml(String(entry.title || '切面').slice(0, 4)) + '</text>' +
                '</g>');
            hitSegments.push('<g class="kg-face-band-hit-item' + active + '"' + actionAttr + ' data-kg-face-band="1" role="button" tabindex="0" aria-label="' + S.escapeHtml(entry.title || '切面') + '">' +
                '<path class="kg-face-band-hit-segment" d="' + sectorPath + '"></path></g>');
        });
        var label = entries.length === 9 ? '九面切片环' : '六分环带罗盘';
        return '<div class="kg-cube-capsules kg-face-band" aria-label="' + label + '"><svg class="kg-face-band-svg" viewBox="0 0 220 220" data-kg-face-band-svg="1">' + visualSegments.join('') + '</svg></div>' +
            '<div class="kg-face-band-hit-capsules" aria-label="' + label + '命中层"><svg class="kg-face-band-hit-svg" viewBox="0 0 220 220" data-kg-face-band-hit-svg="1">' + hitSegments.join('') + '</svg></div>';
    }

    function renderKgCenterAnchor(activeFace) {
        var mode = S.kgCurrentOnionMode();
        var title = '全景';
        var eyebrow = 'ONION';
        var copy = '选择一面开始剥洋葱';
        if (mode === 'faceFocus' || mode === 'sliceFocus') {
            title = kgDynamicFaceLabel(activeFace);
            eyebrow = mode === 'sliceFocus' ? 'SLICE' : 'FACE';
            copy = mode === 'sliceFocus' ? '当前切片年轮' : '当前维度年轮';
        }
        if (mode === 'nodeFocus') {
            eyebrow = 'NODE';
            copy = '叶子详情在右侧';
        }
        return '<div class="kg-center-anchor" data-kg-center-anchor="1" data-kg-center-mode="' + S.escapeHtml(mode) + '" aria-label="当前洋葱中心">' +
            '<small>' + S.escapeHtml(eyebrow) + '</small><b>' + S.escapeHtml(title) + '</b><span>' + S.escapeHtml(copy) + '</span></div>';
    }

    function renderKgOrbitForActiveFace(root) {
        // ADR-0081 · 放开 faceFocus 模式下的 L1 知识网刷新：面切换时必须更新 orbit 节点内容
        if (!root || !S.kgPanoramaCube || !S.kgPanoramaCube.dimensions) return;
        var stage = root.querySelector('.kg-cube-stage');
        if (!stage) return;
        // 允许首次渲染时没有旧 orbit-cluster，直接创建
        var current = stage.querySelector('.kg-orbit-cluster');
        var newClusterHtml = renderKgOrbitCluster((S.kgPanoramaCube.dimensions || []).slice(0, 6));
        if (current) {
            current.outerHTML = newClusterHtml;
        } else {
            stage.insertAdjacentHTML('beforeend', newClusterHtml);
        }
        var next = stage.querySelector('.kg-orbit-cluster');
        bindKgCubeClickTargets(root);
        applyKgOrbitLayout(next);
        if (next) bindKgNodeHover(next);
        if (next) bindKgNodeGovernanceClick(next);
    }

    function refreshKgFaceBand(root) {
        if (!root) return;
        var current = root.querySelector('.kg-face-band');
        if (!current) return;
        var stage = current.parentElement;
        root.querySelectorAll('.kg-face-band,.kg-face-band-hit-capsules').forEach(function(item) { item.remove(); });
        if (stage) stage.insertAdjacentHTML('beforeend', renderKgFaceBand((S.kgPanoramaCube.dimensions || []).slice(0, 6)));
        bindKgCubeClickTargets(root);
    }

    function renderKgCubeTuneInput(field) {
        var value = kgTuneValue(field.key);
        var type = field.type || 'range';
        var attrs = ' data-kg-cube-tune="' + S.escapeHtml(field.key) + '" data-kg-cube-tune-type="' + S.escapeHtml(field.valueType || 'number') + '"';
        if (type === 'checkbox') {
            return '<label><span>' + S.escapeHtml(field.label) + '</span><input type="checkbox"' + attrs + (value ? ' checked' : '') + '><span class="kg-cube-tuner-value">' + (value ? '开' : '关') + '</span></label>';
        }
        if (type === 'color') {
            return '<label><span>' + S.escapeHtml(field.label) + '</span><input type="color"' + attrs + ' value="' + S.escapeHtml(String(value)) + '"><span class="kg-cube-tuner-value">' + S.escapeHtml(String(value)) + '</span></label>';
        }
        return '<label><span>' + S.escapeHtml(field.label) + '</span><input type="' + S.escapeHtml(type) + '"' + attrs +
            ' min="' + S.escapeHtml(String(field.min)) + '" max="' + S.escapeHtml(String(field.max)) + '" step="' + S.escapeHtml(String(field.step || 1)) + '" value="' + S.escapeHtml(String(value)) + '">' +
            '<span class="kg-cube-tuner-value">' + S.escapeHtml(String(value)) + '</span></label>';
    }

    function kgHotzoneCellTunerSections() {
        var sections = [];
        for (var row = 0; row < 3; row++) {
            sections.push({
                title: '热区逐格 · ' + (row === 0 ? '上排' : row === 1 ? '中排' : '下排'),
                className: 'hotzone-cells',
                fields: [0, 1, 2].reduce(function(fields, col) {
                    var index = row * 3 + col;
                    var label = String(index + 1);
                    return fields.concat([
                        { key: 'hit_cell_' + index + '_x', label: label + ' X', min: -48, max: 48, step: 1 },
                        { key: 'hit_cell_' + index + '_y', label: label + ' Y', min: -48, max: 48, step: 1 },
                        { key: 'hit_cell_' + index + '_w', label: label + ' 宽', min: 0.55, max: 1.65, step: 0.01 },
                        { key: 'hit_cell_' + index + '_h', label: label + ' 高', min: 0.55, max: 1.65, step: 0.01 }
                    ]);
                }, [])
            });
        }
        return sections;
    }

    function renderKgCubeTuner() {
        var sections = [
            { title: '魔方', fields: [
                { key: 'stage_size', label: '舞台', min: 160, max: 280 },
                { key: 'docked_stage_size', label: '右上舞台', min: 220, max: 260 },
                { key: 'cube_scale', label: '实体', min: 0.72, max: 1.5, step: 0.01 },
                { key: 'cubelet_size', label: '小块', min: 0.36, max: 0.72, step: 0.01 },
                { key: 'cubelet_gap', label: '间距', min: 0.02, max: 0.12, step: 0.005 },
                { key: 'face_gap', label: '面缝', min: 2, max: 10 },
                { key: 'face_padding', label: '内距', min: 6, max: 22 }
            ] },
            { title: '文字', fields: [
                { key: 'label_char_limit', label: '字数', min: 1, max: 6 },
                { key: 'label_font_px', label: 'WebGL字', min: 18, max: 44 },
                { key: 'label_css_font_size', label: 'CSS字', min: 8, max: 22 },
                { key: 'label_line_gap', label: '行距', min: 18, max: 38 },
                { key: 'label_font_weight', label: '字重', min: 500, max: 950, step: 50 },
                { key: 'label_text_color', label: '字色', type: 'color', valueType: 'string' }
            ] },
            { title: '文字底框', fields: [
                { key: 'label_box_bg', label: '底色', type: 'color', valueType: 'string' },
                { key: 'label_box_alpha', label: '底透', min: 0.4, max: 1, step: 0.01 },
                { key: 'label_box_border', label: '边色', type: 'color', valueType: 'string' },
                { key: 'label_box_radius', label: '圆角', min: 6, max: 30 },
                { key: 'label_box_padding', label: '留白', min: 4, max: 18 },
                { key: 'css_label_radius', label: 'CSS圆角', min: 6, max: 22 }
            ] },
            { title: '六面环', fields: [
                { key: 'face_inner_radius', label: '内径', min: 72, max: 96 },
                { key: 'face_outer_radius', label: '外径', min: 90, max: 112 },
                { key: 'face_label_radius', label: '字线', min: 72, max: 98 },
                { key: 'face_label_radial_offset', label: '字偏', min: -10, max: 10, step: 0.5 },
                { key: 'face_label_font_size', label: '环字', min: 8, max: 18 },
                { key: 'face_label_color', label: '字色', type: 'color', valueType: 'string' },
                { key: 'face_active_label_color', label: '亮字', type: 'color', valueType: 'string' },
                { key: 'face_fill', label: '底色', type: 'color', valueType: 'string' },
                { key: 'face_fill_alpha', label: '底透', min: 0.1, max: 0.9, step: 0.01 },
                { key: 'face_active_fill', label: '亮底', type: 'color', valueType: 'string' },
                { key: 'face_stroke_width', label: '描边', min: 1, max: 5, step: 0.5 }
            ] },
            { title: '返回胶囊', fields: [
                { key: 'return_pill_top', label: '上移', min: -76, max: 18, step: 1 },
                { key: 'return_pill_x', label: '横移', min: -120, max: 120, step: 1 },
                { key: 'return_pill_height', label: '高度', min: 18, max: 46, step: 1 },
                { key: 'return_pill_font_size', label: '字号', min: 8, max: 18, step: 1 },
                { key: 'return_pill_padding_x', label: '宽边', min: 6, max: 28, step: 1 },
                { key: 'return_pill_radius', label: '圆角', min: 8, max: 999, step: 1 },
                { key: 'return_pill_border_width', label: '边框', min: 0, max: 4, step: 0.5 }
            ] },
            { title: 'WebGL', fields: [
                { key: 'cube_opacity', label: '面透', min: 0.35, max: 1, step: 0.01 },
                { key: 'cube_inactive_opacity', label: '暗面', min: 0.2, max: 1, step: 0.01 },
                { key: 'cube_emissive', label: '发光', min: 0, max: 0.7, step: 0.01 },
                { key: 'cube_active_emissive', label: '亮面', min: 0, max: 0.9, step: 0.01 },
                { key: 'edge_opacity', label: '边线', min: 0.1, max: 1, step: 0.01 }
            ] },
            { title: '后期效果', fields: [
                { key: 'pp_saturation', label: '饱和', min: 0, max: 3, step: 0.02 },
                { key: 'pp_contrast', label: '对比', min: 0.5, max: 2.4, step: 0.02 },
                { key: 'pp_brightness', label: '亮度', min: 0.45, max: 2.2, step: 0.02 },
                { key: 'pp_vignette', label: '暗角', min: 0, max: 1, step: 0.02 }
            ] },
            { title: '调试辅助', fields: [
                { key: 'show_preview_frame', label: '边界框', type: 'checkbox', valueType: 'boolean' },
                { key: 'show_hit_area', label: '热区显示', type: 'checkbox', valueType: 'boolean' },
                { key: 'hit_area_show_labels', label: '热区编号', type: 'checkbox', valueType: 'boolean' }
            ] },
            { title: '点击热区', fields: [
                { key: 'hit_area_scale', label: '整体缩放', min: 0.35, max: 1.4, step: 0.01 },
                { key: 'hit_area_offset_x', label: '整体 X', min: -80, max: 80, step: 1 },
                { key: 'hit_area_offset_y', label: '整体 Y', min: -80, max: 80, step: 1 },
                { key: 'hit_area_stroke', label: '框线色', type: 'color', valueType: 'string' },
                { key: 'hit_area_fill', label: '填充色', type: 'color', valueType: 'string' },
                { key: 'hit_area_alpha', label: '填充透', min: 0, max: 0.85, step: 0.01 },
                { key: 'hit_area_stroke_alpha', label: '框线透', min: 0, max: 1, step: 0.01 }
            ] }
        ].concat(kgHotzoneCellTunerSections());
        var presets = readKgCubeStoredPresets();
        var presetOptions = '<option value="">— 选择预设 —</option>' + Object.keys(presets).map(function(name) {
            return '<option value="' + S.escapeHtml(name) + '"' + (S.kgCubeTuningPresetName === name ? ' selected' : '') + '>' + S.escapeHtml(name) + '</option>';
        }).join('');
        return '<section class="kg-cube-tuner' + (S.kgCubeTunerOpen ? ' open' : '') + '" data-kg-cube-tuner><div class="kg-cube-tuner-head"><span><b>UI 实时调试面板</b><span class="kg-cube-tuner-kicker">魔方 / 文字 / 六面环 / 后期效果</span></span><button type="button" class="kg-cube-tuner-close" data-kg-cube-tuner-close title="退出调试面板" aria-label="退出调试面板">×</button></div>' +
            '<div class="kg-cube-tuner-preset" data-kg-cube-preset-bar><select data-kg-cube-preset-select>' + presetOptions + '</select>' +
            '<button type="button" data-kg-cube-preset-load>加载</button><button type="button" data-kg-cube-preset-save>另存为…</button><button type="button" data-kg-cube-preset-saveas>另存…</button>' +
            '<button type="button" class="danger" data-kg-cube-preset-delete>删除</button><button type="button" data-kg-cube-json-export>导出 JSON</button></div>' +
            '<button type="button" class="kg-cube-tuner-primary" data-kg-cube-save-active>应用并保存（本页生效）</button>' +
            '<div class="kg-cube-tuner-actions"><button type="button" data-kg-cube-reset-tuning>重置默认</button><button type="button" data-kg-cube-copy-json>复制参数</button></div>' +
            '<div class="kg-cube-tuner-status"><span class="kg-cube-tuner-dot connected"></span><span>localStorage 已连接</span><span class="kg-cube-tuner-save-status" data-kg-cube-save-status>✓ 已保存</span></div>' +
            sections.map(function(section) {
                return '<div class="kg-cube-tuner-section' + (section.className ? ' ' + S.escapeHtml(section.className) : '') + '"><div class="kg-cube-tuner-title">' + S.escapeHtml(section.title) + '</div><div class="kg-cube-tuner-grid">' +
                    section.fields.map(renderKgCubeTuneInput).join('') + '</div></div>';
            }).join('') +
            '<div class="kg-cube-json-overlay" data-kg-cube-json-overlay><pre data-kg-cube-json-content></pre><div class="kg-cube-json-actions"><button type="button" data-kg-cube-json-copy>复制到剪贴板</button><button type="button" data-kg-cube-json-close>关闭</button></div></div></section>';
    }

    function refreshKgCubeTunerInputs(host) {
        // 只更新输入控件的值，不替换 DOM。防止滚动条、焦点等 UI 状态丢失。
        var tuner = host.querySelector('[data-kg-cube-tuner]');
        if (!tuner) return;
        tuner.querySelectorAll('[data-kg-cube-tune]').forEach(function(input) {
            var key = input.getAttribute('data-kg-cube-tune');
            var valueType = input.getAttribute('data-kg-cube-tune-type') || 'number';
            var value = kgTuneValue(key);
            if (input.type === 'checkbox') {
                input.checked = !!value;
            } else if (input.type === 'color') {
                input.value = String(value);
            } else {
                input.value = String(value);
            }
            var valueEl = input.parentElement && input.parentElement.querySelector('.kg-cube-tuner-value');
            if (valueEl) valueEl.textContent = valueType === 'boolean' ? (value ? '开' : '关') : String(value);
        });
        // 同步 JSON overlay
        var jsonContent = host.querySelector('[data-kg-cube-json-content]');
        if (jsonContent) jsonContent.textContent = JSON.stringify(kgCubeTuningSnapshot(), null, 2);
    }

    function renderKgCubeTunerHost() {
        var host = document.getElementById('kg-cube-tuner-host');
        if (!host) return null;
        host.hidden = !S.kgCubeTunerOpen;
        host.classList.toggle('open', S.kgCubeTunerOpen);
        if (S.kgCubeTunerOpen && host.dataset.kgTunerRendered === '1') {
            // 面板已渲染，只刷新值，不重建 DOM
            refreshKgCubeTunerInputs(host);
        } else if (S.kgCubeTunerOpen) {
            host.innerHTML = renderKgCubeTuner();
            host.dataset.kgTunerRendered = '1';
        }
        return host;
    }

    function bindKgCubeTuner(root) {
        if (!root) return;
        function setKgCubeTunerOpen(open) {
            S.kgCubeTunerOpen = !!open;
            var host = renderKgCubeTunerHost();
            var tuner = host && host.querySelector('[data-kg-cube-tuner]');
            if (tuner) {
                tuner.classList.toggle('open', S.kgCubeTunerOpen);
            }
            var hint = root.querySelector('[data-kg-cube-tune-hint]');
            if (hint && S.kgCubeTunerOpen) hint.classList.add('fade');
            if (host) bindKgCubeTuner(root);
        }
        function toggleKgCubeTuner() {
            setKgCubeTunerOpen(!S.kgCubeTunerOpen);
        }
        function rerenderAfterPanelAction() {
            renderKgPanoramaCube();
        }
        function updateJsonOverlay(show) {
            var panelRoot = document.getElementById('kg-cube-tuner-host') || root;
            var overlay = panelRoot.querySelector('[data-kg-cube-json-overlay]');
            var content = panelRoot.querySelector('[data-kg-cube-json-content]');
            if (!overlay || !content) return;
            content.textContent = JSON.stringify(kgCubeTuningSnapshot(), null, 2);
            overlay.style.display = show ? 'block' : 'none';
        }
        var hint = root.querySelector('[data-kg-cube-tune-hint]');
        if (hint) window.setTimeout(function() { hint.classList.add('fade'); }, 4200);
        var stage = root.querySelector('.kg-cube-stage');
        if (stage && stage.dataset.kgCubeTunerBound !== '1') {
            stage.dataset.kgCubeTunerBound = '1';
            stage.addEventListener('click', function(event) {
                if (!event.shiftKey) return;
                event.preventDefault();
                event.stopPropagation();
                toggleKgCubeTuner();
            }, true);
        }
        if (!S.kgCubeTunerHotkeyBound) {
            S.kgCubeTunerHotkeyBound = true;
            document.addEventListener('keydown', function(event) {
                if (event.key !== 'F2') return;
                var target = document.getElementById('kg-panorama-cube');
                if (!target || target.hidden) return;
                event.preventDefault();
                toggleKgCubeTuner();
            });
        }
        var panelRoot = document.getElementById('kg-cube-tuner-host') || root;
        panelRoot.querySelectorAll('[data-kg-cube-tuner-close]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                event.stopPropagation();
                setKgCubeTunerOpen(false);
            });
        });
        // 修复2：阻止调试面板内滚轮事件冒泡到画布导致缩放
        var tunerEl = panelRoot.querySelector('[data-kg-cube-tuner]');
        if (tunerEl && !tunerEl.dataset.kgWheelBlocked) {
            tunerEl.dataset.kgWheelBlocked = '1';
            tunerEl.addEventListener('wheel', function(e) {
                // 只在面板内容可滚动时才拦截（面板有 overflow:auto）
                var isScrollable = tunerEl.scrollHeight > tunerEl.clientHeight;
                if (isScrollable) {
                    e.stopPropagation();
                }
            }, { passive: true });
        }
        // 修复3：自动保存定时器 — 每次参数变更后延迟保存到 localStorage
        var _kgTunerAutoSaveTimer = null;
        function scheduleAutoSave() {
            if (_kgTunerAutoSaveTimer) window.clearTimeout(_kgTunerAutoSaveTimer);
            _kgTunerAutoSaveTimer = window.setTimeout(function() {
                saveKgCubeStoredActive(root);
                flashKgCubeTunerStatus(root, '✓ 已自动保存');
            }, 800);
        }
        panelRoot.querySelectorAll('[data-kg-cube-tune]').forEach(function(input) {
            if (input.dataset.kgCubeTunerBound === '1') return;
            input.dataset.kgCubeTunerBound = '1';
            input.addEventListener('input', function() {
                var key = input.getAttribute('data-kg-cube-tune');
                var valueType = input.getAttribute('data-kg-cube-tune-type') || 'number';
                S.kgCubeTuning[key] = valueType === 'string' ? input.value : valueType === 'boolean' ? !!input.checked : Number(input.value);
                var valueEl = input.parentElement && input.parentElement.querySelector('.kg-cube-tuner-value');
                if (valueEl) valueEl.textContent = valueType === 'boolean' ? (input.checked ? '开' : '关') : String(input.value);
                applyKgCubeTuning(root);
                refreshKgFaceBand(root);
                renderKgOrbitForActiveFace(root);
                scheduleAutoSave();
            });
        });
        var presetSelect = panelRoot.querySelector('[data-kg-cube-preset-select]');
        var presetSaveBtn = panelRoot.querySelector('[data-kg-cube-preset-save]');
        function updatePresetSaveLabel() {
            if (!presetSaveBtn || !presetSelect) return;
            presetSaveBtn.textContent = presetSelect.value ? '覆盖「' + presetSelect.value + '」' : '另存为…';
        }
        if (presetSelect && presetSelect.dataset.kgCubeTunerBound !== '1') {
            presetSelect.dataset.kgCubeTunerBound = '1';
            presetSelect.addEventListener('change', function() {
                S.kgCubeTuningPresetName = presetSelect.value;
                updatePresetSaveLabel();
            });
            updatePresetSaveLabel();
        }
        panelRoot.querySelectorAll('[data-kg-cube-preset-load]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                var name = presetSelect && presetSelect.value;
                var presets = readKgCubeStoredPresets();
                if (!name || !presets[name]) return;
                S.kgCubeTuningPresetName = name;
                S.kgCubeTuning = Object.assign({}, S.kgCubeTuningDefaults, presets[name]);
                saveKgCubeStoredActive(root);
                rerenderAfterPanelAction();
            });
        });
        panelRoot.querySelectorAll('[data-kg-cube-preset-save],[data-kg-cube-preset-saveas]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                var forceNew = btn.hasAttribute('data-kg-cube-preset-saveas');
                var current = presetSelect && presetSelect.value;
                var name = forceNew || !current ? window.prompt('预设名称', current || 'KG 调试 ' + new Date().toISOString().slice(5, 16).replace('T', ' ')) : current;
                if (!name) return;
                name = String(name).trim();
                if (!name) return;
                var presets = readKgCubeStoredPresets();
                if (presets[name] && !S.kgCubeBuiltinPresets[name] && !window.confirm('覆盖预设「' + name + '」？')) return;
                if (S.kgCubeBuiltinPresets[name]) name = name + ' 副本';
                presets[name] = kgCubeTuningSnapshot();
                writeKgCubeStoredPresets(presets);
                S.kgCubeTuningPresetName = name;
                saveKgCubeStoredActive(root);
                rerenderAfterPanelAction();
            });
        });
        panelRoot.querySelectorAll('[data-kg-cube-preset-delete]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                var name = presetSelect && presetSelect.value;
                if (!name || S.kgCubeBuiltinPresets[name]) return;
                if (!window.confirm('删除预设「' + name + '」？')) return;
                var presets = readKgCubeStoredPresets();
                delete presets[name];
                writeKgCubeStoredPresets(presets);
                S.kgCubeTuningPresetName = '';
                rerenderAfterPanelAction();
            });
        });
        panelRoot.querySelectorAll('[data-kg-cube-save-active]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                saveKgCubeStoredActive(root);
            });
        });
        panelRoot.querySelectorAll('[data-kg-cube-json-export]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                updateJsonOverlay(true);
            });
        });
        panelRoot.querySelectorAll('[data-kg-cube-copy-json],[data-kg-cube-json-copy]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                var text = JSON.stringify(kgCubeTuningSnapshot(), null, 2);
                if (navigator.clipboard && navigator.clipboard.writeText) {
                    navigator.clipboard.writeText(text).then(function() { flashKgCubeTunerStatus(root, '✓ 已复制'); });
                } else {
                    updateJsonOverlay(true);
                }
            });
        });
        panelRoot.querySelectorAll('[data-kg-cube-json-close]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                updateJsonOverlay(false);
            });
        });
        panelRoot.querySelectorAll('[data-kg-cube-reset-tuning]').forEach(function(btn) {
            if (btn.dataset.kgCubeTunerBound === '1') return;
            btn.dataset.kgCubeTunerBound = '1';
            btn.addEventListener('click', function(event) {
                event.preventDefault();
                event.stopPropagation();
                S.kgCubeTuning = Object.assign({}, S.kgCubeTuningDefaults);
                S.kgCubeTuningPresetName = '';
                localStorage.removeItem(S.kgCubeTuningStorageKey);
                renderKgPanoramaCube();
            });
        });
    }

    function applyKgCubeRotation(cube, key) {
        if (!cube) return;
        var rotation = S.kgCubeRotation[key] || S.kgCubeRotation.main;
        cube.style.setProperty('--kg-cube-rot-x', rotation.x + 'deg');
        cube.style.setProperty('--kg-cube-rot-y', rotation.y + 'deg');
        if (key === 'main' && window.KgPanoramaCubeWebGL && window.KgPanoramaCubeWebGL.setRotation) {
            window.KgPanoramaCubeWebGL.setRotation(cube, rotation);
        }
    }

    function kgCubeReturnLabel() {
        if (!S.kgCubeActiveFace || S.kgCubeActiveFace === 'panorama') return '全景';
        if (S.kgOrbitFocusId) return '← 返回上层';
        return '← 返回全景';
    }

    function updateKgCubeReturnPill() {
        var badge = document.querySelector('[data-kg-cube-status-badge]');
        if (badge) badge.textContent = kgCubeReturnLabel();
    }

    function handleKgCubeReturn() {
        if (!S.kgCubeActiveFace || S.kgCubeActiveFace === 'panorama') return;
        if (S.kgOrbitFocusId) {
            var focusNode = kgOrbitShellNodeById(S.kgOrbitFocusId);
            if (focusNode && focusNode.parent_id && String(focusNode.parent_id).indexOf('face:') !== 0) {
                S.kgOrbitFocusId = focusNode.parent_id;
            } else {
                S.kgOrbitFocusId = '';
            }
            S.renderKgCanvasStrategy();
            S.renderKgMap(false);
            return;
        }
        // ADR-0050 P70 · handlePanoramaCubeSlice('all') 已内置 setKgCubeOrientation('panorama','main')
        // 统一走轻量旋转路径，不再在此重复手动 WebGL setRotation/setActiveFaces
        S.kgNavigationPan = { x: 0, y: 0 };
        handlePanoramaCubeSlice('all');
    }

    function pulseKgNavigationTransition() {
        var root = document.getElementById('kg-panorama-cube');
        if (!root) return;
        root.classList.remove('kg-nav-transitioning');
        void root.offsetWidth;
        root.classList.add('kg-nav-transitioning');
        window.clearTimeout(root._kgNavTransitionTimer);
        root._kgNavTransitionTimer = window.setTimeout(function() {
            root.classList.remove('kg-nav-transitioning');
        }, 240);
    }

    // ADR-0050 P66 · setKgCubeOrientation：只更新导航器（cube 旋转 + 环带 active + 九面环 + hotzone refresh + WebGL setActiveFaces/setRotation）
    // 不调用 S.setKgOnionMode / S.renderKgCanvasStrategy / S.enterKgCurrentSlice / S.centerKgCurrentSliceAfterRender
    // ADR-20260713 · 不调用 renderKgOrbitForActiveFace（会导致全景拖转魔方时全层爆破）；
    //   resetKgOrbitExpansion 仅在 faceFocus 模式面切换时触发
    function setKgCubeOrientation(faceId, key) {
        var targetFace = faceId || 'panorama';
        pulseKgNavigationTransition();
        var rotation = S.kgCubeFaceRotations[targetFace] || S.kgCubeFaceRotations.panorama;
        var previousFace = S.kgCubeActiveFace;
        S.kgCubeActiveFace = targetFace;
        // ADR-20260713 · 仅 faceFocus 模式下面切换才重置展开层；panorama 下转魔方不触动展开态
        if (S.kgCurrentOnionMode() === 'faceFocus' && previousFace !== targetFace) resetKgOrbitExpansion();
        S.kgCubeRotation[key || 'main'] = { x: rotation.x, y: rotation.y };
        var root = document.getElementById('kg-panorama-cube');
        if (root) {
            var cube = root.querySelector('.kg-cube');
            applyKgCubeRotation(cube, 'main');
            if (cube && window.KgPanoramaCubeWebGL && window.KgPanoramaCubeWebGL.setActiveFaces) {
                window.KgPanoramaCubeWebGL.setActiveFaces(cube, targetFace === 'panorama' ? S.kgCubePanoramaFaces : [targetFace]);
            }
            root.querySelectorAll('[data-kg-cube-orient]').forEach(function(btn) {
                btn.classList.toggle('active', btn.getAttribute('data-kg-cube-orient') === targetFace);
            });
            var activeFace = activeKgOrbitFace((S.kgPanoramaCube.dimensions || []).slice(0, 6));
            var badge = root.querySelector('[data-kg-cube-status-badge]');
            if (badge) badge.textContent = kgCubeReturnLabel();
            var anchor = root.querySelector('[data-kg-center-anchor]');
            if (anchor) anchor.outerHTML = renderKgCenterAnchor(activeFace);
            refreshKgCubeHotZones(root, activeFace);
            refreshKgFaceBand(root);
            // ADR-20260713 · 删除 renderKgOrbitForActiveFace(root)：
            // 魔方旋转 snap 不应重建 orbit cluster；面切换重渲染由 enterKgFaceFocus/enterKgFaceFocusInline 触发。
        }
    }

    // ADR-0050 P66 · selectKgCubeSlice：face 态下"选中某一片"的纯视觉反馈
    // 只更新 S.kgMapFilter + face_band active + hotzone active；不进 S.enterKgCurrentSlice
    function selectKgCubeSlice(filter) {
        pulseKgNavigationTransition();
        var resolvedFilter = filter || 'all';
        S.kgMapFilter = resolvedFilter === 'all' ? 'all' : resolvedFilter;
        S.kgCubeActiveContext = resolvedFilter === 'all' ? null : findKgCubeContext(resolvedFilter);
        if (S.kgCubeActiveContext && S.kgCubeActiveContext.face && S.kgCubeActiveContext.face.id) {
            S.kgCubeActiveFace = S.kgCubeActiveContext.face.id;
        }
        var root = document.getElementById('kg-panorama-cube');
        if (root) {
            var activeFace = activeKgOrbitFace((S.kgPanoramaCube.dimensions || []).slice(0, 6));
            refreshKgCubeHotZones(root, activeFace);
            refreshKgFaceBand(root);
            root.querySelectorAll('[data-kg-cube-slice]').forEach(function(el) {
                var slice = el.getAttribute('data-kg-cube-slice') || 'all';
                el.classList.toggle('is-selected', slice === resolvedFilter);
            });
        }
    }

    // ADR-0050 P66 · enterKgFaceFocus：面聚焦 dock 入口（双击面环段 → enterKgOnionDrillDown 调用）
    // ADR-20260713-B-R1 重构：不再调用 enterKgCurrentSlice，直接设 mode + kgCurrentSlice + 渲染，
    //   消除两个根因：(1) panorama→sliceFocus 非法模式转换警告（KG_ONION_TRANSITIONS 禁止此路径）
    //   (2) renderKgPanoramaCube L3058 在 kgMapFilter==='all' 时误将 kgCubeActiveFace 重置为 'panorama'
    //   导致 isFaceLevel=false → orbit ring 走 shell 节点路径 → 面下钻后仅显示 1 个节点。
    function enterKgFaceFocus(faceId) {
        var targetFace = faceId || 'content';
        S.kgOrbitFocusId = '';
        var faceObj = (S.kgPanoramaCube.dimensions || []).find(function(item) { return item.id === targetFace; }) || {};
        var faceFilter = faceObj.filter || 'all';
        S.kgMapFilter = faceFilter;
        S.kgCubeActiveContext = { face: faceObj, slice: null };
        // R1-1 · 先设 mode，确保后续渲染时 kgCurrentOnionMode() 已是 faceFocus，
        //   绕过 renderKgPanoramaCube L3058 的 panorama 守卫。
        S.setKgOnionMode('faceFocus', targetFace);
        // R1-2 · 直接设 currentSlice（enterKgCurrentSlice 仅副作用：设 mode + slice + 重渲染），
        //   二者均已在此函数中显式完成，无需经过不合规的状态机转换。
        S.kgCurrentSlice = S.buildKgSlice('cube-face', {
            id: 'cube-face:' + targetFace,
            title: '维度面 · ' + (kgDynamicFaceLabel(faceObj) || targetFace),
            filter: faceFilter,
            profileFilter: faceFilter,
            nodeCount: (S.kgMapData.nodes || []).filter(function(node) { return mapNodeMatchesFilter(node, faceFilter); }).length,
            edgeCount: (S.kgMapData.edges || []).length,
            summary: '已通过双击/右键展开切面下钻进入该维度面，知识网占据中心，导航器停靠右上角。'
        });
        S.kgActivePath = null;
        setKgCubeOrientation(targetFace, 'main');
        S.resetKgSemanticFarView();
        S.renderKgCanvasStrategy();
        renderKgOrbitForActiveFace(document.getElementById('kg-panorama-cube'));
        S.renderKgMap(false);
        S.centerKgCurrentSliceAfterRender();
    }

    // v1.37 兼容路径：face_entry orbit-node 单击 → 仅切 cube 朝向 + onion mode = faceFocus，不 dock
    // 让 orbit cluster 仍居中显示，让用户继续点 expandable 子节点
    // 顺序很重要：onion mode 先切（影响 buildKgOrbitNodes 分支），再 setKgCubeOrientation 触发 orbit re-render
    function enterKgFaceFocusInline(faceId) {
        var targetFace = faceId || 'content';
        S.kgMapFilter = 'all';
        S.kgOrbitFocusId = '';
        S.setKgOnionMode('faceFocus', targetFace);
        setKgCubeOrientation(targetFace, 'main');
        S.renderKgCanvasStrategy();
        renderKgPanoramaCube();
    }

    // ADR-0050 P66 · enterKgOnionDrillDown：唯一下钻入口（双击 OR 右键菜单"展开切面"）
    // target = { kind: 'face' | 'slice' | 'node', id, payload? }
    function enterKgOnionDrillDown(target) {
        target = target || {};
        var kind = target.kind || 'slice';
        if (kind === 'face') {
            enterKgFaceFocus(target.id);
            return;
        }
        if (kind === 'node' && target.payload) {
            // ADR-20260713-B · kind='node' 下钻：优先走 settings_kg_page 的 enterKgNodeSlice（含邻域 BFS），
            //   不可用时降级为 enterKgCurrentSlice（手动构建切片视图）
            if (S.enterKgNodeSlice) {
                S.enterKgNodeSlice(target.payload);
            } else if (S.enterKgCurrentSlice && S.buildKgSlice) {
                var node = target.payload;
                var nodeId = node.id || '';
                // ADR-20260713-B · BFS 邻域收集：下钻节点切面应包含周边子节点，避免光杆司令
                //   从 orbit shell 中 BFS 收集 2-hop 子节点（与模板 dblclick handler 已验证的稳定路径一致）
                var shellNodes = S.kgOrbitShell && S.kgOrbitShell.nodes || [];
                var collected = {};
                collected[nodeId] = true;
                var bfsNodes = [node];
                var bfsQueue = [nodeId];
                var bfsDepth = 0;
                while (bfsQueue.length > 0 && bfsDepth < 3) {
                    var nextQueue = [];
                    bfsQueue.forEach(function(pid) {
                        shellNodes.forEach(function(sn) {
                            if (String(sn.parent_id) === String(pid) && !collected[sn.id]) {
                                collected[sn.id] = true;
                                bfsNodes.push(sn);
                                nextQueue.push(sn.id);
                            }
                        });
                    });
                    bfsQueue = nextQueue;
                    bfsDepth++;
                }
                S.enterKgCurrentSlice(S.buildKgSlice('node', {
                    nodes: bfsNodes,
                    filter: node.filter || S.kgMapFilter || 'all',
                    summary: '节点切面 · ' + (node.title || node.label || nodeId) + ' · ' + bfsNodes.length + ' 节点'
                }), { announce: false, render: false });
                S.renderKgMap(false);
                S.centerKgCurrentSliceAfterRender();
            }
            return;
        }
        // kind === 'slice'
        handlePanoramaCubeSlice(target.id || 'all');
        S.centerKgCurrentSliceAfterRender();
    }

    // 旧入口 deprecation 包装 · 转调 setKgCubeOrientation（不再自动 enterFaceFocus）
    function orientKgCubeFace(faceId, key) {
        if (window && window.console && !orientKgCubeFace._warned) {
            try { console.warn('[kg] orientKgCubeFace is deprecated; use setKgCubeOrientation (ADR-0050).'); } catch (_) {}
            orientKgCubeFace._warned = true;
        }
        setKgCubeOrientation(faceId, key);
    }

    function nearestKgCubeFace(rotation, includePanorama) {
        var best = includePanorama ? 'panorama' : 'content';
        var bestScore = Infinity;
        // 用循环角度距离，防止 y 累积越界后 nearestFace 计算失准
        function _wrapAngleDiff(a, b) { var d = ((a - b + 540) % 360) - 180; return d < 0 ? -d : d; }
        Object.keys(S.kgCubeFaceRotations).forEach(function(faceId) {
            if (!includePanorama && faceId === 'panorama') return;
            var candidate = S.kgCubeFaceRotations[faceId];
            var score = _wrapAngleDiff(rotation.x || 0, candidate.x) + _wrapAngleDiff(rotation.y || 0, candidate.y);
            if (score < bestScore) {
                best = faceId;
                bestScore = score;
            }
        });
        return best;
    }

    // ADR-0050 P66 · snap 后只切朝向，不自动下钻
    function snapKgCubeRotation(key, includePanorama) {
        var faceId = nearestKgCubeFace(S.kgCubeRotation[key] || S.kgCubeRotation.main, includePanorama);
        // 规范化 y 角度（防止多次拖拽后 y 值越界累积导致下次 nearest 计算失准）
        var currentRot = S.kgCubeRotation[key] || S.kgCubeRotation.main;
        currentRot.y = ((currentRot.y + 180) % 360) - 180;
        setKgCubeOrientation(faceId, key || 'main');
    }

    // ADR-0050 P67 · 反向白名单：cube 本体（含 WebGL canvas、CSS3D cubelet、stage 自身）默认可拖；
    // 仅命中 explicit 非 cube hotspot（六面环段、九热区、face_entry orbit-node、orbit-tool、return 胶囊）才拒。
    // 这样 WebGL/CSS3D/未来其它 cube 形态都不会再漏识"魔方本体"。
    function kgCubeDragHitTarget(event) {
        var target = event && event.target && event.target.closest ? event.target : null;
        if (!target) return '';
        if (target.closest('[data-kg-cube-slice],.kg-cube-hotzone-grid button,[data-kg-cube-hotzone]')) return 'hotzone';
        if (target.closest('.kg-cubelet')) return 'cubelet';
        if (target.closest('[data-kg-face-band],.kg-face-band-item,[data-kg-cube-orient]')) return 'orbit';
        if (target.closest('.kg-webgl-cube-canvas,.kg-cube,.kg-cube-stage')) return 'cube_body';
        return '';
    }

    // ADR-0050 P67 · 命中即"非 cube 本体"，drag 必须早退（让 click/contextmenu 走自己路径）
    // 透视 elementsFromPoint：WebGL canvas (z-index 8) 覆盖在 orbit-node (z-index 1) 之上，
    // event.target 永远是 canvas，但视觉上点击的是下面的 orbit-node。必须穿透检查。
    //
    // ADR-0050 P69 · face 态拖不动魔方根因修复：
    //   face 态下 .kg-cube-hotzone-grid (z-index 13) 渲染 9 个 hotzone button，遮在 webgl-canvas (z-index 8) 上。
    //   旧 selector 把 [data-kg-cube-slice]/[data-kg-cube-hotzone] 列为 non-cube-body → cube drag 拒启动 →
    //   document.mousedown 全局 listener (4696 行) isKgPanoramaNavigationActive=true 路径触发 navigation pan →
    //   整个 cube overlay + orbit + 知识网跟着鼠标平移，cube 不 snap 正交（因为 cube drag 没启动）。
    //   修：hotzone 与 slice button 视觉上覆盖在 cube body 上，应当是可拖的「魔方本体」一部分；
    //   单击 vs 拖的区分由 moved 阈值 + S.kgCubeSuppressClickUntil 已实现（hotzone click handler 已检查）。
    //   保留 orbit-node / orbit-tool / face-band-hit-item / cube-orient / cube-return / status-badge —
    //   这些是 cube body 之外的明确点击控件，必须让 click/contextmenu 优先而非 drag。
    var KG_NON_CUBE_BODY_SELECTOR = '[data-kg-cube-return],[data-kg-orbit-node],[data-kg-orbit-tool],[data-kg-cube-status-badge],[data-kg-cube-orient],[data-kg-face-band-hit-item]';
    function isExplicitlyNonCubeBodyTarget(event) {
        if (!event) return false;
        var target = event.target && event.target.closest ? event.target : null;
        if (target && target.closest(KG_NON_CUBE_BODY_SELECTOR)) return true;
        // 穿透 elementsFromPoint：WebGL canvas (z 8) 覆盖在 orbit-node (z 1) 之上，
        // event.target 永远是 canvas。必须遍历所有命中元素，命中任意 hotspot 即视为非 cube body。
        if (typeof document !== 'undefined' && typeof document.elementsFromPoint === 'function' && event.clientX != null && event.clientY != null) {
            var stack = document.elementsFromPoint(event.clientX, event.clientY) || [];
            for (var i = 0; i < stack.length; i += 1) {
                var el = stack[i];
                if (!el || !el.closest) continue;
                // 跳过 cube 本体自身（canvas/stage/cube），继续往下找
                if (el.matches && el.matches('.kg-webgl-cube-canvas,.kg-cube,.kg-cube-stage,.kg-cube-shell,.kg-cube-overlay')) continue;
                if (el.closest(KG_NON_CUBE_BODY_SELECTOR)) return true;
                // 走出 cube overlay 边界 → 不再属于 hotspot 命中域，停
                if (el.closest && !el.closest('.kg-cube-overlay')) break;
            }
        }
        return false;
    }

    function shouldStartKgCubeDrag(event, stage) {
        if (!event || !stage) return false;
        if (event.button != null && event.button !== 0) return false;
        // ADR-0050 P67 · panorama 态：默认 cube 本体可拖，仅 explicit 非 cube hotspot 拒
        if (isExplicitlyNonCubeBodyTarget(event)) return false;
        var ctrl = window.KgInteractionController;
        if (!ctrl || typeof ctrl.cubePointerHitTest !== 'function') return true;
        var rect = stage.getBoundingClientRect();
        var hit = ctrl.cubePointerHitTest({
            pos: { x: event.clientX, y: event.clientY },
            rect: { left: rect.left, top: rect.top, width: rect.width, height: rect.height },
            target: kgCubeDragHitTarget(event)
        });
        return !!(hit && hit.shouldStop);
    }

    function bindKgCubeDrag(stage, cube, key) {
        if (!stage || !cube || stage.dataset.kgCubeDragBound === '1') return;
        stage.dataset.kgCubeDragBound = '1';
        if (document.body && document.body.dataset.kgCubeClickGuardBound !== '1') {
            document.body.dataset.kgCubeClickGuardBound = '1';
            document.addEventListener('click', function(event) {
                if (!S.kgCubeSuppressClickUntil || Date.now() > S.kgCubeSuppressClickUntil) {
                    S.kgCubeSuppressClickUntil = 0;
                    return;
                }
                if (event.target && event.target.closest && event.target.closest('.kg-cube-stage')) {
                    event.preventDefault();
                    event.stopImmediatePropagation();
                    S.kgCubeSuppressClickUntil = 0;
                }
            }, true);
        }
        applyKgCubeRotation(cube, key);
        stage.addEventListener('pointerdown', function(event) {
            if (!shouldStartKgCubeDrag(event, stage)) return;
            event.preventDefault();
            event.stopPropagation();
            // ADR-0050 P68 · 用 pointerId 锁住本次 drag，防止"悬挂闭包"被下一次 pointerup 复用：
            // - 旧 bug 表现：测试或异常路径只 dispatch pointerdown 不 dispatch pointerup → window 上的
            //   旧 up() 闭包永久挂在那里；下一次任何真实 pointerup（即便是 face_entry 单击）都会触发
            //   旧 up()，把 cube snap 到错误的 face（活生生看到 activeFace=technical 的现象）。
            // - 新策略：尝试 setPointerCapture 让 stage 自己接收 pointerup；同时 up() 显式校验 pointerId，
            //   不匹配就忽略；并把 listener 提到 stage 自身（capture 失败时还有 window 做兜底但匹配 id）。
            var pointerId = event.pointerId;
            var hasCapture = false;
            try { stage.setPointerCapture(pointerId); hasCapture = true; } catch (_) {}
            var startX = event.clientX;
            var startY = event.clientY;
            var start = { x: S.kgCubeRotation[key].x, y: S.kgCubeRotation[key].y };
            var moved = false;
            stage.classList.add('dragging');
            // WAVE-G G2 rename · _cubeMove/_cubeUp（cube rotation drag handlers）
            function _cubeMove(moveEvent) {
                if (moveEvent.pointerId !== pointerId) return;
                if (Math.abs(moveEvent.clientX - startX) + Math.abs(moveEvent.clientY - startY) > 4) moved = true;
                // ADR-0050 P70 · x 轴扩展至 ±90，使 state(x:-90)/time(x:90) 面可通过拖拽到达
                S.kgCubeRotation[key].x = Math.max(-90, Math.min(90, start.x - (moveEvent.clientY - startY) * 0.35));
                S.kgCubeRotation[key].y = start.y + (moveEvent.clientX - startX) * 0.45;
                applyKgCubeRotation(cube, key);
            }
            var _dragSnapped = false;
            function _cubeUp(upEvent) {
                if (upEvent && upEvent.pointerId !== pointerId) return;
                stage.classList.remove('dragging');
                // ADR-0050 P70 · lostpointercapture 可能早于 pointerup 触发（某些浏览器/设备），
                // 此时只做 snap 旋转归位，不清理监听器；真正的清理留给后续 pointerup/pointercancel。
                // 避免 lostpointercapture 提前移除监听器导致 pointerup 无响应，魔方卡在拖拽中间角度。
                if (moved && !_dragSnapped) {
                    _dragSnapped = true;
                    // ADR-0050 P70 · 拖拽松手 snap 包含 panorama，让用户可拖回全景视角
                    snapKgCubeRotation(key, true);
                    S.kgCubeSuppressClickUntil = Date.now() + 120;
                }
                if (upEvent && upEvent.type === 'lostpointercapture') return;
                if (hasCapture) {
                    try { stage.releasePointerCapture(pointerId); } catch (_) {}
                }
                stage.removeEventListener('pointermove', _cubeMove);
                stage.removeEventListener('pointerup', _cubeUp);
                stage.removeEventListener('pointercancel', _cubeUp);
                stage.removeEventListener('lostpointercapture', _cubeUp);
                window.removeEventListener('pointermove', _cubeMove);
                window.removeEventListener('pointerup', _cubeUp);
                window.removeEventListener('pointercancel', _cubeUp);
            }
            stage.addEventListener('pointermove', _cubeMove);
            stage.addEventListener('pointerup', _cubeUp);
            stage.addEventListener('pointercancel', _cubeUp);
            stage.addEventListener('lostpointercapture', _cubeUp);
            window.addEventListener('pointermove', _cubeMove);
            window.addEventListener('pointerup', _cubeUp);
            window.addEventListener('pointercancel', _cubeUp);
        });
    }

    function bindKgNavigationSurfacePan(root) {
        if (!root || root.dataset.kgNavigationPanBound === '1') return;
        root.dataset.kgNavigationPanBound = '1';
        function handleSurfacePanStart(event) {
            if (S.kgInteractionMode) return;
            if (event.target && event.target.closest && event.target.closest('[data-kg-orbit-node],[data-kg-orbit-tool],[data-kg-cube-slice],[data-kg-cube-orient]')) return;
            if (event.button !== 1 && !(event.button === 0 && S.kgSpacePanActive)) return;
            var svg = document.getElementById('kg-map-canvas');
            if (!svg) return;
            event.stopPropagation();
            S.beginKgViewportPan(svg, event);
        }
        root.addEventListener('pointerdown', handleSurfacePanStart, true);
        root.addEventListener('mousedown', handleSurfacePanStart, true);
    }

    function bindKgCubeClickTargets(root) {
        if (!root) return;
        root.querySelectorAll('[data-kg-cube-return]').forEach(function(el) {
            if (el.dataset.kgCubeReturnBound === '1') return;
            el.dataset.kgCubeReturnBound = '1';
            el.addEventListener('click', function(event) {
                event.preventDefault();
                event.stopPropagation();
                handleKgCubeReturn();
            });
        });
        root.querySelectorAll('[data-kg-cube-slice]').forEach(function(el) {
            if (el.dataset.kgCubeClickBound === '1') return;
            el.dataset.kgCubeClickBound = '1';
            var showHotzoneHover = function() {
                var hotzoneGrid = el.closest('[data-kg-cube-hotzone-grid]');
                if (!hotzoneGrid || hotzoneGrid.getAttribute('data-kg-hotzone-mode') !== 'face') return;
                el.classList.add('kg-hotzone-active');
                el.style.setProperty('outline', '2px solid rgba(95,85,214,.58)', 'important');
                el.style.setProperty('outline-offset', '-2px', 'important');
                el.style.setProperty('border', '1px solid rgba(95,85,214,.42)', 'important');
                el.style.setProperty('box-shadow', '0 0 18px rgba(95,85,214,.18)', 'important');
            };
            var hideHotzoneHover = function() {
                el.classList.remove('kg-hotzone-active');
                el.style.removeProperty('outline');
                el.style.removeProperty('outline-offset');
                el.style.removeProperty('border');
                el.style.removeProperty('box-shadow');
            };
            el.addEventListener('mouseenter', showHotzoneHover);
            el.addEventListener('focus', showHotzoneHover);
            el.addEventListener('mouseleave', hideHotzoneHover);
            el.addEventListener('blur', hideHotzoneHover);
            // ADR-0050 P66 · 单击 = selectKgCubeSlice（不下钻）；双击 = enterKgOnionDrillDown（唯一下钻入口）
            el.addEventListener('click', function(event) {
                if (S.kgCubeSuppressClickUntil && Date.now() <= S.kgCubeSuppressClickUntil) return;
                event.preventDefault();
                event.stopPropagation();
                selectKgCubeSlice(el.getAttribute('data-kg-cube-slice') || 'all');
            });
            el.addEventListener('dblclick', function(event) {
                event.preventDefault();
                event.stopPropagation();
                enterKgOnionDrillDown({ kind: 'slice', id: el.getAttribute('data-kg-cube-slice') || 'all' });
            });
            el.addEventListener('contextmenu', function(event) {
                event.preventDefault();
                event.stopPropagation();
                S.showContextMenu(event, 'cube', {
                    sliceId: el.getAttribute('data-kg-cube-slice') || 'all',
                    faceId: S.kgCubeActiveFace
                });
            });
            el.addEventListener('keydown', function(event) {
                if (event.key !== 'Enter' && event.key !== ' ') return;
                event.preventDefault();
                event.stopPropagation();
                selectKgCubeSlice(el.getAttribute('data-kg-cube-slice') || 'all');
            });
        });
        root.querySelectorAll('[data-kg-cube-breadcrumb-reset]').forEach(function(el) {
            if (el.dataset.kgCubeClickBound === '1') return;
            el.dataset.kgCubeClickBound = '1';
            el.addEventListener('click', function(event) {
                event.preventDefault();
                event.stopPropagation();
                handlePanoramaCubeSlice('all');
            });
        });
        root.querySelectorAll('[data-kg-cube-orient]').forEach(function(el) {
            if (el.dataset.kgCubeOrientBound === '1') return;
            el.dataset.kgCubeOrientBound = '1';
            // ADR-0050 P66 · 单击六面环段 = setKgCubeOrientation + S.setKgOnionMode('faceFocus')（不下钻）；双击 = enterKgOnionDrillDown
            // Wave-G: 显式更新 onionMode 使热区 grid 切为 face 模式（P69 drag-snap 路径不经此 handler，故安全）
            el.addEventListener('click', function(event) {
                event.preventDefault();
                event.stopPropagation();
                var faceId = el.getAttribute('data-kg-cube-orient') || 'content';
                S.setKgOnionMode('faceFocus', faceId);
                setKgCubeOrientation(faceId, 'main');
            });
            el.addEventListener('dblclick', function(event) {
                event.preventDefault();
                event.stopPropagation();
                enterKgOnionDrillDown({ kind: 'face', id: el.getAttribute('data-kg-cube-orient') || 'content' });
            });
            el.addEventListener('contextmenu', function(event) {
                event.preventDefault();
                event.stopPropagation();
                S.showContextMenu(event, 'cube', {
                    faceId: el.getAttribute('data-kg-cube-orient') || 'content',
                    sliceId: null
                });
            });
            el.addEventListener('keydown', function(event) {
                if (event.key !== 'Enter' && event.key !== ' ') return;
                event.preventDefault();
                var faceId = el.getAttribute('data-kg-cube-orient') || 'content';
                S.setKgOnionMode('faceFocus', faceId);
                setKgCubeOrientation(faceId, 'main');
            });
        });
        root.querySelectorAll('[data-kg-orbit-node]').forEach(function(el) {
            if (el.dataset.kgOrbitClickBound === '1') return;
            el.dataset.kgOrbitClickBound = '1';
            // ADR-20260713-B · click/dblclick 竞争防护 · 300ms debounce
            //   双击时浏览器先触发 click 再触发 dblclick；若 click 路径先执行下钻（focusKgOrbitNode），
            //   第二次 click 和 dblclick 会看到脏状态（onion mode 已切换、DOM 已替换），导致 dblclick 无效。
            var orbitClickTimer = null;
            el.addEventListener('click', function(event) {
                event.preventDefault();
                event.stopPropagation();
                if (el.dataset.kgOrbitDragSuppress === '1') {
                    el.dataset.kgOrbitDragSuppress = '0';
                    return;
                }
                if (orbitClickTimer) return;
                orbitClickTimer = setTimeout(function() {
                    orbitClickTimer = null;
                    handleKgOrbitNodeClick(el, el.closest('.kg-orbit-cluster'));
                }, 300);
            });
            // ADR-20260713-B · P66 双击轨道节点 → 下钻到节点切面（唯一下钻入口）
            //   单击只高亮选中 + faceFocus 内联态；下钻只走 dblclick 或右键菜单
            el.addEventListener('dblclick', function(event) {
                // 取消待执行的 click 回调，避免单击高亮逻辑在 dblclick 下钻后仍执行
                if (orbitClickTimer) { clearTimeout(orbitClickTimer); orbitClickTimer = null; }
                event.preventDefault();
                event.stopPropagation();
                var nodeId = el.getAttribute('data-kg-orbit-node') || '';
                // face-entry 合成锚点 → 进入面聚焦
                if (nodeId.indexOf('face-entry:') === 0) {
                    enterKgOnionDrillDown({ kind: 'face', id: nodeId.slice('face-entry:'.length) });
                    return;
                }
                var focusNode = kgOrbitShellNodeById(nodeId);
                if (focusNode) {
                    enterKgOnionDrillDown({ kind: 'node', payload: focusNode });
                }
            });
            el.addEventListener('contextmenu', function(event) {
                event.preventDefault();
                event.stopPropagation();
                var node = S.kgNodeFromElement(el);
                if (node) S.showContextMenu(event, 'node', { node: node });
            });
        });
        root.querySelectorAll('[data-kg-orbit-tool]').forEach(function(el) {
            if (el.dataset.kgOrbitToolBound === '1') return;
            el.dataset.kgOrbitToolBound = '1';
            el.addEventListener('click', function(event) {
                event.preventDefault();
                event.stopPropagation();
                var filter = el.getAttribute('data-kg-orbit-filter') || 'all';
                if (filter === 'must_register') S.openKgGovernanceQueue(filter);
                else filterKgMap(filter);
            });
        });
        root.querySelectorAll('.kg-orbit-cluster').forEach(bindKgOrbitDrag);
        root.querySelectorAll('.kg-cube-stage').forEach(function(stage) {
            if (stage.dataset.kgCubeStageClickBound === '1') return;
            stage.dataset.kgCubeStageClickBound = '1';
            stage.addEventListener('click', function(event) {
                if (S.kgCubeSuppressClickUntil && Date.now() <= S.kgCubeSuppressClickUntil) return;
                if (event.target && event.target.closest && event.target.closest('[data-kg-cube-slice],[data-kg-cube-return],[data-kg-cube-orient]')) return;
                // Empty cube chrome is inert; only ring sectors, cubelets and explicit controls navigate.
                if (event.target === stage || (event.target && event.target.closest && event.target.closest('[data-kg-webgl-host],[data-kg-webgl-canvas]'))) {
                    event.preventDefault();
                    event.stopPropagation();
                }
            });
        });
    }

    function renderKgPanoramaCube() {
        var target = document.getElementById('kg-panorama-cube');
        if (!target) return;
        hideDeprecatedMiniNav();
        var docked = shouldDockKgSteeringWheel();
        var graphPanel = target.closest ? target.closest('.kg-graph-panel') : null;
        if (graphPanel) graphPanel.classList.toggle('kg-right-rail-has-cube', docked);
        var dimensions = (S.kgPanoramaCube.dimensions || []).slice(0, 6);
        if (!dimensions.length) {
            if (graphPanel) graphPanel.classList.remove('kg-right-rail-has-cube');
            return;
        }
        // ADR-20260713-B-R2 · 防御性守卫：仅当无 active context 时重置 kgCubeActiveFace，
        //   避免覆盖 enterKgFaceFocus 等调用方已显式设置的 active face（R1 已消除主触发路径，
        //   此守卫保留为其他代码路径的安全网）。
        if (S.kgMapFilter === 'all' && S.kgCurrentOnionMode() === 'panorama' && S.kgCubeActiveFace !== 'panorama' && !S.kgCubeActiveContext) S.kgCubeActiveFace = 'panorama';
        if (!findKgCubeContext(S.kgMapFilter) && S.kgMapFilter !== 'all') S.kgCubeActiveContext = null;
        var context = S.kgMapFilter === 'all' ? null : (S.kgCubeActiveContext || findKgCubeContext(S.kgMapFilter));
        if (context && context.face && context.face.id) S.kgCubeActiveFace = context.face.id;
        var activeFace = activeKgOrbitFace(dimensions);
        var statusLabel = S.kgCubeActiveFace === 'panorama' ? '全景' : kgDynamicFaceLabel(activeFace);
        var faceBand = renderKgFaceBand(dimensions);
        var orbit = renderKgOrbitCluster(dimensions);
        var debugHint = S.kgCubeTunerOpen ? '<div class="kg-cube-tune-hint" data-kg-cube-tune-hint>F2 / Shift+点击魔方 = UI 调试</div>' : '';
        // Free the previous WebGL context BEFORE innerHTML wipes the DOM.
        // Without this dispose, each renderKgPanoramaCube call leaks a WebGL context.
        // Browsers cap contexts at ~8-16; once the cap is hit WebGLRenderer() throws,
        // mount() catches it, calls mark(stage,'fallback'), and the CSS 3D fallback
        // cube renders instead of WebGL — producing the blue/holographic visual mismatch.
        var _prevCubeEl = target.querySelector('.kg-cube');
        if (_prevCubeEl && window.KgPanoramaCubeWebGL && window.KgPanoramaCubeWebGL.disposeFor) {
            window.KgPanoramaCubeWebGL.disposeFor(_prevCubeEl);
        }
        // 若上次处于 fallback 状态（WebGL context 超限），强制 rebuild 让 WebGL 重新尝试
        var _prevStage = target.querySelector('.kg-cube-stage');
        if (_prevStage && _prevStage.getAttribute('data-kg-webgl-state') === 'fallback') {
            window.KG_WEBGL_FORCE_REBUILD = true;
        }
        // 渐隐：重建前先隐藏，防止用户看到 DOM 被整体撕裂重建的视觉闪跳
        // 设计契约: 20260509_KG_CANVAS_DRAG_EXPAND_AND_FADE_DESIGN_DELTA §2.2
        var _wasHidden = target.hidden;
        if (!_wasHidden) target.style.opacity = '0';
        target.className = 'kg-cube-overlay ' + (docked ? 'is-docked' : 'is-centered');
        target.innerHTML = '<div class="kg-cube-shell">' +
            '<div class="kg-cube-stage" data-kg-webgl-state="pending">' + orbit + '<div class="kg-cube kg-webgl-host" data-kg-webgl-host="1" aria-hidden="true"></div>' + renderKgCubeHotZones(activeFace) + '<div class="kg-cube-debug-frame" data-kg-cube-debug-frame></div><div class="kg-cube-hit-ring" data-kg-cube-hit-ring></div>' + debugHint + '<button class="kg-cube-status-badge kg-cube-return-pill" type="button" data-kg-cube-status-badge data-kg-cube-return aria-label="返回上一层级">' + S.escapeHtml(kgCubeReturnLabel()) + '</button>' + faceBand + renderKgCenterAnchor(activeFace) + '</div>' +
            '</div>';
        target.hidden = false;
        renderKgCubeTunerHost();
        S.applyKgNavigationScale(target);
        applyKgCubeTuning(target);
        bindKgCubeClickTargets(target);
        bindKgCubeTuner(target);
        var cubeStage = target.querySelector('.kg-cube-stage');
        var cubeEl = target.querySelector('.kg-cube');
        if (cubeStage) cubeStage.classList.toggle('kg-webgl-small', docked);
        // ADR-0050 P70 · 旋转重置必须在 bindKgCubeDrag 之前执行，
        // bindKgCubeDrag 内部 applyKgCubeRotation 会应用当前 S.kgCubeRotation.main，
        // 若在之后重置则第一帧 CSS 角度为旧值。
        // ADR-0081-fix · 值拷贝而非引用共享，防止拖拽污染 kgCubeFaceRotations 原始值导致 snap 失效
        var _refRotation = S.kgCubeFaceRotations[S.kgCubeActiveFace] || S.kgCubeFaceRotations.panorama;
        S.kgCubeRotation.main = { x: _refRotation.x, y: _refRotation.y };
        bindKgCubeDrag(cubeStage, cubeEl, 'main');
        bindKgNavigationSurfacePan(target);
        // applyKgCubeRotation 已在 bindKgCubeDrag 内部执行，不再重复调用
        if (cubeEl && window.KgPanoramaCubeWebGL && window.KgPanoramaCubeWebGL.mount) {
            window.KgPanoramaCubeWebGL.mount(cubeStage, cubeEl, {
                dimensions: dimensions,
                activeFace: S.kgCubeActiveFace,
                getActiveFace: function() { return S.kgCubeActiveFace; },
                highlightFaces: S.kgCubeActiveFace === 'panorama' ? S.kgCubePanoramaFaces : [S.kgCubeActiveFace],
                rotation: S.kgCubeRotation.main,
                // ADR-0050 P66 · WebGL face 态单击 = selectKgCubeSlice（不下钻）；双击 = enterKgOnionDrillDown（唯一下钻路径）
                onSelect: function(filter) { selectKgCubeSlice(filter); },
                onDrillDown: function(filter) { enterKgOnionDrillDown({ kind: 'slice', id: filter }); }
            });
        }
        // 清除强制 rebuild 标志（已完成本次重建）
        if (window.KG_WEBGL_FORCE_REBUILD) window.KG_WEBGL_FORCE_REBUILD = false;
        applyKgOrbitLayout(target.querySelector('.kg-orbit-cluster'));
        // 渐显：双 rAF 确保浏览器完成 layout 后再触发过渡，避免 opacity 0→1 被合并跳过
        if (!_wasHidden && !docked) {
            window.requestAnimationFrame(function() {
                window.requestAnimationFrame(function() { target.style.opacity = '1'; });
            });
        } else {
            target.style.opacity = '';
        }
        // WebGL context 保险：mount() 是 async，params 可能还未被新 instance 消费。
        // 此处在下一个 rAF 补一次 applyParams + applyKgCubeTuning，确保：
        // 1. WebGL 新 instance 创建完毕后用正确的 saved params（而非 DEFAULTS）
        // 2. 若 WebGL context 达上限触发了 CSS3D fallback，CSS 变量仍保持 saved 值
        var _tuningSnap = kgCubeTuningSnapshot();
        window.requestAnimationFrame(function() {
            if (window.KgPanoramaCubeWebGL && window.KgPanoramaCubeWebGL.applyParams) {
                window.KgPanoramaCubeWebGL.applyParams(_tuningSnap);
            }
            applyKgCubeTuning(target);
            // 魔方位置更新后重新检测热区，同步持久展开状态
            kgCheckHotzoneAndUpdateExpand();
        });
    }

    function kgHotzoneCellStyle(index) {
        var col = index % 3;
        var row = Math.floor(index / 3);
        var x = col * 33.333 + 16.666;
        var y = row * 33.333 + 16.666;
        var offsetX = Number(kgTuneValue('hit_cell_' + index + '_x')) || 0;
        var offsetY = Number(kgTuneValue('hit_cell_' + index + '_y')) || 0;
        var widthScale = Math.max(0.55, Math.min(1.65, Number(kgTuneValue('hit_cell_' + index + '_w')) || 1));
        var heightScale = Math.max(0.55, Math.min(1.65, Number(kgTuneValue('hit_cell_' + index + '_h')) || 1));
        return [
            'left:calc(' + x.toFixed(3) + '% + ' + offsetX + 'px)',
            'top:calc(' + y.toFixed(3) + '% + ' + offsetY + 'px)',
            'width:calc(33.333% * ' + widthScale.toFixed(2) + ')',
            'height:calc(33.333% * ' + heightScale.toFixed(2) + ')'
        ].join(';');
    }

    function renderKgCubeHotZones(activeFace) {
        var faceId = activeFace && activeFace.id ? activeFace.id : (S.kgCubeActiveFace === 'panorama' ? 'content' : S.kgCubeActiveFace);
        var face = (S.kgPanoramaCube.dimensions || []).find(function(item) { return item.id === faceId; }) ||
            (S.kgPanoramaCube.dimensions || [])[0] || {};
        var slices = (face.slices || []).slice(0, 9);
        if (!slices.length && face.filter) slices = [{ title: kgDynamicFaceLabel(face), filter: face.filter }];
        var debugClass = kgTuneValue('show_hit_area') ? ' is-hotzone-debug' : '';
        var labelClass = kgTuneValue('hit_area_show_labels') ? ' show-labels' : '';
        // ADR-0050 P69 · 热区 pointer-events 必须与洋葱模式一致，而非 S.kgCubeActiveFace：
        // 拖一次魔方后 S.kgCubeActiveFace 变成非-panorama 的 face（如 governance），导致热区切到
        // 'face' 模式（pointer-events:auto），热区按钮盖在魔方中央；第二次拖魔方时
        // isExplicitlyNonCubeBodyTarget 命中 [data-kg-cube-slice] → shouldStartKgCubeDrag=false
        // → 事件漏到 svg.onmousedown → navigation_pan → 整个魔方跟着平移。
        // 修法：panorama 洋葱模式下热区恒为 'panorama'（pointer-events:none），
        // 仅 faceFocus/sliceFocus（dock 态）才允许热区交互。
        var mode = (S.kgCurrentOnionMode() === 'panorama' || S.kgCubeActiveFace === 'panorama') ? 'panorama' : 'face';
        return '<div class="kg-cube-hotzone-grid' + debugClass + labelClass + '" data-kg-cube-hotzone-grid data-kg-hotzone-mode="' + mode + '" aria-label="魔方正面九宫格热区" aria-hidden="' + (kgTuneValue('show_hit_area') ? 'false' : 'true') + '">' +
            Array.from({ length: 9 }).map(function(_, index) {
                var slice = slices[index] || slices[slices.length - 1] || {};
                var label = slice.title || kgDynamicFaceLabel(face) || '切片';
                var filter = slice.filter || face.filter || 'all';
                return '<button type="button" style="' + kgHotzoneCellStyle(index) + '" data-kg-cube-hotzone="' + index + '" data-kg-cube-slice="' + S.escapeHtml(filter) + '" aria-label="' + S.escapeHtml('进入' + label) + '"><span>' + S.escapeHtml(String(index + 1)) + '</span><em>' + S.escapeHtml(label).slice(0, 4) + '</em></button>';
            }).join('') +
            '</div>';
    }

    function refreshKgCubeHotZones(root, activeFace) {
        if (!root) return;
        var grid = root.querySelector('[data-kg-cube-hotzone-grid]');
        if (!grid) return;
        grid.outerHTML = renderKgCubeHotZones(activeFace || activeKgOrbitFace((S.kgPanoramaCube.dimensions || []).slice(0, 6)));
        bindKgCubeClickTargets(root);
        applyKgCubeTuning(root);
    }

    function handlePanoramaCubeSlice(filter) {
        S.kgMapOnionPeelActive = false;
        S.kgMapOnionPeelDirection = '';
        pulseKgNavigationTransition();
        if (!filter || filter === 'all') {
            S.kgMapFilter = 'all';
            S.kgCurrentSlice = null;
            S.kgCubeActiveContext = null;
            S.kgCubeActiveFace = 'panorama';
            S.kgOrbitFocusId = '';
            S.kgNavigationPan = { x: 0, y: 0 };
            S.setKgOnionMode('panorama', 'panorama');
            resetKgOrbitExpansion();
            hideDeprecatedMiniNav();
            S.resetKgSemanticFarView();
            S.renderKgCurrentSliceCard();
            S.renderKgOnionNavigation();
            // ADR-0050 P70 · 确保返回全景时魔方旋转归位至 panorama 视角
            // setKgCubeOrientation 是轻量旋转更新（不重建DOM），在 renderKgCanvasStrategy 之前执行
            // 保证即使 renderKgCanvasStrategy 未触发 renderKgPanoramaCube 重建，魔方也能回到正确角度
            setKgCubeOrientation('panorama', 'main');
            S.renderKgCanvasStrategy();
            S.renderKgMap(false);
            return;
        }
        S.kgCubeActiveContext = findKgCubeContext(filter);
        if (S.kgCubeActiveContext && S.kgCubeActiveContext.face) {
            S.kgCubeActiveFace = S.kgCubeActiveContext.face.id || S.kgCubeActiveFace;
            S.kgMapFilter = 'all';
            S.kgOrbitFocusId = S.kgCubeActiveContext.slice ? ('slice:' + (S.kgCubeActiveContext.slice.filter || S.kgCubeActiveContext.slice.id || filter)) : '';
            S.setKgOnionMode(S.kgCubeActiveContext.slice ? 'sliceFocus' : 'faceFocus', S.kgCubeActiveFace);
            S.enterKgCurrentSlice(S.buildKgSlice(S.kgCubeActiveContext.slice ? 'cube-slice' : 'cube-face', {
                id: (S.kgCubeActiveContext.slice ? 'cube-slice:' : 'cube-face:') + filter,
                title: S.kgCubeActiveContext.slice ? ('切片 · ' + (S.kgCubeActiveContext.slice.title || filter)) : ('维度面 · ' + kgDynamicFaceLabel(S.kgCubeActiveContext.face)),
                filter: filter,
                profileFilter: filter,
                nodeCount: (S.kgMapData.nodes || []).filter(function(node) { return mapNodeMatchesFilter(node, filter); }).length,
                edgeCount: (S.kgMapData.edges || []).length,
                summary: '已通过魔方/六面环进入该语义切面，知识网保持网状邻域而不是目录树。'
            }), { announce: false, render: false });
            S.resetKgSemanticFarView();
            S.renderKgMap(false);
            S.centerKgCurrentSliceAfterRender();
            return;
        }
        S.kgMapFilter = 'all';
        S.setKgOnionMode('faceFocus', S.kgCubeActiveFace || 'content');
        S.enterKgCurrentSlice(S.buildKgSlice('filter', {
            id: 'filter:' + filter,
            title: '筛选切面 · ' + filter,
            filter: filter,
            profileFilter: filter,
            nodeCount: (S.kgMapData.nodes || []).filter(function(node) { return mapNodeMatchesFilter(node, filter); }).length,
            edgeCount: (S.kgMapData.edges || []).length
        }), { announce: false, render: false });
        S.renderKgMap(false);
        S.centerKgCurrentSliceAfterRender();
    }

    function semanticAggregationCards() {
        var cards = S.kgSemanticAggregationLayout.cards || [];
        if (S.kgMapFilter === 'all' || S.kgMapFilter === '主题') return cards;
        return cards.filter(function(card) { return card.filter === S.kgMapFilter; });
    }

    function shouldRenderSemanticAggregation(farLod) {
        if (S.kgCurrentSlice || S.kgOrbitFocusId) return false;
        var cards = semanticAggregationCards();
        if (!cards.length) return false;
        return currentSemanticZoomLevel() === 'far' || farLod;
    }

    function semanticZoomThreshold(level, key, fallback) {
        var policyLevel = ((S.kgSemanticZoomPolicy.levels || {})[level] || {});
        return Number(policyLevel[key]) || fallback;
    }

    function currentSemanticZoomLevel() {
        var scale = S.kgMapTransform.scale || 1;
        if (scale < semanticZoomThreshold('far', 'max_scale', 0.72)) return 'far';
        if (scale < semanticZoomThreshold('middle', 'max_scale', 1.35)) return 'middle';
        return 'near';
    }

    function communityDriverEntryForCard(card) {
        var entries = S.kgCommunityDrilldownDriver.entries || [];
        return entries.find(function(entry) {
            return entry.card_id === card.id || entry.filter === card.filter || entry.title === card.title;
        }) || {
            title: card.title || '语义社区',
            filter: card.filter || 'all',
            summary: '点击后进入该社区切片，并由问谱台继续解释和治理预览。',
            prompts: {
                explain: '解释这个知识图谱社区：' + (card.title || '语义社区'),
                risk: '分析这个知识图谱社区的治理风险和三铁律缺口：' + (card.title || '语义社区'),
                review: '为这个知识图谱社区生成 dry-run 送审候选：' + (card.title || '语义社区')
            },
            writes: false
        };
    }

    function renderCommunityDriverCard(entry) {
        var prompts = entry.prompts || {};
        var queue = entry.governance_queue || {};
        var gaps = (entry.hot_gaps || []).slice(0, 2).map(function(gap) {
            return (gap.name || '缺口') + ' ' + (gap.count || 0);
        }).join(' / ') || '暂无明显热区';
        var reps = (entry.representative_nodes || []).slice(0, 3).join('、') || '代表知识待展开';
        return '<div class="kg-ask-msg assistant driver">' +
            '<div class="kg-ask-card-title">社区驾驶员 · ' + S.escapeHtml(entry.title || '语义社区') + '</div>' +
            '<div class="kg-evidence-line">' + S.escapeHtml(entry.summary || '已进入社区下钻。') + '</div>' +
            '<div class="kg-evidence-line">代表知识：' + S.escapeHtml(reps) + '</div>' +
            '<div class="kg-evidence-line">治理热区：' + S.escapeHtml(gaps) + '</div>' +
            '<div class="kg-evidence-line">社区治理队列：' + S.escapeHtml(String(queue.item_count || 0)) + ' 项 · 人审包 ' + S.escapeHtml(queue.human_review_state || 'preview') + '</div>' +
            '<div class="kg-evidence-line">点击只会问谱和生成 dry-run 候选，不写入知识事实。</div>' +
            '<div class="kg-ask-quick-row">' +
            '<button class="s-btn" type="button" data-kg-community-driver-action="explain" data-kg-community-prompt="' + S.escapeHtml(prompts.explain || '') + '">解释社区</button>' +
            '<button class="s-btn" type="button" data-kg-community-driver-action="risk" data-kg-community-prompt="' + S.escapeHtml(prompts.risk || '') + '">看治理风险</button>' +
            '<button class="s-btn" type="button" data-kg-community-driver-action="review" data-kg-community-prompt="' + S.escapeHtml(prompts.review || '') + '">生成送审候选</button>' +
            '<button class="s-btn" type="button" data-kg-community-open-queue="' + S.escapeHtml(queue.queue_id || ('community:' + (entry.filter || 'all'))) + '">打开社区治理队列</button>' +
            '</div>' +
            '</div>';
    }

    function handleCommunityCardDrilldown(card) {
        if (!card) return;
        var entry = communityDriverEntryForCard(card);
        window.filterKgMap(entry.filter || card.filter || 'all');
        S.kgMapTransform.scale = Math.max(semanticZoomThreshold('far', 'max_scale', 0.72) + 0.08, 0.86);
        S.renderKgMap(false);
        var log = document.getElementById('kg-ask-log');
        var empty = document.getElementById('kg-ask-empty');
        if (empty) empty.hidden = true;
        if (log) {
            log.insertAdjacentHTML('beforeend', renderCommunityDriverCard(entry));
            log.scrollTop = log.scrollHeight;
        }
        S.renderKgSliceRichness();
    }

    function renderKgSemanticCards(cards) {
        return cards.slice(0, 9).map(function(card, index) {
            var x = 332 + (index % 3) * 286;
            var y = 106 + Math.floor(index / 3) * 172;
            var reps = (card.representative_nodes || []).slice(0, 2).join(' · ') || '代表知识待展开';
            var gaps = (card.hot_gaps || []).slice(0, 2).map(function(gap) {
                return (gap.name || '缺口') + ' ' + (gap.count || 0);
            }).join(' / ') || '暂无明显热区';
            return '<g class="kg-semantic-card" data-kg-semantic-filter="' + S.escapeHtml(card.filter || 'all') + '" data-kg-community-id="' + S.escapeHtml(card.id || '') + '" transform="translate(' + Math.round(x) + ',' + Math.round(y) + ')">' +
                '<rect width="292" height="132" rx="16"></rect>' +
                '<text class="kg-semantic-title" x="18" y="28">' + S.escapeHtml(card.title || '语义社区') + '</text>' +
                '<text class="kg-semantic-sub" x="18" y="52">社区卡 · 知识 ' + S.escapeHtml(String(card.node_count || 0)) + ' · 关系 ' + S.escapeHtml(String(card.edge_count || 0)) + ' · 缺口 ' + S.escapeHtml(String(card.gap_count || 0)) + '</text>' +
                '<text class="kg-semantic-sub" x="18" y="78">' + S.escapeHtml(S.displayKnowledgeName(reps, '代表知识')).slice(0, 34) + '</text>' +
                '<text class="kg-semantic-warn" x="18" y="104">治理热区：' + S.escapeHtml(gaps).slice(0, 34) + '</text>' +
                '<title>语义聚合 · 点击进入 ' + S.escapeHtml(card.title || '社区') + '</title>' +
                '</g>';
        }).join('');
    }

    function mapNodeMatchesFilter(node, filter) {
        if (!node) return false;
        var filterValue = filter || 'all';
        if (filterValue === 'all') return true;
        if (filterValue === '主题') return true;
        if (filterValue === '711') return (node.seven_eleven || []).length > 0 || ((node.trust_gates || {}).missing || []).length > 0 || ((node.nine_can || {}).missing || []).length > 0;
        if (filterValue === '九可') return ((node.nine_can || {}).missing || []).length > 0 || (node.nine_can && Object.keys(node.nine_can).length > 0);
        if (filterValue === '三铁律') return ((node.trust_gates || {}).missing || []).length > 0 || (node.trust_gates && Object.keys(node.trust_gates).length > 0);
        if (filterValue === '待确认') return node.state_label === '待确认' || node.state === 'machine_suggested' || node.state === 'candidate';
        if (filterValue === '可追溯') return ((node.trust_gates || {}).missing || []).indexOf('来源链') !== -1;
        if (filterValue === '可验证') return ((node.trust_gates || {}).missing || []).indexOf('校验结果') !== -1;
        if (filterValue === '可问责') return ((node.trust_gates || {}).missing || []).indexOf('责任记录') !== -1;
        if (filterValue.indexOf('九可:') === 0) return ((node.nine_can || {}).missing || []).indexOf(filterValue.replace('九可:', '')) !== -1;
        if (node.cluster === filterValue || node.type_label === filterValue || node.state_label === filterValue) return true;
        if (JSON.stringify(node).toLowerCase().indexOf(String(filterValue).toLowerCase()) !== -1) return true;
        return (node.seven_eleven || []).indexOf(filterValue) !== -1;
    }

    function kgOrbitFilterHasNodes(filter) {
        var filterValue = filter || 'all';
        if (!filterValue || filterValue === 'all') return false;
        return (S.kgMapData.nodes || []).some(function(node) { return mapNodeMatchesFilter(node, filterValue); });
    }

    function kgSemanticChainRelationFromFocus(focusId, focusNode) {
        if (focusNode && focusNode.relation) return String(focusNode.relation || '');
        var match = String(focusId || '').match(/^chain:[^:]+:([^:]+)$/);
        return match ? match[1] : '';
    }

    function normalizeKgSubgraphNode(node) {
        var raw = node || {};
        return Object.assign({
            id: String(raw.id || ''),
            label: raw.label || raw.title || raw.id || '知识节点',
            type_label: raw.type_label || raw.type || raw.kind || '知识',
            state_label: raw.state_label || raw.state || '候选',
            owner_label: raw.owner_label || raw.module || 'KG',
            summary: raw.summary || raw.path || raw.label || raw.title || '',
            trust_gates: raw.trust_gates || { traceable: true, verifiable: false, accountable: false, missing: ['校验结果', '责任记录'] },
            nine_can: raw.nine_can || {},
            seven_eleven: raw.seven_eleven || [],
            degree: raw.degree || 1
        }, raw);
    }

    function activeKgSemanticSubgraph(relation) {
        var projection = S.kgSemanticChainProjection || {};
        var visible = projection.visible_subgraph || {};
        var sourceNodes = visible.nodes || [];
        var sourceEdges = visible.edges || [];
        if (!relation) return null;
        var edges = sourceEdges.filter(function(edge) {
            return String(edge.relation || edge.type || '') === String(relation);
        });
        if (!edges.length) return null;
        var ids = new Set();
        edges.forEach(function(edge) {
            if (edge.source) ids.add(String(edge.source));
            if (edge.target) ids.add(String(edge.target));
        });
        var nodes = sourceNodes.filter(function(node) { return ids.has(String(node.id || '')); }).map(normalizeKgSubgraphNode);
        return nodes.length ? { nodes: nodes, edges: edges, filter: relation, source: 'semantic_chain_projection' } : null;
    }

    function activeKgOrbitGraphData() {
        var focusId = S.kgOrbitFocusId || '';
        if (!focusId) return null;
        var focusNode = kgOrbitShellNodeById(focusId);
        var relation = kgSemanticChainRelationFromFocus(focusId, focusNode);
        var semanticGraph = activeKgSemanticSubgraph(relation);
        if (semanticGraph) return semanticGraph;
        var filter = (focusNode && focusNode.filter) || S.kgMapFilter || '';
        if (!filter || filter === 'all') return null;
        var nodes = (S.kgMapData.nodes || []).filter(function(node) { return mapNodeMatchesFilter(node, filter); });
        if (!nodes.length) return null;
        var ids = new Set(nodes.map(function(node) { return String(node.id || ''); }));
        var edges = (S.kgMapData.edges || []).filter(function(edge) {
            return ids.has(String(edge.source || '')) && ids.has(String(edge.target || ''));
        });
        return { nodes: nodes, edges: edges, filter: filter, source: 'map_filter' };
    }

    function mapNodeVisible(node) {
        if (!mapNodeMatchesFilter(node, S.kgMapFilter)) return false;
        if (!S.isNodeLayerVisible(node)) return false;
        if (window._kgLayerFavOnly && !S.kgFavSet().has(node.id)) return false;
        return true;
    }

    function nodeRadius(node) {
        var degree = Number((node && node.degree) || 0);
        return Math.max(12, Math.min(28, 12 + Math.round(Math.sqrt(degree))));
    }


    // Public API (66 functions)
    window.KgOrbitCube = {
        activeKgGraphSource: activeKgGraphSource,
        activeKgOrbitFace: activeKgOrbitFace,
        activeKgOrbitGraphData: activeKgOrbitGraphData,
        applyKgCubeRotation: applyKgCubeRotation,
        applyKgCubeTuning: applyKgCubeTuning,
        applyKgOrbitLayout: applyKgOrbitLayout,
        bindKgCubeClickTargets: bindKgCubeClickTargets,
        bindKgCubeDrag: bindKgCubeDrag,
        bindKgCubeTuner: bindKgCubeTuner,
        bindKgGraphSourceSwitch: bindKgGraphSourceSwitch,
        bindKgNavigationSurfacePan: bindKgNavigationSurfacePan,
        bindKgNodeHover: bindKgNodeHover,
        currentSemanticZoomLevel: currentSemanticZoomLevel,
        enterKgFaceFocus: enterKgFaceFocus,
        enterKgOnionDrillDown: enterKgOnionDrillDown,
        findKgCubeContext: findKgCubeContext,
        handleCommunityCardDrilldown: handleCommunityCardDrilldown,
        handleKgCubeReturn: handleKgCubeReturn,
        handleKgOrbitNodeClick: handleKgOrbitNodeClick,
        handlePanoramaCubeSlice: handlePanoramaCubeSlice,
        hideDeprecatedMiniNav: hideDeprecatedMiniNav,
        hideKgPanoramaCube: hideKgPanoramaCube,
        isExplicitlyNonCubeBodyTarget: isExplicitlyNonCubeBodyTarget,
        kgCheckHotzoneAndUpdateExpand: kgCheckHotzoneAndUpdateExpand,
        kgClusterColor: kgClusterColor,
        kgCubeDragHitTarget: kgCubeDragHitTarget,
        kgCubeReturnLabel: kgCubeReturnLabel,
        kgCubeTuningSnapshot: kgCubeTuningSnapshot,
        kgDynamicFaceLabel: kgDynamicFaceLabel,
        kgExpansionFocusAngle: kgExpansionFocusAngle,
        kgHotzoneCellStyle: kgHotzoneCellStyle,
        kgOrbitExpandedRender: kgOrbitExpandedRender,
        kgOrbitFilterHasNodes: kgOrbitFilterHasNodes,
        kgOrbitGhostClear: kgOrbitGhostClear,
        kgOrbitGhostUpdate: kgOrbitGhostUpdate,
        kgOrbitShellNodeById: kgOrbitShellNodeById,
        kgTuneValue: kgTuneValue,
        mapNodeMatchesFilter: mapNodeMatchesFilter,
        mapNodeVisible: mapNodeVisible,
        nearestKgCubeFace: nearestKgCubeFace,
        nodeRadius: nodeRadius,
        onKgOrbitNodeGovernanceSelect: onKgOrbitNodeGovernanceSelect,
        orientKgCubeFace: orientKgCubeFace,
        pulseKgNavigationTransition: pulseKgNavigationTransition,
        refreshKgCubeHotZones: refreshKgCubeHotZones,
        renderKgCenterAnchor: renderKgCenterAnchor,
        renderKgCubeTunerHost: renderKgCubeTunerHost,
        renderKgExpandEdge: renderKgExpandEdge,
        renderKgFaceBand: renderKgFaceBand,
        renderKgGraphSourceSwitch: renderKgGraphSourceSwitch,
        renderKgOrbitCluster: renderKgOrbitCluster,
        renderKgOrbitForActiveFace: renderKgOrbitForActiveFace,
        renderKgPanoramaCube: renderKgPanoramaCube,
        renderKgSemanticCards: renderKgSemanticCards,
        resetKgOrbitExpansion: resetKgOrbitExpansion,
        selectKgCubeSlice: selectKgCubeSlice,
        semanticAggregationCards: semanticAggregationCards,
        semanticZoomThreshold: semanticZoomThreshold,
        setKgCubeOrientation: setKgCubeOrientation,
        shouldDockKgSteeringWheel: shouldDockKgSteeringWheel,
        shouldRenderPanoramaCube: shouldRenderPanoramaCube,
        shouldRenderSemanticAggregation: shouldRenderSemanticAggregation,
        shouldStartKgCubeDrag: shouldStartKgCubeDrag,
        snapKgCubeRotation: snapKgCubeRotation,
        syncKgCubeFaceRotations: syncKgCubeFaceRotations,
        triggerDragReasoningExpansion: triggerDragReasoningExpansion,
        updateKgCubeReturnPill: updateKgCubeReturnPill
    };
})(window);
