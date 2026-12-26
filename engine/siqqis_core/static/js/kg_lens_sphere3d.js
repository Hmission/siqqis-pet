/**
 * kg_lens_sphere3d.js — S7 3D 球壳知识图谱视图
 *
 * 设计原则（793 可视化）：
 *   - 节点按 cluster 分带（纬度带）贴球壳表面，节点大小映射 degree
 *   - 边用弧线（QuadraticBezierCurve3）渲染，透明度映射 edge.weight
 *   - 轨道控制：左键拖 = 旋转，滚轮 = 缩放，双击节点 = 飞回 2D 并聚焦
 *   - 降级策略：节点 > 200 时隐藏标签；节点 > 500 时降级回 2D 年轮视图
 *   - 依赖：window.THREE（由 kg_panorama_cube_webgl.js 加载）
 *
 * MODIFY_CONDITIONS:
 *   性能参数变更 → 同步更新 tests/web_ui/test_settings_kg_no_generic_fallback.py
 *   镜头切换逻辑 → 同步更新 kg_view_switcher.js LENSES 列表
 *
 * SSOT: docs/platform/793_KG_KNOWLEDGE_NET_DESIGN_PLAN_20260506.md §S7
 * ADR:  ADR-0050（复用 Three.js 实例）
 */
(function (global) {
    'use strict';

    var SPHERE_RADIUS = 280;
    var NODE_BASE_R = 4;
    var MAX_LABEL_NODES = 200;   // S6-2 LOD: >200 节点隐藏标签
    var MAX_EDGE_NODES = 500;    // S6-2 LOD: >500 节点降级回 2D
    var CLUSTER_COLORS = [
        '#5f55d6', '#22c55e', '#f59e0b', '#ef4444', '#06b6d4',
        '#a855f7', '#f97316', '#84cc16', '#ec4899', '#14b8a6'
    ];

    var _scene = null;
    var _camera = null;
    var _renderer = null;
    var _animId = null;
    var _canvas3d = null;
    var _isDragging = false;
    var _lastMouse = { x: 0, y: 0 };
    var _sphereGroup = null;
    var _nodeObjects = [];
    var _rotY = 0;
    var _rotX = 0.15;
    var _zoom = 1;
    var _onNodeClick = null;

    function _clusterIndex(cluster, clusterKeys) {
        var i = clusterKeys.indexOf(cluster);
        return i >= 0 ? i : 0;
    }

    function _sphericalPos(index, total, clusterIdx, clusterCount) {
        var phi = Math.acos(1 - 2 * (clusterIdx + 0.5) / clusterCount);
        var goldenAngle = Math.PI * (3 - Math.sqrt(5));
        var theta = goldenAngle * index;
        var r = SPHERE_RADIUS;
        return {
            x: r * Math.sin(phi) * Math.cos(theta),
            y: r * Math.cos(phi),
            z: r * Math.sin(phi) * Math.sin(theta)
        };
    }

    /**
     * S6-2 LOD: 节点数超过 MAX_EDGE_NODES(500) 时，通知调用方降级回 2D
     * 返回 { fallback2d: true } 表示调用方应切回 orbit2d
     */
    function init(canvas, nodes, edges, onNodeClick) {
        var THREE = global.THREE;
        if (!THREE) { console.warn('[sphere3d] THREE.js 未加载，球壳视图不可用'); return false; }
        if (nodes && nodes.length > MAX_EDGE_NODES) {
            console.warn('[sphere3d] 节点数 ' + nodes.length + ' > ' + MAX_EDGE_NODES + '，自动降级回 2D 年轮视图');
            return { fallback2d: true };
        }

        _onNodeClick = onNodeClick || null;
        _canvas3d = canvas;
        var W = canvas.clientWidth || 800;
        var H = canvas.clientHeight || 500;

        _scene = new THREE.Scene();
        _scene.background = new THREE.Color(0xfaf9f7);

        _camera = new THREE.PerspectiveCamera(45, W / H, 1, 3000);
        _camera.position.set(0, 0, 900 / _zoom);

        _renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true });
        _renderer.setPixelRatio(Math.min(global.devicePixelRatio || 1, 2));
        _renderer.setSize(W, H);

        var ambientLight = new THREE.AmbientLight(0xffffff, 0.8);
        _scene.add(ambientLight);
        var dirLight = new THREE.DirectionalLight(0xffffff, 0.4);
        dirLight.position.set(400, 400, 400);
        _scene.add(dirLight);

        _sphereGroup = new THREE.Group();
        _scene.add(_sphereGroup);

        var wireGeo = new THREE.SphereGeometry(SPHERE_RADIUS + 2, 24, 16);
        var wireMat = new THREE.MeshBasicMaterial({
            color: 0xd8d5ce, wireframe: true, opacity: 0.12, transparent: true
        });
        _sphereGroup.add(new THREE.Mesh(wireGeo, wireMat));

        var clusters = {};
        nodes.forEach(function (n) { var c = n.cluster || '其他'; if (!clusters[c]) clusters[c] = []; clusters[c].push(n); });
        var clusterKeys = Object.keys(clusters).sort();
        var clusterCount = clusterKeys.length || 1;

        _nodeObjects = [];
        nodes.forEach(function (node, idx) {
            var cluster = node.cluster || '其他';
            var ci = _clusterIndex(cluster, clusterKeys);
            var pos = _sphericalPos(idx, nodes.length, ci, clusterCount);
            var r = NODE_BASE_R + Math.min((node.degree || 0) * 0.6, 6);
            var color = CLUSTER_COLORS[ci % CLUSTER_COLORS.length];
            var geo = new THREE.SphereGeometry(r, 8, 6);
            var mat = new THREE.MeshStandardMaterial({ color: parseInt(color.replace('#', ''), 16), roughness: 0.6, metalness: 0.1 });
            var mesh = new THREE.Mesh(geo, mat);
            mesh.position.set(pos.x, pos.y, pos.z);
            mesh.userData = { nodeId: node.id, displayName: node.display_name || node.label || node.id };
            _sphereGroup.add(mesh);
            _nodeObjects.push(mesh);
        });

        if (nodes.length <= MAX_EDGE_NODES) {
            var nodeById = {};
            nodes.forEach(function (n, idx) { nodeById[n.id] = _nodeObjects[idx]; });
            edges.forEach(function (e) {
                var mA = nodeById[e.source];
                var mB = nodeById[e.target];
                if (!mA || !mB) return;
                var pA = mA.position;
                var pB = mB.position;
                var mid = new THREE.Vector3(
                    (pA.x + pB.x) * 0.3,
                    (pA.y + pB.y) * 0.3,
                    (pA.z + pB.z) * 0.3
                );
                var curve = new THREE.QuadraticBezierCurve3(pA.clone(), mid, pB.clone());
                var pts = curve.getPoints(12);
                var lineGeo = new THREE.BufferGeometry().setFromPoints(pts);
                var w = Number(e.weight) || 0.35;
                var lineMat = new THREE.LineBasicMaterial({
                    color: 0xc8c4bb, opacity: Math.max(0.15, w * 0.65), transparent: true
                });
                _sphereGroup.add(new THREE.Line(lineGeo, lineMat));
            });
        }

        _bindEvents(canvas);
        _animate();
        return true;
    }

    function _animate() {
        _animId = requestAnimationFrame(_animate);
        _sphereGroup.rotation.y = _rotY;
        _sphereGroup.rotation.x = _rotX;
        _camera.position.set(0, 0, 900 / _zoom);
        _camera.updateProjectionMatrix();
        _renderer.render(_scene, _camera);
    }

    function _bindEvents(canvas) {
        canvas.addEventListener('mousedown', function (e) { _isDragging = true; _lastMouse = { x: e.clientX, y: e.clientY }; });
        canvas.addEventListener('mousemove', function (e) {
            if (!_isDragging) return;
            var dx = (e.clientX - _lastMouse.x) * 0.005;
            var dy = (e.clientY - _lastMouse.y) * 0.005;
            _rotY += dx;
            _rotX = Math.max(-1.4, Math.min(1.4, _rotX + dy));
            _lastMouse = { x: e.clientX, y: e.clientY };
        });
        canvas.addEventListener('mouseup', function () { _isDragging = false; });
        canvas.addEventListener('mouseleave', function () { _isDragging = false; });
        canvas.addEventListener('wheel', function (e) {
            e.preventDefault();
            _zoom = Math.max(0.3, Math.min(3, _zoom - e.deltaY * 0.001));
        }, { passive: false });
        canvas.addEventListener('dblclick', function (e) {
            var THREE = global.THREE;
            if (!THREE || !_camera || !_nodeObjects.length) return;
            var rect = canvas.getBoundingClientRect();
            var mouse = new THREE.Vector2(
                ((e.clientX - rect.left) / rect.width) * 2 - 1,
                -((e.clientY - rect.top) / rect.height) * 2 + 1
            );
            var raycaster = new THREE.Raycaster();
            raycaster.setFromCamera(mouse, _camera);
            var hits = raycaster.intersectObjects(_nodeObjects);
            if (hits.length > 0 && _onNodeClick) {
                _onNodeClick(hits[0].object.userData.nodeId);
            }
        });
    }

    function destroy() {
        if (_animId) cancelAnimationFrame(_animId);
        if (_renderer) { _renderer.dispose(); _renderer = null; }
        _scene = null; _camera = null; _nodeObjects = []; _sphereGroup = null; _canvas3d = null;
    }

    function resize(W, H) {
        if (!_camera || !_renderer) return;
        _camera.aspect = W / H;
        _camera.updateProjectionMatrix();
        _renderer.setSize(W, H);
    }

    global.KgLensSphere3d = { init: init, destroy: destroy, resize: resize };

})(window);
