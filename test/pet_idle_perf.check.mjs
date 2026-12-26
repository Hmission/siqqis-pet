/**
 * 桌宠静息功耗契约探针（docs/ui/PET_IDLE_POWER_CONTRACT.md）
 *
 * 真起 Electron + CDP，量真实页面的帧调度：
 *   P1 主画布 maxPixelRatio 上限 1.5；Stage 不自启（stageRunning=false）
 *   P2 运行态限帧 ≈30fps（帧增量上限 34fps）
 *   P3 静息：setIdleMs 到期 → asleep，perf-idle 生效，CSS 动画 paused，1.2s 内 frames 增量 0
 *   P4 指针唤醒：真实 mouseMoved → asleep=false，CSS 动画恢复 running，帧恢复
 *   P5 显式 sleep/wake 诊断口可用
 *
 * 用法： node test/pet_idle_perf.check.mjs
 */
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const KEEP = process.env.PET_IDLE_KEEP === "1";
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-idle-perf-"));

// 动态取空闲端口：固定端口可能撞上本机其它 Chrome/Electron 的 remote-debugging-port
function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.once("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
  });
}

let failed = 0;
const ok = (msg) => console.log(`[idle-perf] PASS ${msg}`);
const fail = (msg) => {
  failed += 1;
  console.log(`[idle-perf] FAIL ${msg}`);
};
const assert = (cond, msg, detail) => {
  if (cond) ok(msg);
  else fail(`${msg}${detail ? `（${detail}）` : ""}`);
};
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function electronExe() {
  if (process.platform === "win32") {
    return path.join(ROOT, "node_modules", "electron", "dist", "electron.exe");
  }
  return path.join(ROOT, "node_modules", ".bin", "electron");
}

function httpJson(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      let body = "";
      res.on("data", (chunk) => (body += chunk));
      res.on("end", () => {
        try {
          resolve(JSON.parse(body));
        } catch {
          resolve(null);
        }
      });
    });
    req.on("error", () => resolve(null));
    req.setTimeout(2000, () => {
      req.destroy();
      resolve(null);
    });
  });
}

async function waitForPage(debugPort, timeoutMs = 40000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const list = await httpJson(`http://127.0.0.1:${debugPort}/json/list`);
    if (Array.isArray(list)) {
      const page = list.find(
        (one) =>
          one &&
          one.type === "page" &&
          one.webSocketDebuggerUrl &&
          typeof one.url === "string" &&
          one.url.startsWith("http://127.0.0.1:"),
      );
      if (page) return page;
    }
    await sleep(250);
  }
  return null;
}

class Cdp {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    ws.on("message", (raw) => {
      let msg = null;
      try {
        msg = JSON.parse(raw.toString());
      } catch {
        return;
      }
      if (msg && msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message || "cdp error"));
        else resolve(msg.result);
      }
    });
  }
  static async connect(url) {
    const ws = new WebSocket(url, { perMessageDeflate: false });
    await new Promise((resolve, reject) => {
      ws.once("open", resolve);
      ws.once("error", reject);
    });
    return new Cdp(ws);
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`cdp timeout: ${method}`));
        }
      }, 15000);
    });
  }
  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
      userGesture: true,
    });
    if (result && result.exceptionDetails) {
      const text =
        (result.exceptionDetails.exception && result.exceptionDetails.exception.description) ||
        result.exceptionDetails.text ||
        "evaluate failed";
      throw new Error(text);
    }
    return result && result.result ? result.result.value : undefined;
  }
  close() {
    try {
      this.ws.close();
    } catch {}
  }
}

async function main() {
  const childEnv = { ...process.env };
  delete childEnv.ELECTRON_RUN_AS_NODE;
  delete childEnv.ELECTRON_NO_ATTACH_CONSOLE;
  const debugPort = await freePort();
  const child = spawn(
    electronExe(),
    [".", `--remote-debugging-port=${debugPort}`, `--user-data-dir=${path.join(WORK, "profile")}`],
    {
    cwd: ROOT,
    env: {
      ...childEnv,
      SIQQIS_PET_PORT: "",
      SIQQIS_CORE_AUTOSTART: "off",
      PET_LAB: "0",
      PET_DEV: "0",
      PET_SOCIAL_DIR: path.join(WORK, "social"),
      ELECTRON_DISABLE_SECURITY_WARNINGS: "1",
    },
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: false,
  });
  const logs = [];
  child.stdout.on("data", (d) => logs.push(d.toString()));
  child.stderr.on("data", (d) => logs.push(d.toString()));

  let cdp = null;
  try {
    const page = await waitForPage(debugPort);
    if (!page) throw new Error("页面没起来（CDP 没找到 page target）");
    cdp = await Cdp.connect(page.webSocketDebuggerUrl);
    await cdp.send("Runtime.enable");

    const ready = await (async () => {
      for (let i = 0; i < 100; i++) {
        const value = await cdp
          .evaluate("(() => ({ rs: document.readyState, perf: Boolean(window.siqqisPet && window.siqqisPet.perf) }))()")
          .catch(() => null);
        if (value && value.rs === "complete" && value.perf) return true;
        await sleep(250);
      }
      return false;
    })();
    if (!ready) throw new Error("页面没在 25s 内就绪（window.siqqisPet.perf 缺失）");
    ok("页面就绪，siqqisPet.perf 可用");

    const baseStats = async () => cdp.evaluate("window.siqqisPet.perf.stats()");

    // P1 静态：pixelRatio 上限 + Stage 不自启
    const stat0 = await baseStats();
    assert(stat0.maxPixelRatio === 1.5, "P1 主画布 maxPixelRatio 契约值 1.5", `got ${stat0.maxPixelRatio}`);
    assert(stat0.stageRunning === false, "P1 Stage 不自启 rAF（仅由 ticker 驱动）", `stageRunning=${stat0.stageRunning}`);
    const viewPr = await cdp.evaluate("window.siqqisPet.perf.pixelRatio()");
    assert(viewPr === 1.5, "P1 view.stage.maxPixelRatio === 1.5", `got ${viewPr}`);

    // P2 运行态限帧 ≈30fps
    await cdp.evaluate("window.siqqisPet.perf.setIdleMs(2500); window.siqqisPet.perf.wake('test-fps')");
    await sleep(250);
    const f0 = (await baseStats()).frames;
    const T = 1500;
    await sleep(T);
    const f1 = (await baseStats()).frames;
    const fps = ((f1 - f0) * 1000) / T;
    assert(fps <= 34, "P2 运行态帧率不超过 30fps 契约（含容差 ≤34fps）", `fps=${fps.toFixed(1)}`);
    assert(fps >= 5, "P2 运行态确实在产帧（>5fps）", `fps=${fps.toFixed(1)}`);

    // P3 静息：短阈值触发，落盘 0 帧 + CSS 动画停表
    // 屏蔽真实鼠标输入：测试窗口在屏幕上，物理光标划过会合法触发 pointer 唤醒（避免误报 flaky）
    await cdp.send("Input.setIgnoreInputEvents", { ignore: true });
    await cdp.evaluate("window.siqqisPet.perf.setIdleMs(700); window.siqqisPet.perf.wake('test-idle')");
    await sleep(1600);
    const asleep = await baseStats();
    assert(asleep.asleep === true, "P3 静息计时到期进入 asleep", JSON.stringify(asleep));
    assert(asleep.rafPending === false, "P3 静息后无挂起 rAF", `rafPending=${asleep.rafPending}`);
    const clsIdle = await cdp.evaluate("document.body.classList.contains('perf-idle')");
    assert(clsIdle === true, "P3 body.perf-idle 已挂上");
    const cssPaused = await cdp.evaluate(
      "getComputedStyle(document.querySelector('#sparkles .sparkle')).animationPlayState",
    );
    assert(cssPaused === "paused", "P3 装饰 CSS 动画在静息态暂停", `animationPlayState=${cssPaused}`);
    const s0 = (await baseStats()).frames;
    await sleep(1200);
    const s1 = (await baseStats()).frames;
    assert(s1 - s0 === 0, "P3 静息 1.2s 内 frames 增量 = 0", `delta=${s1 - s0}`);

    // P4 指针唤醒（真实输入事件）
    await cdp.send("Input.setIgnoreInputEvents", { ignore: false });
    await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 220, y: 260 });
    await sleep(350);
    const woke = await baseStats();
    assert(woke.asleep === false, "P4 指针移动唤醒", JSON.stringify(woke));
    const clsAwake = await cdp.evaluate("document.body.classList.contains('perf-idle')");
    assert(clsAwake === false, "P4 body.perf-idle 已移除");
    const cssRunning = await cdp.evaluate(
      "getComputedStyle(document.querySelector('#sparkles .sparkle')).animationPlayState",
    );
    assert(cssRunning === "running", "P4 装饰 CSS 动画恢复 running", `animationPlayState=${cssRunning}`);
    const w0 = (await baseStats()).frames;
    await sleep(900);
    const w1 = (await baseStats()).frames;
    assert(w1 - w0 > 0, "P4 唤醒后帧调度恢复", `delta=${w1 - w0}`);

    // P5 诊断口显式 sleep / wake
    await cdp.send("Input.setIgnoreInputEvents", { ignore: true });
    await cdp.evaluate("window.siqqisPet.perf.sleep('diag')");
    await sleep(120);
    assert((await baseStats()).asleep === true, "P5 perf.sleep() 立即静息");
    await cdp.evaluate("window.siqqisPet.perf.wake('diag')");
    await sleep(120);
    assert((await baseStats()).asleep === false, "P5 perf.wake() 立即唤醒");
  } catch (err) {
    fail(`探针异常：${err.message}`);
    if (logs.length) console.log("[idle-perf] electron tail:\n" + logs.join("").split(/\r?\n/).slice(-25).join("\n"));
  } finally {
    if (cdp) cdp.close();
    if (!KEEP) {
      if (child.pid) spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
      try {
        child.kill();
      } catch {}
      await sleep(400);
    }
    try {
      fs.rmSync(WORK, { recursive: true, force: true });
    } catch {}
  }

  console.log(failed ? `[idle-perf] ${failed} 项未通过` : "[idle-perf] 全部通过");
  process.exit(failed ? 1 : 0);
}

main();
