"use strict";
// W2 守卫：桌宠主进程内嵌 core 生命周期（配置解析 / 健康短路 / 拉起 / 退出收尾）。
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs");
const os = require("os");
const path = require("path");

const LIFECYCLE = require("../apps/pet/embodiment/core_lifecycle.js");

function makeHome() {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-core-home-"));
  const ops = path.join(home, "engine", "scripts", "ops");
  fs.mkdirSync(ops, { recursive: true });
  fs.writeFileSync(path.join(ops, "siqqis_core_supervisor.py"), "# stub\n");
  return home;
}

test("resolveCoreConfig: defaults to repo root; disabled when supervisor missing or autostart off", () => {
  const c0 = LIFECYCLE.resolveCoreConfig({});
  assert.equal(c0.home, LIFECYCLE.REPO_ROOT);
  assert.equal(c0.supervisorScript, path.join(LIFECYCLE.REPO_ROOT, "engine", "scripts", "ops", "siqqis_core_supervisor.py"));
  assert.equal(c0.enabled, fs.existsSync(c0.supervisorScript));
  assert.equal(c0.port, 8899);
  const empty = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-core-empty-"));
  const cMissing = LIFECYCLE.resolveCoreConfig({ SIQQIS_CORE_HOME: empty });
  assert.equal(cMissing.enabled, false);
  assert.equal(cMissing.home, empty);
  const home = makeHome();
  const c1 = LIFECYCLE.resolveCoreConfig({ SIQQIS_CORE_HOME: home });
  assert.equal(c1.enabled, true);
  assert.equal(c1.url, "http://127.0.0.1:8899");
  assert.equal(c1.supervisorScript, path.join(home, "engine", "scripts", "ops", "siqqis_core_supervisor.py"));
  const c2 = LIFECYCLE.resolveCoreConfig({ SIQQIS_CORE_HOME: home, SIQQIS_CORE_AUTOSTART: "off" });
  assert.equal(c2.enabled, false);
  const c3 = LIFECYCLE.resolveCoreConfig({ SIQQIS_CORE_HOME: home, SIQQIS_CORE_PORT: "9123", SIQQIS_CORE_PYTHON: "C:/py/python.exe" });
  assert.equal(c3.port, 9123);
  assert.equal(c3.url, "http://127.0.0.1:9123");
  assert.equal(c3.pythonExe, "C:/py/python.exe");
});

test("ensureCoreRunning: disabled returns disabled without spawning", async () => {
  let spawned = false;
  const res = await LIFECYCLE.ensureCoreRunning(
    { enabled: false },
    { spawn: () => { spawned = true; } },
  );
  assert.equal(res.ok, false);
  assert.equal(res.reason, "disabled");
  assert.equal(spawned, false);
});

test("ensureCoreRunning: healthy short-circuits (no duplicate spawn)", async () => {
  let spawned = false;
  const cfg = { enabled: true, home: "X", port: 8899, pythonExe: "pythonw.exe", supervisorScript: "s.py", logFile: "l.log", url: "http://127.0.0.1:8899" };
  const res = await LIFECYCLE.ensureCoreRunning(cfg, {
    checkHealth: async () => true,
    spawn: () => { spawned = true; return { pid: 1 }; },
  });
  assert.deepEqual(res, { ok: true, already: true });
  assert.equal(spawned, false);
});

test("ensureCoreRunning: spawns supervisor with args and waits for health", async () => {
  const cfg = { enabled: true, home: "X", port: 8899, pythonExe: "pythonw.exe", supervisorScript: "s.py", logFile: "l.log", url: "http://127.0.0.1:8899" };
  const calls = [];
  const res = await LIFECYCLE.ensureCoreRunning(cfg, {
    checkHealth: async () => false,
    spawn: (cmd, args, opts) => { calls.push({ cmd, args, opts }); return { pid: 4242, on() {} }; },
    waitForHealth: async (url, timeout, check) => true,
    timeoutMs: 1234,
  });
  assert.equal(res.ok, true);
  assert.equal(res.spawned, true);
  assert.equal(res.pid, 4242);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].cmd, "pythonw.exe");
  assert.deepEqual(calls[0].args, ["s.py", "--port", "8899", "--log-file", "l.log"]);
  assert.equal(calls[0].opts.cwd, "X");
  assert.equal(calls[0].opts.windowsHide, true);
});

test("ensureCoreRunning: timeout is reported honestly", async () => {
  const cfg = { enabled: true, home: "X", port: 8899, pythonExe: "pythonw.exe", supervisorScript: "s.py", logFile: "", url: "http://127.0.0.1:8899" };
  const res = await LIFECYCLE.ensureCoreRunning(cfg, {
    checkHealth: async () => false,
    spawn: () => ({ pid: 7, on() {} }),
    waitForHealth: async () => false,
  });
  assert.equal(res.ok, false);
  assert.equal(res.reason, "healthz_timeout");
});

test("stopCore: no-op without child; taskkill tree on win32", () => {
  assert.deepEqual(LIFECYCLE.stopCore(null), { ok: true, stopped: false });
  const calls = [];
  const res = LIFECYCLE.stopCore({ pid: 555 }, { spawnSync: (cmd, args, opts) => calls.push({ cmd, args, opts }) });
  assert.equal(res.stopped, true);
  assert.equal(calls.length, 1);
  if (process.platform === "win32") {
    assert.equal(calls[0].cmd, "taskkill");
    assert.deepEqual(calls[0].args, ["/PID", "555", "/T", "/F"]);
  }
});
