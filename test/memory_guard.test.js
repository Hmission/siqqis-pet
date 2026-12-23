"use strict";
// W5 守卫：长跑内存守卫（配置解析 / 指标求和 / 超阈值才决定重启，忙时跳过）。
const test = require("node:test");
const assert = require("node:assert/strict");

const MG = require("../apps/pet/embodiment/memory_guard.js");

test("resolveGuardConfig defaults and env overrides", () => {
  const c = MG.resolveGuardConfig({});
  assert.equal(c.enabled, true);
  assert.equal(c.thresholdMb, 1100);
  assert.equal(c.intervalMs, 300000);
  assert.equal(MG.resolveGuardConfig({ PET_MEMORY_GUARD: "off" }).enabled, false);
  const c2 = MG.resolveGuardConfig({ PET_MEMORY_GUARD_MB: "900", PET_MEMORY_GUARD_INTERVAL_MS: "60000" });
  assert.equal(c2.thresholdMb, 900);
  assert.equal(c2.intervalMs, 60000);
  // 过小阈值/间隔回落默认，避免误配置导致频繁重启
  const c3 = MG.resolveGuardConfig({ PET_MEMORY_GUARD_MB: "10", PET_MEMORY_GUARD_INTERVAL_MS: "5" });
  assert.equal(c3.thresholdMb, 1100);
  assert.equal(c3.intervalMs, 300000);
});

test("sumMetricsMb sums workingSetSize KB and handles empty/invalid", () => {
  assert.equal(MG.sumMetricsMb([{ memory: { workingSetSize: 1024 * 300 } }, { memory: { workingSetSize: 1024 * 200.5 } }]), 500.5);
  assert.equal(MG.sumMetricsMb([]), 0);
  assert.equal(MG.sumMetricsMb(null), 0);
  assert.equal(MG.sumMetricsMb([{ memory: {} }, { memory: { workingSetSize: "bad" } }]), 0);
});

test("evaluate restarts only above threshold and not busy", () => {
  assert.equal(MG.evaluate({ totalMb: 600, thresholdMb: 1100, busy: false }).action, "ok");
  const over = MG.evaluate({ totalMb: 1200, thresholdMb: 1100, busy: false });
  assert.equal(over.action, "restart");
  assert.equal(over.reason, "rss_over");
  assert.equal(MG.evaluate({ totalMb: 1200, thresholdMb: 1100, busy: true }).action, "skip");
  assert.equal(MG.evaluate({ totalMb: NaN, thresholdMb: 1100, busy: false }).action, "skip");
});
