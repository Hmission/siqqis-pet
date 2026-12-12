"use strict";

/**
 * 引擎进程监管器（身体侧）。
 *
 * 职责：把「引擎」当成身体的一个器官来管——找得到就起、起不来就明说降级、
 * 起得来就常驻、退出时收掉。
 *
 * 三条硬约束（2026-12-12 实测得出）：
 *  1. 引擎没装 → state=absent，**不抛错**，身体进入降级模式而不是白屏。
 *  2. 端口已有人监听 → state=external，复用，不抢占（开发机上常年有真实实例占着端口）。
 *  3. 启动要显式给 STORAGE_BACKEND=json，否则引擎默认要求 PG，起不来。
 */

const { spawn } = require("node:child_process");
const net = require("node:net");
const path = require("node:path");
const fs = require("node:fs");
const http = require("node:http");

const DEFAULT_ENTRY = "king_agent_daemon.py";
const DEFAULT_PORT = 18099;

function portOpen(host, port, timeout = 400) {
  return new Promise((resolve) => {
    const socket = net.connect({ host, port });
    const done = (ok) => {
      socket.destroy();
      resolve(ok);
    };
    socket.setTimeout(timeout);
    socket.once("connect", () => done(true));
    socket.once("error", () => done(false));
    socket.once("timeout", () => done(false));
  });
}

function httpGetJson(host, port, urlPath, timeout = 3000) {
  return new Promise((resolve) => {
    const req = http.request({ host, port, path: urlPath, method: "GET", timeout }, (res) => {
      let body = "";
      res.on("data", (chunk) => {
        body += chunk;
        if (body.length > 64 * 1024) res.destroy();
      });
      res.on("end", () => {
        try {
          resolve({ ok: res.statusCode === 200, status: res.statusCode, json: JSON.parse(body) });
        } catch {
          resolve({ ok: false, status: res.statusCode, raw: body.slice(0, 200) });
        }
      });
    });
    req.on("timeout", () => {
      req.destroy();
      resolve({ ok: false, error: "timeout" });
    });
    req.on("error", (err) => resolve({ ok: false, error: err.message }));
    req.end();
  });
}

class EngineSupervisor {
  constructor(options = {}) {
    this.root = options.root || path.join(process.cwd(), "engine");
    this.entry = options.entry || DEFAULT_ENTRY;
    this.host = options.host || "127.0.0.1";
    this.port = Number(options.port) || DEFAULT_PORT;
    this.python = options.python || process.env.PET_PYTHON || "python";
    this.autoStart = options.autoStart !== false;
    this.heartbeat = null;
    this.child = null;
    this.state = "idle";
    this.error = null;
    this.startedAt = null;
  }

  entryPath() {
    return path.join(this.root, this.entry);
  }

  /** 引擎是否装好（只判断入口存在，不判断能否跑） */
  installed() {
    try {
      return fs.existsSync(this.entryPath());
    } catch {
      return false;
    }
  }

  status() {
    return {
      state: this.state,
      installed: this.installed(),
      port: this.port,
      pid: this.child ? this.child.pid : null,
      uptime_ms: this.startedAt ? Date.now() - this.startedAt : null,
      error: this.error,
      engine_root: this.root,
    };
  }

  async waitForPort(timeoutMs = 45000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (await portOpen(this.host, this.port)) return true;
      if (this.child && this.child.exitCode !== null) return false;
      await new Promise((r) => setTimeout(r, 600));
    }
    return false;
  }

  async start() {
    if (this.state === "running" || this.state === "external") return this.status();

    if (!this.installed()) {
      this.state = "absent";
      this.error = `引擎未安装：${this.entryPath()}`;
      return this.status();
    }

    // 端口已有人用 → 复用，不抢（开发机上常有真实实例）
    if (await portOpen(this.host, this.port)) {
      this.state = "external";
      this.heartbeat = await httpGetJson(this.host, this.port, "/api/healthz");
      return this.status();
    }

    if (!this.autoStart) {
      this.state = "stopped";
      return this.status();
    }

    const env = {
      ...process.env,
      PYTHONPATH: this.root,
      PYTHONIOENCODING: "utf-8",
      // 自包含运行：不依赖外部 .env；否则引擎默认要求 PG
      STORAGE_BACKEND: process.env.STORAGE_BACKEND || "json",
      SIQQIS_LIFE_PORT: String(this.port),
      SIQQIS_STANDALONE: "1",
    };

    this.state = "starting";
    this.error = null;
    this.startedAt = Date.now();
    this.child = spawn(this.python, [this.entry], {
      cwd: this.root,
      env,
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    });
    this.child.stdout.on("data", (d) => console.log(`[engine] ${String(d).trimEnd()}`));
    this.child.stderr.on("data", (d) => console.log(`[engine:err] ${String(d).trimEnd()}`));
    this.child.on("exit", (code, signal) => {
      if (this.state === "running" || this.state === "starting") {
        this.state = code === 0 ? "stopped" : "crashed";
        this.error = code === 0 ? null : `engine exited code=${code} signal=${signal}`;
      }
      this.child = null;
    });

    const up = await this.waitForPort();
    if (!up) {
      this.state = this.child ? "starting" : "crashed";
      this.error = this.error || "引擎在 45 秒内未监听端口";
      return this.status();
    }

    this.heartbeat = await httpGetJson(this.host, this.port, "/api/healthz");
    this.state = this.heartbeat && this.heartbeat.ok ? "running" : "degraded";
    if (!this.heartbeat || !this.heartbeat.ok) {
      this.error = "端口已开但 /api/healthz 未通过";
    }
    return this.status();
  }

  async stop() {
    if (!this.child) {
      if (this.state === "external") this.state = "stopped";
      return this.status();
    }
    const child = this.child;
    child.kill();
    await new Promise((resolve) => {
      const timer = setTimeout(resolve, 8000);
      child.once("exit", () => {
        clearTimeout(timer);
        resolve();
      });
    });
    this.child = null;
    this.state = "stopped";
    return this.status();
  }
}

module.exports = { EngineSupervisor, DEFAULT_PORT, DEFAULT_ENTRY };