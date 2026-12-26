"use strict";
// 守卫：面板缩放几何多屏回归（夹紧/上限按当前所在显示器 workArea，不写死主屏）。
const test = require("node:test");
const assert = require("node:assert/strict");

const PB = require("../apps/pet/embodiment/panel_bounds.js");

const PRIMARY = { x: 0, y: 0, width: 1920, height: 1040 };
const SECOND_RIGHT = { x: 1920, y: 0, width: 2560, height: 1440 };
const SECOND_LEFT = { x: -1920, y: 0, width: 1920, height: 1040 };

test("scaleToSize caps by passed workArea, not primary", () => {
  const small = { x: 0, y: 0, width: 1440, height: 900 };
  const r = PB.scaleToSize(2, small);
  assert.ok(r.scale < 2, "should cap by small display");
  assert.equal(r.height, Math.round(PB.PANEL_BASE_H * r.scale));
  assert.equal(r.wa, small);
  const big = PB.scaleToSize(2, { x: 0, y: 0, width: 3840, height: 2160 });
  assert.equal(big.scale, 2);
});

test("drag-scale on right secondary display stays on that display (not clamped to primary)", () => {
  const startW = 560;
  const startBounds = { x: 2600, y: 300, width: startW, height: 760 };
  const dx = -60; // 左边缘向外拖 60 → 放大
  const factor = 1 + -dx / startW;
  const size = PB.scaleToSize(1 * factor, SECOND_RIGHT);
  const anchor = { x: startBounds.x + startBounds.width - size.width, y: startBounds.y };
  const out = PB.panelScaleBounds(size.scale, anchor, SECOND_RIGHT);
  assert.ok(out.bounds.x >= SECOND_RIGHT.x, `x must stay in secondary: ${out.bounds.x}`);
  assert.ok(out.bounds.x + out.bounds.width <= SECOND_RIGHT.x + SECOND_RIGHT.width);
  assert.equal(out.bounds.x + out.bounds.width, startBounds.x + startBounds.width, "right edge fixed");
  assert.equal(out.bounds.y, startBounds.y, "y unchanged");
  // 回归对照：按主屏 workArea 夹紧会把 x 夹到 ~主屏右缘（远小于 1920）
  const buggy = PB.panelScaleBounds(size.scale, anchor, PRIMARY);
  assert.ok(buggy.bounds.x < 1920, "primary clamp reproduces old jump");
  assert.notEqual(out.bounds.x, buggy.bounds.x);
});

test("drag-scale on left secondary display (negative coords) stays negative", () => {
  const startBounds = { x: -1500, y: 200, width: 560, height: 760 };
  const factor = 1 + 40 / 560;
  const size = PB.scaleToSize(factor, SECOND_LEFT);
  const anchor = { x: startBounds.x + startBounds.width - size.width, y: startBounds.y };
  const out = PB.panelScaleBounds(size.scale, anchor, SECOND_LEFT);
  assert.ok(out.bounds.x < 0, `x must stay on left display: ${out.bounds.x}`);
  assert.ok(out.bounds.x >= SECOND_LEFT.x);
  assert.ok(out.bounds.x + out.bounds.width <= SECOND_LEFT.x + SECOND_LEFT.width);
});

test("clamps inside secondary display when dragged past its edge", () => {
  const out = PB.panelScaleBounds(1.2, { x: 99999, y: -9999 }, SECOND_RIGHT);
  const w = out.bounds.width;
  const h = out.bounds.height;
  assert.equal(out.bounds.x, SECOND_RIGHT.x + SECOND_RIGHT.width - w);
  assert.equal(out.bounds.y, SECOND_RIGHT.y);
});

test("centeredAnchor keeps window center on same display (Ctrl+wheel no jump)", () => {
  const current = { x: 2400, y: 400, width: 560, height: 760 };
  const anchor = PB.centeredAnchor(current, 1.5, SECOND_RIGHT);
  const out = PB.panelScaleBounds(1.5, anchor, SECOND_RIGHT);
  const c0 = { x: current.x + current.width / 2, y: current.y + current.height / 2 };
  const c1 = { x: out.bounds.x + out.bounds.width / 2, y: out.bounds.y + out.bounds.height / 2 };
  assert.ok(Math.abs(c1.x - c0.x) <= 1, `center x drift ${c1.x - c0.x}`);
  assert.ok(Math.abs(c1.y - c0.y) <= 1, `center y drift ${c1.y - c0.y}`);
  assert.ok(out.bounds.x >= SECOND_RIGHT.x, "stays on secondary display");
});

test("default anchor (no drag) is bottom-right of the given workArea", () => {
  const out = PB.panelScaleBounds(1, null, SECOND_RIGHT);
  assert.equal(out.bounds.width, PB.PANEL_BASE_W);
  assert.equal(out.bounds.height, PB.PANEL_BASE_H);
  assert.equal(out.bounds.x, SECOND_RIGHT.x + SECOND_RIGHT.width - PB.PANEL_BASE_W - PB.PANEL_MARGIN);
  assert.equal(out.bounds.y, SECOND_RIGHT.y + SECOND_RIGHT.height - PB.PANEL_BASE_H - PB.PANEL_MARGIN);
});
