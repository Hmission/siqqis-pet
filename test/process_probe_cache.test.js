"use strict";
// 守卫：探针失败(null)也进 TTL 缓存——tasklist 慢/超时时不重复阻塞主进程。
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROBE = path.join(__dirname, "..", "apps", "pet", "status", "process_probe.js");

test("probeProcessNames caches null failure within TTL and retries after TTL", async () => {
  process.env.PET_PROBE_TTL_MS = "200";
  const cp = require("node:child_process");
  const orig = cp.execFileSync;
  let calls = 0;
  cp.execFileSync = () => {
    calls += 1;
    throw new Error("tasklist timeout (simulated)");
  };
  delete require.cache[require.resolve(PROBE)];
  const mod = require(PROBE);
  try {
    const first = mod.probeProcessNames();
    assert.equal(first, null);
    assert.equal(calls, 1);
    const t0 = Date.now();
    const second = mod.probeProcessNames();
    const dt = Date.now() - t0;
    assert.equal(second, null);
    assert.ok(dt < 100, `cache hit should be fast, got ${dt}ms`);
    assert.equal(calls, 1, "must not re-run sync probe within TTL");
    await new Promise((r) => setTimeout(r, 230));
    const third = mod.probeProcessNames();
    assert.equal(third, null);
    assert.equal(calls, 2, "must retry sync probe after TTL");
  } finally {
    cp.execFileSync = orig;
    delete require.cache[require.resolve(PROBE)];
    delete process.env.PET_PROBE_TTL_MS;
  }
});
