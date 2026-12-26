"use strict";
// W2 Electron 生命周期接管：桌宠主进程负责拉起/收尾内嵌 siqqis-core（supervisor 单实例）。
// 配置来自环境变量（launcher.env）：SIQQIS_CORE_HOME / SIQQIS_CORE_PORT / SIQQIS_CORE_AUTOSTART / SIQQIS_CORE_PYTHON。
// 单发行包：core 内嵌在本仓 engine/，SIQQIS_CORE_HOME 未设时默认解析到本仓根（不写死开发机路径）。
// supervisor 脚本不存在 / 显式 autostart=off → disabled（诚实降级，不报假成功）。

const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn, spawnSync } = require("child_process");

const DEFAULT_PORT = 8899;
const OFF_VALUES = ["off", "0", "false", "disabled", "no"];
// 本文件位于 apps/pet/embodiment/ → 上三级为本仓根（engine/ 随本仓发行）
const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");

function resolveCoreConfig(env = process.env) {
  const home = String(env.SIQQIS_CORE_HOME || "").trim() || REPO_ROOT;
  const rawAuto = env.SIQQIS_CORE_AUTOSTART;
  const autoOff = rawAuto != null && OFF_VALUES.includes(String(rawAuto).trim().toLowerCase());
  const port = Number(env.SIQQIS_CORE_PORT) || DEFAULT_PORT;
  const pythonExe = String(
    env.SIQQIS_CORE_PYTHON || (process.platform === "win32" ? "pythonw.exe" : "python3"),
  ).trim();
  const supervisorScript = home ? path.join(home, "engine", "scripts", "ops", "siqqis_core_supervisor.py") : "";
  const logFile = home ? path.join(home, "engine", "data", "runtime", "siqqis_core_supervisor.log") : "";
  const url = String(env.SIQQIS_CORE_URL || `http://127.0.0.1:${port}`).trim().replace(/\/+$/, "");
  const enabled = !autoOff && Boolean(home) && Boolean(supervisorScript) && fs.existsSync(supervisorScript);
  return { enabled, home, port, pythonExe, supervisorScript, logFile, url };
}

function checkHealth(baseUrl, timeoutMs = 1500) {
  return new Promise((resolve) => {
    let done = false;
    const finish = (val) => {
      if (!done) {
        done = true;
        resolve(val);
      }
    };
    let req;
    try {
      req = http.get(`${baseUrl}/healthz`, { timeout: timeoutMs }, (res) => {
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => {
          body += chunk;
          if (body.length > 4096) req.destroy();
        });
        res.on("end", () => {
          try {
            const data = JSON.parse(body);
            finish(res.statusCode === 200 && data && data.profile === "siqqis-core");
          } catch {
            finish(false);
          }
        });
      });
    } catch {
      finish(false);
      return;
    }
    req.on("timeout", () => {
      req.destroy();
      finish(false);
    });
    req.on("error", () => finish(false));
  });
}

async function waitForHealth(baseUrl, timeoutMs, check) {
  const deadline = Date.now() + Math.max(0, Number(timeoutMs) || 0);
  while (Date.now() < deadline) {
    if (await check(baseUrl)) return true;
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

async function ensureCoreRunning(config, deps = {}) {
  const check = deps.checkHealth || checkHealth;
  const spawnFn = deps.spawn || spawn;
  const wait = deps.waitForHealth || waitForHealth;
  if (!config || !config.enabled) {
    return { ok: false, reason: config ? "disabled" : "no_config" };
  }
  if (await check(config.url)) {
    return { ok: true, already: true };
  }
  const args = [config.supervisorScript, "--port", String(config.port)];
  if (config.logFile) args.push("--log-file", config.logFile);
  let child;
  try {
    child = spawnFn(config.pythonExe, args, {
      cwd: config.home,
      windowsHide: true,
      stdio: "ignore",
    });
  } catch (err) {
    return { ok: false, reason: "spawn_failed", error: String((err && err.message) || err) };
  }
  if (child && typeof child.on === "function") {
    child.on("error", () => {});
  }
  const healthy = await wait(config.url, deps.timeoutMs || 20000, check);
  if (healthy) return { ok: true, spawned: true, pid: child && child.pid };
  return { ok: false, reason: "healthz_timeout", pid: child && child.pid };
}

function stopCore(child, deps = {}) {
  if (!child || !child.pid) return { ok: true, stopped: false };
  const run = deps.spawnSync || spawnSync;
  try {
    if (process.platform === "win32") {
      run("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
    } else {
      child.kill();
    }
  } catch {
    // 退出路径不抛异常
  }
  return { ok: true, stopped: true, pid: child.pid };
}

module.exports = {
  DEFAULT_PORT,
  REPO_ROOT,
  resolveCoreConfig,
  checkHealth,
  waitForHealth,
  ensureCoreRunning,
  stopCore,
};
