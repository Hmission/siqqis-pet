/**
 * 一次性视觉取证：起真实页面 → 摆好状态 → CDP 截图（PNG，带 alpha）
 *
 *   node test/ui_shot.mjs                 # 默认写 tmp/
 *   UI_SHOT_DIR=D:\x node test/ui_shot.mjs
 *
 * 产出 4 张：
 *   ui-01-status.png  左上胶囊（等待确认 + 脑，含展开态）
 *   ui-02-skin.png    皮肤卡（收窄 + 外点可收）
 *   ui-03-toasts.png  通知栈（3 条 + 溢出角标）
 *   ui-04-chat.png    对话窗（上移收窄、不压小宠）
 */
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT_DIR = process.env.UI_SHOT_DIR || path.join(ROOT, "tmp");
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-ui-shot-"));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function electronExe() {
  return process.platform === "win32"
    ? path.join(ROOT, "node_modules", "electron", "dist", "electron.exe")
    : path.join(ROOT, "node_modules", ".bin", "electron");
}
function httpJson(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => {
        try { resolve(JSON.parse(body)); } catch { resolve(null); }
      });
    });
    req.on("error", () => resolve(null));
    req.setTimeout(1500, () => { req.destroy(); resolve(null); });
  });
}
class Cdp {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    ws.on("message", (raw) => {
      let m = null;
      try { m = JSON.parse(raw.toString()); } catch { return; }
      if (m.id && this.pending.has(m.id)) {
        const { resolve, reject } = this.pending.get(m.id);
        this.pending.delete(m.id);
        m.error ? reject(new Error(m.error.message)) : resolve(m.result);
      }
    });
  }
  static async connect(url) {
    const ws = new WebSocket(url, { perMessageDeflate: false });
    await new Promise((res, rej) => { ws.once("open", res); ws.once("error", rej); });
    return new Cdp(ws);
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((res, rej) => {
      this.pending.set(id, { resolve: res, reject: rej });
      setTimeout(() => {
        if (this.pending.has(id)) { this.pending.delete(id); rej(new Error("timeout " + method)); }
      }, 20000);
    });
  }
  async evaluate(expression) {
    const r = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.text || "eval failed");
    return r.result && r.result.value;
  }
}

async function launchAndConnect() {
  // devtools 端口可能被别的进程占着（报 "Cannot start http server for devtools"），换端口重试
  for (const port of [9351, 9352, 9353, 9354, 9355]) {
    const env = { ...process.env };
    delete env.ELECTRON_RUN_AS_NODE;
    const child = spawn(electronExe(), [".", `--remote-debugging-port=${port}`, "--disable-gpu"], {
      cwd: ROOT,
      env: { ...env, SIQQIS_PET_PORT: "", SIQQIS_CORE_AUTOSTART: "off", PET_LAB: "0", PET_DEV: "0", PET_SOCIAL_DIR: path.join(WORK, "social") },
      stdio: ["ignore", "pipe", "pipe"],
    });
    child.stdout.on("data", () => {});
    child.stderr.on("data", () => {});
    let page = null;
    for (let i = 0; i < 60 && !page; i++) {
      const list = await httpJson(`http://127.0.0.1:${port}/json/list`);
      page = Array.isArray(list) ? list.find((t) => t && t.type === "page" && t.webSocketDebuggerUrl) : null;
      if (!page) await sleep(250);
    }
    if (!page) {
      if (child.pid) spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
      continue;
    }
    const cdp = await Cdp.connect(page.webSocketDebuggerUrl);
    await cdp.send("Runtime.enable");
    for (let i = 0; i < 80; i++) {
      if (await cdp.evaluate("Boolean(window.__siqqisPetUI)").catch(() => false)) break;
      await sleep(250);
    }
    return { child, cdp };
  }
  throw new Error("五个端口都没能把 devtools 起起来");
}

async function shot(cdp, name) {
  const data = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const out = path.join(OUT_DIR, name);
  fs.writeFileSync(out, Buffer.from(data.data, "base64"));
  console.log("saved", out);
}

async function main() {
  const { child, cdp } = await launchAndConnect();
  try {
    fs.mkdirSync(OUT_DIR, { recursive: true });
    // 干净起点：关掉小宠头顶气泡的实验开关、清空通知
    await cdp.evaluate(`(() => {
      localStorage.removeItem('siqqis_pet_slot_bubble');
      window.__siqqisPetUI.hideBubble();
      document.getElementById('status-text').textContent = '等待确认';
      return true;
    })()`);
    await sleep(300);

    // ① 纯色主题（星海夜航）：无投影 + 无蕾丝/蝴蝶结叠加 + 卡片贴边
    await cdp.evaluate(`(async () => {
      document.body.dataset.theme = 'star-sea';
      document.body.classList.remove('skin-maid');
      document.getElementById('left-rail').classList.add('expanded');
      document.getElementById('rail-skin').click();
      await new Promise((r) => setTimeout(r, 1200));
      return true;
    })()`);
    await sleep(500);
    await shot(cdp, "ui-01-plain-star-sea.png");

    // ② 深海女仆工坊：装饰保留（左上角饰）但投影去掉、工具栏下蕾丝已删
    await cdp.evaluate(`(async () => {
      document.body.dataset.theme = 'maid';
      document.body.classList.add('skin-maid');
      const g = document.getElementById('gallery');
      if (g) g.style.display = 'none';
      await new Promise((r) => setTimeout(r, 400));
      return true;
    })()`);
    await sleep(400);
    await shot(cdp, "ui-02-maid-no-shadow.png");

    // ③ 共振面板 + 角色让位（成长/皮肤/共振三者口径一致）
    await cdp.evaluate(`(async () => {
      document.getElementById('left-rail').classList.remove('expanded');
      document.body.classList.remove('skin-maid');
      document.body.dataset.theme = 'star-sea';
      document.body.classList.add('resonance-active');
      await new Promise((r) => setTimeout(r, 900));
      return true;
    })()`);
    await sleep(400);
    await shot(cdp, "ui-03-resonance-shift.png");

    // ④ 小宠 + 通知栈（无投影）
    await cdp.evaluate(`(async () => {
      const ui = window.__siqqisPetUI;
      document.body.classList.remove('resonance-active');
      ui.renderPlatforms({ platforms: [
        { id: 'qoder', label: 'Qoder', state: 'working', evidence: { tier: 'T1_log' }, last_event: 'UserPromptSubmit' },
        { id: 'workbuddy', label: 'WorkBuddy', state: 'waiting', evidence: { tier: 'T0_hook' }, last_event: 'PermissionRequest' },
        { id: 'deepseek', label: 'DeepSeek', state: 'idle', evidence: { tier: 'T2_process' } },
        { id: 'doubao', label: '豆包', state: 'idle', evidence: { tier: 'T2_process' } }
      ] });
      ui.hideBubble();
      ui.notify({ kind: 'task', tag: '任务', title: '链路修复升级方案交付' });
      await new Promise((r) => setTimeout(r, 1400));
      ui.notify({ kind: 'alert', tag: '告警', title: '巡检 2 项异常待处理' });
      await new Promise((r) => setTimeout(r, 1400));
      ui.notify({ kind: 'social', tag: '来信', title: '3 条' });
      await new Promise((r) => setTimeout(r, 600));
      return true;
    })()`);
    await sleep(400);
    await shot(cdp, "ui-04-toasts.png");
  } finally {
    try { cdp.ws.close(); } catch {}
    if (child.pid) spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    try { child.kill(); } catch {}
    await sleep(400);
    try { fs.rmSync(WORK, { recursive: true, force: true }); } catch {}
  }
}

main().catch((err) => {
  console.error("shot failed:", err.message);
  process.exitCode = 1;
});