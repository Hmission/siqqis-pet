const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.resolve(__dirname, '..', '..');
const controllerPath = path.join(root, 'human_review', 'web_ui', 'static', 'js', 'kg_interaction_controller.js');

function assertEqual(name, actual, expected) {
  if (actual !== expected) {
    throw new Error(`${name}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

function assertClose(name, actual, expected, tolerance = 1e-9) {
  if (Math.abs(actual - expected) > tolerance) {
    throw new Error(`${name}: expected ${expected}, got ${actual}`);
  }
}

function assertTrue(name, value) {
  if (!value) throw new Error(`${name}: expected truthy, got ${JSON.stringify(value)}`);
}

function loadController() {
  const sandbox = { window: {} };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(controllerPath, 'utf8'), sandbox, { filename: controllerPath });
  return sandbox.window.KgInteractionController;
}

function run() {
  const controller = loadController();
  assertTrue('controller export', controller);

  assertEqual('trackpad horizontal wheel', controller.isTrackpadPanWheel({ deltaX: 4, deltaY: 0, deltaMode: 0 }), true);
  assertEqual('ctrl wheel is zoom not pan', controller.isTrackpadPanWheel({ ctrlKey: true, deltaX: 0, deltaY: 10, deltaMode: 0 }), false);
  assertEqual('shift wheel pan dx', controller.wheelPanDelta({ shiftKey: true, deltaX: 0, deltaY: 12 }).x, 12);
  assertClose('navigation zoom factor', controller.navigationWheelZoomFactor(0), 1);
  assertClose('map zoom in', controller.mapWheelZoomScale(1, -1), 1.1);
  assertClose('map zoom out', controller.mapWheelZoomScale(1, 1), 0.9);

  const navigationPan = controller.beginViewportPanState({
    panoramaActive: true,
    clientX: 12,
    clientY: 24,
    navigationPan: { x: 4, y: 8 },
  });
  assertEqual('navigation pan mode', navigationPan.mode, 'navigation_pan');
  assertEqual('navigation pan kind', navigationPan.panning.kind, 'navigation');
  assertEqual('navigation pan origin x', navigationPan.panning.ox, 4);

  const mapPan = controller.beginViewportPanState({
    rootPoint: { x: 18, y: 28 },
    mapTransform: { x: 3, y: 5 },
  });
  assertEqual('map pan mode', mapPan.mode, 'map_pan');
  assertEqual('map pan kind', mapPan.panning.kind, 'map');
  assertEqual('map pan origin y', mapPan.panning.oy, 5);

  const preview = controller.orbitCenterPreviewState({
    nodeId: 'siqqis_core',
    orbitX: 20,
    orbitY: 20,
    panX: 0,
    panY: 0,
    dx: 0,
    dy: 0,
    threshold: 40,
  });
  assertEqual('orbit center preview id', preview.previewId, 'siqqis_core');
  assertEqual('commit preview id', controller.shouldCommitOrbitCenterPreview('siqqis_core', preview.previewId), true);

  assertEqual('mousedown box select', controller.mapMouseDownAction({ button: 0, shiftKey: true }).action, 'box_select');
  // ADR-0081 · 右键拖动 = pan（由 ignore 改为 pan）
  assertEqual('mousedown right drag pan', controller.mapMouseDownAction({ button: 2 }).action, 'pan');
  assertEqual('mousedown left box', controller.mapMouseDownAction({ button: 0 }).action, 'box_select');
  assertEqual('box select mode', controller.beginBoxSelectState({ x: 7, y: 9 }, 'replace').mode, 'box_select');
  assertEqual('context selection menu', controller.contextMenuKind({ hasSelection: true }), 'selection');
  assertEqual('context edge menu', controller.contextMenuKind({ onMapEdge: true }), 'edge');
  assertEqual('node selection ctrl', controller.nodeSelectionMode({ ctrlKey: true }), 'toggle');
  assertEqual('node selection shift', controller.nodeSelectionMode({ shiftKey: true }), 'add');
  assertEqual('node drag action', controller.mapNodeMouseDownAction({ button: 0 }).action, 'drag_node');
  assertEqual('node drag ignore modifier', controller.mapNodeMouseDownAction({ button: 0, shiftKey: true }).action, 'ignore');
  assertEqual('blank clear', controller.shouldClearSelectionAfterBlankPointer({
    hasSelection: true,
    blankPointer: true,
    moved: false,
    spacePanActive: false,
    button: 0,
    boxSelecting: false,
  }), true);

  assertEqual('move drag', controller.mapPointerMoveAction({ dragging: true }).action, 'drag_node');
  assertEqual('move box', controller.mapPointerMoveAction({ boxSelecting: true }).action, 'update_box');
  assertEqual('move navigation', controller.mapPointerMoveAction({ panningKind: 'navigation' }).action, 'pan_navigation');
  assertEqual('move map', controller.mapPointerMoveAction({ panningKind: 'map' }).action, 'pan_map');
  assertEqual('blank pointer moved', controller.blankPointerMoved({ x: 10, y: 10 }, 14, 10, 3), true);
  const up = controller.mapPointerUpSummary({
    dragging: false,
    panning: true,
    boxSelecting: false,
    hasSelection: true,
    blankPointer: true,
    moved: false,
    button: 0,
  });
  // ADR-0081 · panning without move = no map gesture (prevents blank-click renderKgMap flash)
  assertEqual('up had gesture', up.hadMapGesture, false);
  assertEqual('up clear selection', up.shouldClearSelection, true);

  // P64 · cubePointerHitTest 收紧
  const rect = { left: 0, top: 0, width: 200, height: 200 };
  const center = controller.cubePointerHitTest({ pos: { x: 100, y: 100 }, rect: rect });
  assertEqual('hit center => cube', center.hit, 'cube');
  assertEqual('hit center => stop', center.shouldStop, true);
  const orbit = controller.cubePointerHitTest({ pos: { x: 100, y: 188 }, rect: rect });
  assertEqual('hit orbit ring', orbit.hit, 'orbit');
  assertEqual('hit orbit => stop', orbit.shouldStop, true);
  const blank = controller.cubePointerHitTest({ pos: { x: 100, y: 199 }, rect: rect });
  assertEqual('hit far edge background', blank.hit, 'background');
  assertEqual('hit background => no stop', blank.shouldStop, false);
  const explicit = controller.cubePointerHitTest({ pos: { x: 0, y: 0 }, rect: rect, target: 'hotzone' });
  assertEqual('explicit hotzone target', explicit.hit, 'hotzone');

  // P66 · ADR-0050 face_inner_radius 80 (viewBox 220) ≈ ratio 80/110 = 0.727 几何边界
  // stage 半径 100，face_inner_radius=80 ratio → orbitInner=72.7；hotzoneRadius=42 (默认)
  const innerRatio = 80 / 110; // ≈ 0.7272
  const cubeWithNewRing = controller.cubePointerHitTest({
    pos: { x: 100, y: 100 }, rect: rect, orbitInnerRatio: innerRatio
  });
  assertEqual('p66 stage center => cube even with face_inner_radius=80', cubeWithNewRing.hit, 'cube');
  // 距中心 60px（位于旧 orbitInner=62 之外、新 orbitInner≈72.7 之内）→ 旧 ratio=orbit；新 ratio=background
  const tightenZone = controller.cubePointerHitTest({
    pos: { x: 100, y: 160 }, rect: rect, orbitInnerRatio: innerRatio
  });
  assertEqual('p66 inner gap with new ring is background', tightenZone.hit, 'background');
  assertEqual('p66 inner gap should not stop', tightenZone.shouldStop, false);
  // 距中心 80px (= orbitInner)：边界外侧
  const onRing = controller.cubePointerHitTest({
    pos: { x: 100, y: 180 }, rect: rect, orbitInnerRatio: innerRatio
  });
  assertEqual('p66 80px hits orbit ring with new ratio', onRing.hit, 'orbit');

  // P67 · ADR-0050 cube_body explicit target → 即便落在死区也判 cube/shouldStop
  const cubeBodyDeadzone = controller.cubePointerHitTest({
    pos: { x: 100, y: 160 }, rect: rect, orbitInnerRatio: innerRatio, target: 'cube_body'
  });
  assertEqual('p67 cube_body in dead zone => cube', cubeBodyDeadzone.hit, 'cube');
  assertEqual('p67 cube_body in dead zone => stop', cubeBodyDeadzone.shouldStop, true);
  // cube_body target on background area still resolves to cube → drag in panorama 全景拖
  const cubeBodyEdge = controller.cubePointerHitTest({
    pos: { x: 100, y: 199 }, rect: rect, target: 'cube_body'
  });
  assertEqual('p67 cube_body at far edge => cube', cubeBodyEdge.hit, 'cube');
  assertEqual('p67 cube_body at far edge => stop', cubeBodyEdge.shouldStop, true);

  // P62 · directionPeelAction
  const idle = controller.directionPeelAction({ dx: 0, dy: 0, threshold: 80 });
  assertEqual('idle action', idle.action, 'idle');
  const horizontal = controller.directionPeelAction({ dx: 120, dy: 10, threshold: 80 });
  assertEqual('horizontal => peel', horizontal.action, 'peel');
  assertEqual('horizontal faceId governance', horizontal.faceId, 'governance');
  assertEqual('horizontal direction right', horizontal.direction, 'right');
  const horizontalLeft = controller.directionPeelAction({ dx: -120, dy: 10, threshold: 80 });
  assertEqual('horizontal left faceId business', horizontalLeft.faceId, 'business');
  const verticalShort = controller.directionPeelAction({ dx: 4, dy: -40, threshold: 80 });
  assertEqual('vertical short => pan progress', verticalShort.action, 'pan');
  assertClose('vertical short progress', verticalShort.progress, 0.5, 1e-6);
  const verticalUp = controller.directionPeelAction({ dx: 6, dy: -120, threshold: 80 });
  assertEqual('vertical up => peel', verticalUp.action, 'peel');
  assertEqual('vertical up faceId time', verticalUp.faceId, 'time');
  assertEqual('vertical up should not dock map onion', verticalUp.shouldDock, false);
  const verticalDown = controller.directionPeelAction({ dx: -6, dy: 120, threshold: 80 });
  assertEqual('vertical down faceId technical', verticalDown.faceId, 'technical');

  // P65 · sliceIdFromAction
  assertEqual('slice panorama', controller.sliceIdFromAction({ kind: 'panorama' }), 'panorama');
  assertEqual('slice face', controller.sliceIdFromAction({ kind: 'face', faceId: 'time' }), 'face:time');
  assertEqual('slice cell', controller.sliceIdFromAction({ kind: 'cell', faceId: 'time', cellId: 3 }), 'face:time/cell:3');
  assertEqual('slice node', controller.sliceIdFromAction({ kind: 'node', nodeId: 'siqqis_core' }), 'node:siqqis_core');
  const selA = controller.sliceIdFromAction({ kind: 'selection', nodeIds: ['a', 'b'] });
  const selB = controller.sliceIdFromAction({ kind: 'selection', nodeIds: ['b', 'a'] });
  assertEqual('selection stable hash', selA, selB);
  assertTrue('selection prefix', /^selection:[0-9a-f]+@2$/.test(selA));

  return { ok: true, assertions: 61, controller: path.relative(root, controllerPath) };
}

try {
  console.log(JSON.stringify(run(), null, 2));
} catch (error) {
  console.error(JSON.stringify({ ok: false, error: error.message }, null, 2));
  process.exit(1);
}
