/**
 * kg_interaction_controller.js — 画布交互策略控制器
 *
 * 核心约定（ADR-0050）：
 *   - Blank canvas drag is reserved for map panning（空白画布拖拽=平移地图）
 *   - Onion drilldown must come from explicit cube/ring/node targets（洋葱下钻必须来自显式目标）
 *   - Magic write is disabled; all mutations go through candidate package（禁止魔法写入）
 */
/**
 * kg_interaction_controller.js — 画布交互策略控制器
 *
 * 核心约定（ADR-0050）：
 *   - Blank canvas drag is reserved for map panning（空白画布拖拽=平移地图）
 *   - Onion drilldown must come from explicit cube/ring/node targets（洋葱下钻必须来自显式目标）
 *   - Magic write is disabled; all mutations go through candidate package（禁止魔法写入）
 */
(function(window) {
    'use strict';

    function number(value) {
        return Number(value) || 0;
    }

    function isTrackpadPanWheel(event) {
        if (!event || event.ctrlKey) return false;
        var absX = Math.abs(number(event.deltaX));
        var absY = Math.abs(number(event.deltaY));
        if (event.shiftKey || absX > 0) return true;
        return event.deltaMode === 0 && absY > 0 && absY < 70;
    }

    function wheelPanDelta(event) {
        var dx = number(event && event.deltaX);
        var dy = number(event && event.deltaY);
        if (event && event.shiftKey && !dx) dx = dy;
        return { x: dx, y: dy };
    }

    function navigationWheelZoomFactor(deltaY) {
        return Math.max(0.86, Math.min(1.18, Math.exp(-number(deltaY) * 0.0018)));
    }

    function mapWheelZoomScale(currentScale, deltaY) {
        var scale = number(currentScale) || 1;
        return Math.max(0.45, Math.min(2.8, scale * (number(deltaY) > 0 ? 0.9 : 1.1)));
    }

    function beginViewportPanState(options) {
        var state = options || {};
        if (state.panoramaActive) {
            return {
                mode: 'navigation_pan',
                panning: {
                    kind: 'navigation',
                    x: number(state.clientX),
                    y: number(state.clientY),
                    ox: number(state.navigationPan && state.navigationPan.x),
                    oy: number(state.navigationPan && state.navigationPan.y)
                }
            };
        }
        return {
            mode: 'map_pan',
            panning: {
                kind: 'map',
                x: number(state.rootPoint && state.rootPoint.x),
                y: number(state.rootPoint && state.rootPoint.y),
                ox: number(state.mapTransform && state.mapTransform.x),
                oy: number(state.mapTransform && state.mapTransform.y)
            }
        };
    }

    function orbitCenterPreviewState(options) {
        var state = options || {};
        var spread = 1 + number(state.expansion);
        var x = number(state.orbitX) * spread + number(state.panX) + number(state.dx);
        var y = number(state.orbitY) * spread + number(state.panY) + number(state.dy);
        var threshold = number(state.threshold) || 132;
        var nearCenter = Math.sqrt(x * x + y * y) < threshold;
        var nodeId = String(state.nodeId || '');
        return {
            nearCenter: nearCenter,
            previewId: nearCenter ? nodeId : '',
            x: x,
            y: y
        };
    }

    function shouldCommitOrbitCenterPreview(nodeId, previewId) {
        return !!(nodeId && previewId && String(nodeId) === String(previewId));
    }

    // ADR-0081 · 左键框选+右键拖动：左键默认框选知识网节点，右键拖动平移画布，shift/ctrl 保留多选追加
    function mapMouseDownAction(options) {
        var state = options || {};
        var button = number(state.button);
        if (state.onSemanticCard || state.onMapNode) {
            return { action: 'ignore' };
        }
        // 左键（button=0）默认框选；shiftKey 保留多选追加行为
        if (button === 0) {
            if (state.shiftKey || state.ctrlKey) {
                return { action: 'box_select', mode: 'add' };
            }
            return { action: 'box_select', mode: 'replace' };
        }
        // 右键（button=2）拖动平移画布
        if (button === 2) {
            return { action: 'pan' };
        }
        // 中键（button=1）平移画布
        if (button === 1) {
            return { action: 'pan' };
        }
        if (button === 0 && state.spacePanActive) {
            return { action: 'pan' };
        }
        return { action: 'ignore' };
    }

    function beginBoxSelectState(rootPoint, mode) {
        return {
            mode: 'box_select',
            selectionMode: mode || 'replace',
            box: {
                x: number(rootPoint && rootPoint.x),
                y: number(rootPoint && rootPoint.y)
            }
        };
    }

    function contextMenuKind(options) {
        var state = options || {};
        if (state.hasSelection && !state.onMapNode && !state.onMapEdge) return 'selection';
        if (state.onMapNode) return 'node';
        if (state.onMapEdge) return 'edge';
        return 'canvas';
    }

    function nodeSelectionMode(options) {
        var state = options || {};
        if (state.ctrlKey) return 'toggle';
        if (state.shiftKey) return 'add';
        return 'replace';
    }

    function mapNodeMouseDownAction(options) {
        var state = options || {};
        if (number(state.button) !== 0 || state.shiftKey || state.ctrlKey) {
            return { action: 'ignore' };
        }
        return { action: 'drag_node' };
    }

    function shouldClearSelectionAfterBlankPointer(options) {
        var state = options || {};
        return !!(
            state.hasSelection &&
            state.blankPointer &&
            !state.moved &&
            !state.spacePanActive &&
            number(state.button) === 0 &&
            !state.boxSelecting
        );
    }

    function mapPointerMoveAction(options) {
        var state = options || {};
        if (state.dragging) return { action: 'drag_node' };
        if (state.boxSelecting) return { action: 'update_box' };
        if (state.panningKind === 'navigation') return { action: 'pan_navigation' };
        if (state.panningKind === 'map') return { action: 'pan_map' };
        return { action: 'idle' };
    }

    function blankPointerMoved(blankPointer, clientX, clientY, threshold) {
        if (!blankPointer) return false;
        var limit = number(threshold) || 3;
        return Math.abs(number(clientX) - number(blankPointer.x)) > limit ||
            Math.abs(number(clientY) - number(blankPointer.y)) > limit;
    }

    function mapPointerUpSummary(options) {
        var state = options || {};
        // A pan that never moved (pure click classified as pan-start) must NOT count as a map gesture.
        // Without this guard, every blank-canvas click triggers renderKgMap() causing a visible flash.
        var pannedWithMove = !!(state.panning && state.moved);
        // CI-001 B5 · 右键（button=2）不应该触发图谱刷新
        var isRightClick = state.button === 2;
        return {
            hadMapGesture: !isRightClick && !!(state.dragging || pannedWithMove || state.boxSelecting),
            shouldPersistDrag: !!state.dragging,
            shouldSelectBox: !!(state.boxSelecting && state.boxComplete),
            shouldClearSelection: shouldClearSelectionAfterBlankPointer(state)
        };
    }

    function cubePointerHitTest(options) {
        var state = options || {};
        var pos = state.pos || {};
        var rect = state.rect || {};
        var width = number(rect.width);
        var height = number(rect.height);
        if (!width || !height) {
            return { hit: 'background', shouldStop: false, distance: null };
        }
        var cx = number(rect.left) + width / 2;
        var cy = number(rect.top) + height / 2;
        var dx = number(pos.x) - cx;
        var dy = number(pos.y) - cy;
        var distance = Math.sqrt(dx * dx + dy * dy);
        var radius = Math.min(width, height) / 2;
        var orbitInner = radius * (state.orbitInnerRatio || 0.62);
        var orbitOuter = radius * (state.orbitOuterRatio || 0.96);
        var hotzoneRadius = radius * (state.hotzoneRatio || 0.42);
        if (state.target === 'hotzone') return { hit: 'hotzone', shouldStop: true, distance: distance };
        if (state.target === 'cubelet') return { hit: 'cubelet', shouldStop: true, distance: distance };
        if (state.target === 'orbit') return { hit: 'orbit', shouldStop: true, distance: distance };
        // ADR-0050 P67 · WebGL canvas / .kg-cube / .kg-cube-stage 自身命中 → 视为 cube 本体可拖（消除 hotzone↔orbitInner 死区）
        if (state.target === 'cube_body') return { hit: 'cube', shouldStop: true, distance: distance };
        if (distance <= hotzoneRadius) return { hit: 'cube', shouldStop: true, distance: distance };
        if (distance >= orbitInner && distance <= orbitOuter) return { hit: 'orbit', shouldStop: true, distance: distance };
        return { hit: 'background', shouldStop: false, distance: distance };
    }

    function directionPeelAction(options) {
        var state = options || {};
        var dx = number(state.dx);
        var dy = number(state.dy);
        var threshold = number(state.threshold) || 80;
        var diagonalEnabled = !!state.diagonalEnabled;
        var absX = Math.abs(dx);
        var absY = Math.abs(dy);
        if (absX < 8 && absY < 8) {
            return { action: 'idle', faceId: null, progress: 0, shouldDock: false };
        }
        var primaryAxis = absX > absY ? 'x' : 'y';
        var distance = primaryAxis === 'x' ? absX : absY;
        var progress = Math.min(1, distance / threshold);
        var direction = 'down';
        var faceId = 'technical';
        if (primaryAxis === 'x') {
            direction = dx < 0 ? 'left' : 'right';
            faceId = dx < 0 ? 'business' : 'governance';
        } else {
            direction = dy < 0 ? 'up' : 'down';
            faceId = dy < 0 ? 'time' : 'technical';
        }
        if (diagonalEnabled) {
            if (Math.abs(absX - absY) < threshold * 0.4) {
                if (dy < 0 && dx < 0) { faceId = 'content'; direction = 'up-left'; }
                else if (dy < 0 && dx > 0) { faceId = 'state'; direction = 'up-right'; }
                else if (dy > 0 && dx < 0) { faceId = 'business'; direction = 'down-left'; }
                else if (dy > 0 && dx > 0) { faceId = 'governance'; direction = 'down-right'; }
            }
        }
        return {
            action: progress >= 1 ? 'peel' : 'pan',
            faceId: progress >= 1 ? faceId : null,
            direction: progress >= 1 ? direction : null,
            progress: progress,
            shouldDock: false
        };
    }

    function sliceIdFromAction(action) {
        var state = action || {};
        var kind = state.kind || 'panorama';
        if (kind === 'panorama') return 'panorama';
        if (kind === 'face') return 'face:' + (state.faceId || 'unknown');
        if (kind === 'cell') return 'face:' + (state.faceId || 'unknown') + '/cell:' + (state.cellId || '0');
        if (kind === 'node') return 'node:' + (state.nodeId || 'unknown');
        if (kind === 'selection') {
            var ids = (state.nodeIds || []).slice().sort();
            var hash = 0;
            for (var i = 0; i < ids.length; i++) {
                var s = String(ids[i]);
                for (var j = 0; j < s.length; j++) {
                    hash = ((hash << 5) - hash + s.charCodeAt(j)) | 0;
                }
            }
            return 'selection:' + (hash >>> 0).toString(16) + '@' + ids.length;
        }
        return 'panorama';
    }

    window.KgInteractionController = {
        isTrackpadPanWheel: isTrackpadPanWheel,
        wheelPanDelta: wheelPanDelta,
        navigationWheelZoomFactor: navigationWheelZoomFactor,
        mapWheelZoomScale: mapWheelZoomScale,
        beginViewportPanState: beginViewportPanState,
        orbitCenterPreviewState: orbitCenterPreviewState,
        shouldCommitOrbitCenterPreview: shouldCommitOrbitCenterPreview,
        mapMouseDownAction: mapMouseDownAction,
        beginBoxSelectState: beginBoxSelectState,
        contextMenuKind: contextMenuKind,
        nodeSelectionMode: nodeSelectionMode,
        mapNodeMouseDownAction: mapNodeMouseDownAction,
        shouldClearSelectionAfterBlankPointer: shouldClearSelectionAfterBlankPointer,
        mapPointerMoveAction: mapPointerMoveAction,
        blankPointerMoved: blankPointerMoved,
        mapPointerUpSummary: mapPointerUpSummary,
        cubePointerHitTest: cubePointerHitTest,
        directionPeelAction: directionPeelAction,
        sliceIdFromAction: sliceIdFromAction,
        // M3-3 · 测距 DISTANCE · BFS 最短路径
        measureShortestPath: function(nodes, edges, fromId, toId) {
            if (!nodes || !edges || !fromId || !toId || fromId === toId) {
                return { hops: 0, path: [], totalWeight: 0, found: false };
            }
            var adj = {};
            var weightMap = {};
            for (var i = 0; i < edges.length; i++) {
                var e = edges[i];
                if (!adj[e.source]) adj[e.source] = [];
                adj[e.source].push(e.target);
                var w = (typeof e.weight === 'number') ? e.weight : 1;
                weightMap[e.source + '>' + e.target] = w;
            }
            var queue = [fromId];
            var visited = { fromId: true };
            var parent = {};
            var found = false;
            while (queue.length > 0 && !found) {
                var current = queue.shift();
                var neighbors = adj[current] || [];
                for (var j = 0; j < neighbors.length; j++) {
                    var nb = neighbors[j];
                    if (visited[nb]) continue;
                    visited[nb] = true;
                    parent[nb] = current;
                    if (nb === toId) { found = true; break; }
                    queue.push(nb);
                }
            }
            if (!found) return { hops: 0, path: [], totalWeight: 0, found: false };
            var path = [toId];
            var cur = toId;
            while (parent[cur]) { path.unshift(parent[cur]); cur = parent[cur]; }
            var totalWeight = 0;
            for (var k = 0; k < path.length - 1; k++) {
                totalWeight += weightMap[path[k] + '>' + path[k + 1]] || 1;
            }
            return { hops: path.length - 1, path: path, totalWeight: totalWeight, found: true };
        }
    };
})(window);
