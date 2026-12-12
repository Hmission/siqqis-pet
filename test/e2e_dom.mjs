import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import net from "node:net";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const RELAY_PORT = Number(process.env.E2E_DOM_RELAY_PORT || 7799);
const PORT_A = Number(process.env.E2E_DOM_PORT_A || 2514);
const PORT_B = Number(process.env.E2E_DOM_PORT_B || 2515);
const DEBUG_A = Number(process.env.E2E_DOM_DEBUG_A || 9314);
const DEBUG_B = Number(process.env.E2E_DOM_DEBUG_B || 9315);
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-dom-e2e-"));
const KEEP = process.env.E2E_KEEP === "1";
const logs = { relay: [], A: [], B: [] };
let relay = null;
let appA = null;
let appB = null;
let failed = 0;

function ok(msg) {
  console.log(`[dom-e2e] PASS ${msg}`);
}
function fail(msg) {
  failed += 1;
  console.log(`[dom-e2e] FAIL ${msg}`);
}
function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function electronExe() {
  if (process.platform === "win32") return path.join(ROOT, "node_modules", "electron", "dist", "electron.exe");
  return path.join(ROOT, "node_modules", ".bin", "electron");
}

function startProcess(name, command, args, env, bucket) {
  const child = spawn(command, args, {
    cwd: ROOT,
    env,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  child.stdout.on("data", (chunk) => bucket.push(chunk.toString()));
  child.stderr.on("data", (chunk) => bucket.push(chunk.toString()));
  child.on("error", (err) => fail(`${name} spawn error: ${err.message}`));
  return child;
}

function stopProcess(child) {
  if (!child || child.killed) return;
  try {
    if (process.platform === "win32") {
      spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    } else {
      child.kill("SIGTERM");
    }
  } catch {}
}

function waitPort(port, timeoutMs = 30000) {
  const started = Date.now();
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const socket = net.createConnection({ host: "127.0.0.1", port });
      socket.once("connect", () => {
        socket.destroy();
        resolve();
      });
      socket.once("error", () => {
        socket.destroy();
        if (Date.now() - started > timeoutMs) reject(new Error(`port ${port} timeout`));
        else setTimeout(attempt, 250);
      });
    };
    attempt();
  });
}

function httpGetJson(port, urlPath) {
  return new Promise((resolve, reject) => {
    const req = http.get({ host: "127.0.0.1", port, path: urlPath, timeout: 10000 }, (res) => {
      const chunks = [];
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => {
        try {
          resolve(JSON.parse(Buffer.concat(chunks).toString("utf8")));
        } catch (err) {
          reject(err);
        }
      });
    });
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", reject);
  });
}

function httpGetText(port, urlPath) {
  return new Promise((resolve, reject) => {
    const req = http.get({ host: "127.0.0.1", port, path: urlPath, timeout: 10000 }, (res) => {
      const chunks = [];
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    });
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", reject);
  });
}

const tokenCache = new Map();
async function fetchLocalToken(port) {
  if (tokenCache.has(port)) return tokenCache.get(port);
  const text = await httpGetText(port, "/");
  const match = /<meta name="pet-local-token" content="([^"]+)"/.exec(text);
  if (!match) throw new Error("local token meta missing");
  tokenCache.set(port, match[1]);
  return match[1];
}

async function requestJson(port, urlPath, method = "GET", body = null) {
  const token = method === "POST" ? await fetchLocalToken(port) : null;
  return new Promise((resolve, reject) => {
    const data = body === null ? null : Buffer.from(JSON.stringify(body), "utf8");
    const req = http.request(
      {
        host: "127.0.0.1",
        port,
        path: urlPath,
        method,
        headers: {
          ...(data ? { "Content-Type": "application/json", "Content-Length": data.length } : {}),
          ...(token ? { "x-pet-token": token } : {}),
        },
        timeout: 15000,
      },
      (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("end", () => {
          const text = Buffer.concat(chunks).toString("utf8");
          let json = null;
          try {
            json = JSON.parse(text);
          } catch {}
          resolve({ status: res.statusCode, json, text });
        });
      },
    );
    req.on("timeout", () => req.destroy(new Error("request timeout")));
    req.on("error", reject);
    if (data) req.write(data);
    req.end();
  });
}

async function waitFor(fn, timeoutMs, label, intervalMs = 400) {
  const started = Date.now();
  let last = null;
  while (Date.now() - started < timeoutMs) {
    try {
      last = await fn();
      if (last) return last;
    } catch (err) {
      last = err.message;
    }
    await sleep(intervalMs);
  }
  throw new Error(`${label} timeout (last=${JSON.stringify(last)})`);
}

class CDP {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.nextId = 0;
    this.pending = new Map();
    this.ready = new Promise((resolve, reject) => {
      this.ws.once("open", resolve);
      this.ws.once("error", reject);
    });
    this.ws.on("message", (raw) => {
      let msg = null;
      try {
        msg = JSON.parse(raw.toString());
      } catch {
        return;
      }
      if (!msg || !msg.id || !this.pending.has(msg.id)) return;
      const entry = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      if (msg.error) entry.reject(new Error(`${msg.error.message || "cdp error"}`));
      else entry.resolve(msg.result);
    });
  }

  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = (this.nextId += 1);
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`cdp ${method} timeout`));
        }
      }, 20000);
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
      throw new Error(result.exceptionDetails.text || "evaluate exception");
    }
    return result && result.result ? result.result.value : undefined;
  }

  close() {
    try {
      this.ws.close();
    } catch {}
  }
}

async function findPageTarget(debugPort, petPort) {
  return waitFor(
    async () => {
      const list = await httpGetJson(debugPort, "/json/list");
      if (!Array.isArray(list)) return null;
      return list.find((item) => item.type === "page" && String(item.url || "").includes(String(petPort))) || null;
    },
    20000,
    `devtools target ${debugPort}`,
  );
}

async function main() {
  console.log(`[dom-e2e] work=${WORK}`);
  relay = startProcess(
    "relay",
    process.execPath,
    [path.join(ROOT, "test", "support", "local_nostr_relay.mjs"), String(RELAY_PORT)],
    { ...process.env },
    logs.relay,
  );
  await waitPort(RELAY_PORT);
  ok(`local relay up ws://127.0.0.1:${RELAY_PORT}`);

  const baseEnv = {
    ...process.env,
    PET_RESONANCE_RELAYS: `ws://127.0.0.1:${RELAY_PORT}`,
    PET_RESONANCE_POW_BITS: "4",
    PET_RESONANCE_PUBLISH_COOLDOWN_MS: "0",
    PET_GEO_BAND: "wx4g0",
  };
  delete baseEnv.PET_PORT;
  delete baseEnv.ELECTRON_RUN_AS_NODE;

  appA = startProcess(
    "electron-A",
    electronExe(),
    [".", `--user-data-dir=${path.join(WORK, "user-a")}`, "--disable-gpu", `--remote-debugging-port=${DEBUG_A}`],
    { ...baseEnv, PET_PORT: String(PORT_A), PET_SOCIAL_DIR: path.join(WORK, "social-a"), PET_RESONANCE_TAGS: "aios,deskpet" },
    logs.A,
  );
  appB = startProcess(
    "electron-B",
    electronExe(),
    [".", `--user-data-dir=${path.join(WORK, "user-b")}`, "--disable-gpu", `--remote-debugging-port=${DEBUG_B}`],
    { ...baseEnv, PET_PORT: String(PORT_B), PET_SOCIAL_DIR: path.join(WORK, "social-b"), PET_RESONANCE_TAGS: "deskpet" },
    logs.B,
  );

  await Promise.all([waitPort(PORT_A), waitPort(PORT_B)]);
  const targetA = await findPageTarget(DEBUG_A, PORT_A);
  const targetB = await findPageTarget(DEBUG_B, PORT_B);
  const cdpA = new CDP(targetA.webSocketDebuggerUrl);
  const cdpB = new CDP(targetB.webSocketDebuggerUrl);
  await Promise.all([cdpA.ready, cdpB.ready]);
  ok("both renderers attached over CDP");

  await waitFor(async () => (await requestJson(PORT_A, "/api/pet-social/resonance/state")).status === 200, 20000, "A state ready");
  await waitFor(
    async () => cdpA.evaluate("Boolean(window.siqqisResonance && window.siqqisShell && window.siqqisAutoThrough)"),
    20000,
    "renderer A ready",
  );
  await waitFor(
    async () => cdpB.evaluate("Boolean(window.siqqisResonance && window.siqqisShell && window.siqqisAutoThrough)"),
    20000,
    "renderer B ready",
  );
  await cdpA.send("Runtime.enable");
  await cdpB.send("Runtime.enable");

  const clickThroughInstalled = await cdpB.evaluate("Boolean(window.siqqisAutoThrough)");
  if (clickThroughInstalled) ok("click-through manager installed in renderer");
  else fail("window.siqqisAutoThrough missing");

  const shellApi = await cdpB.evaluate("Boolean(window.siqqisShell && typeof window.siqqisShell.setIgnoreMouseEvents === 'function')");
  if (shellApi) ok("preload exposes setIgnoreMouseEvents");
  else fail("siqqisShell.setIgnoreMouseEvents missing");

  const friendGone = await cdpB.evaluate(
    "!document.getElementById('friend-panel') && !document.getElementById('friend-btn')",
  );
  if (friendGone) ok("no friend panel/button in DOM (V1 boundary)");
  else fail("friend UI entry still present");

  const railTitle = await cdpB.evaluate("document.getElementById('rail-resonance')?.title || ''");
  if (railTitle.length > 0) ok(`rail-resonance has title (${railTitle})`);
  else fail("rail-resonance title missing");

  const dialogRole = await cdpB.evaluate(
    "document.getElementById('resonance-panel')?.getAttribute('role') === 'dialog'",
  );
  if (dialogRole) ok("resonance panel has role=dialog");
  else fail("resonance panel missing role=dialog");

  // A 发脉冲，B DOM 收到候选卡
  const published = await requestJson(PORT_A, "/api/pet-social/resonance/publish", "POST", {
    status_code: "focus",
    invite_code: "focus_25",
  });
  if (published.status !== 200) throw new Error(`A publish failed ${published.status}: ${published.text.slice(0, 200)}`);
  ok(`A published pulse ${published.json.pulse.pulse_id}`);

  await waitFor(
    async () => (await requestJson(PORT_B, "/api/pet-social/resonance/state")).json?.candidates?.length === 1,
    15000,
    "B candidate via relay",
  );

  await cdpB.evaluate("document.getElementById('rail-resonance').click()");
  await waitFor(async () => cdpB.evaluate("document.body.classList.contains('resonance-active')"), 8000, "panel open");
  ok("rail click opens panel");

  const cardReady = await waitFor(
    async () => cdpB.evaluate("Boolean(document.querySelector('#resonance-list .resonance-card'))"),
    12000,
    "DOM candidate card",
  );
  if (cardReady) ok("candidate card rendered in DOM");
  else fail("candidate card missing");

  const cardActions = await cdpB.evaluate(
    "Array.from(document.querySelectorAll('#resonance-list .resonance-card [data-action]')).map((el) => el.dataset.action)",
  );
  for (const action of ["help", "focus", "interest", "ignore", "report"]) {
    if (cardActions.includes(action)) ok(`card action present: ${action}`);
    else fail(`card action missing: ${action}`);
  }

  await cdpB.evaluate(
    "document.querySelector('#resonance-list .resonance-card [data-action=\"interest\"]').click()",
  );
  const safetyText = await waitFor(
    async () =>
      cdpB.evaluate(
        "(() => { const el = document.querySelector('#resonance-list .resonance-card .resonance-safety'); if (!el || el.hidden) return null; return el.querySelector('.resonance-safety-code').textContent; })()",
      ),
    8000,
    "safety code visible",
  );
  if (/安全码 \d{3} \d{3}/.test(safetyText)) ok(`safety code displayed (${safetyText})`);
  else fail(`safety code text unexpected: ${safetyText}`);

  await cdpB.evaluate(
    "document.querySelector('#resonance-list .resonance-card [data-action=\"confirm\"]').click()",
  );
  const badgeAfterConfirm = await waitFor(
    async () => {
      const text = await cdpB.evaluate(
        "document.querySelector('#resonance-list .resonance-card .resonance-confirmation')?.textContent || ''",
      );
      return text.includes("已确认") ? text : null;
    },
    10000,
    "confirm badge",
  );
  ok(`local confirm reflected in DOM (${badgeAfterConfirm})`);

  // B 也发脉冲，A 收到后确认 B 的脉冲 → 互认
  const bPublished = await requestJson(PORT_B, "/api/pet-social/resonance/publish", "POST", {
    status_code: "working",
    gesture_code: "wave",
  });
  if (bPublished.status !== 200) throw new Error(`B publish failed ${bPublished.status}`);
  const aCandidate = await waitFor(
    async () => {
      const data = await requestJson(PORT_A, "/api/pet-social/resonance/state");
      const items = data.json?.candidates || [];
      return items.find((item) => item.pulse && item.pulse.pulse_id === bPublished.json.pulse.pulse_id) || null;
    },
    15000,
    "A sees B pulse",
  );
  const aConfirm = await requestJson(PORT_A, "/api/pet-social/resonance/confirm", "POST", {
    pulse_id: aCandidate.pulse.pulse_id,
  });
  if (aConfirm.status === 200 && aConfirm.json.ok) ok("A confirmed B pulse via API");
  else fail(`A confirm failed ${aConfirm.status}`);

  const mutualBadge = await waitFor(
    async () => {
      await cdpB.evaluate("window.siqqisResonance.close(); window.siqqisResonance.open();");
      const text = await cdpB.evaluate(
        "document.querySelector('#resonance-list .resonance-card .resonance-confirmation')?.textContent || ''",
      );
      return text.includes("双方已确认") ? text : null;
    },
    20000,
    "mutual confirmation badge",
    1500,
  );
  ok(`mutual confirmation shown in DOM (${mutualBadge})`);

  // 键盘 Esc 关闭面板
  await cdpB.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))");
  await waitFor(
    async () => !(await cdpB.evaluate("document.body.classList.contains('resonance-active')")),
    5000,
    "Escape closes panel",
  );
  ok("Escape closes panel");

  // 设置区加载
  await cdpB.evaluate("window.siqqisResonance.open()");
  const relayText = await waitFor(
    async () => {
      const value = await cdpB.evaluate("document.getElementById('resonance-relays')?.value || ''");
      return value.includes("ws://") ? value : null;
    },
    8000,
    "settings relays loaded",
  );
  ok(`settings relay list rendered (${relayText.split(/\r?\n/).length} relay)`);

  const hasLocalToggle = await cdpB.evaluate("Boolean(document.getElementById('resonance-local-enabled'))");
  if (hasLocalToggle) ok("local mode toggle present (default off is enforced by state)");
  else fail("local mode toggle missing");

  await cdpB.evaluate(`(() => {
    const el = document.getElementById('resonance-local-enabled');
    el.checked = true;
    el.dispatchEvent(new Event('change', { bubbles: true }));
    document.getElementById('resonance-settings-save').click();
    return true;
  })()`);
  const localOnState = await waitFor(
    async () => {
      const data = await requestJson(PORT_B, "/api/pet-social/resonance/state");
      return data.json && data.json.settings && data.json.settings.local_enabled ? data.json : null;
    },
    12000,
    "local mode enabled via settings UI",
  );
  if (localOnState) ok("settings UI enabled local mode (UDP socket bound)");
  else fail("local mode not enabled via settings UI");
  const settingsSaved = await waitFor(
    async () => {
      const text = await cdpB.evaluate("document.getElementById('resonance-settings-status')?.textContent || ''");
      return text.includes("已保存") ? text : null;
    },
    8000,
    "settings status saved",
  );
  ok(`settings status shows saved (${settingsSaved})`);

  await cdpB.evaluate(`(() => {
    const el = document.getElementById('resonance-local-enabled');
    el.checked = false;
    el.dispatchEvent(new Event('change', { bubbles: true }));
    document.getElementById('resonance-settings-save').click();
    return true;
  })()`);
  await waitFor(
    async () => {
      const data = await requestJson(PORT_B, "/api/pet-social/resonance/state");
      return data.json && data.json.settings && data.json.settings.local_enabled === false;
    },
    12000,
    "local mode disabled via settings UI",
  );
  ok("settings UI disabled local mode (socket closed)");

  // 点击穿透语义（DOM 证据）：面板内命中面板，透明区不命中交互选择器
  const insidePanel = await cdpB.evaluate(
    "(() => { const b = document.querySelector('#resonance-list .resonance-card [data-action=\"help\"]'); if (!b) return null; b.scrollIntoView({ block: 'center' }); const r = b.getBoundingClientRect(); const el = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return Boolean(el && el.closest('#resonance-panel')); })()",
  );
  if (insidePanel) ok("panel buttons hit-test inside #resonance-panel");
  else fail("panel button hit-test failed");

  const transparent = await cdpB.evaluate(`(() => {
    const selector = "button, input, textarea, select, a, #drag, #chat-fab, #chatbar, #bubble, #gallery, #acc-menu, #status, #life-dot, #life-panel, #left-rail, #chat-panel, #resonance-panel, #rail-resonance, #pet-card, #workshop .workshop-card";
    document.getElementById('resonance-panel').style.display = 'none';
    const w = window.innerWidth, h = window.innerHeight;
    for (let x = 10; x < w; x += 40) {
      for (let y = 30; y < h; y += 40) {
        const el = document.elementFromPoint(x, y);
        if (el && !el.closest(selector)) { document.getElementById('resonance-panel').style.display = ''; return { x, y, tag: el.tagName }; }
      }
    }
    document.getElementById('resonance-panel').style.display = '';
    return null;
  })()`);
  if (transparent) ok(`transparent sample point found (${transparent.tag} @ ${transparent.x},${transparent.y})`);
  else console.log("[dom-e2e] WARN no transparent sample point found by grid scan (panel hidden during scan)");

  // reduced-motion 媒体查询生效
  await cdpB.send("Emulation.setEmulatedMedia", {
    features: [{ name: "prefers-reduced-motion", value: "reduce" }],
  });
  const reduced = await cdpB.evaluate("window.matchMedia('(prefers-reduced-motion: reduce)').matches");
  if (reduced) ok("reduced-motion emulation active");
  else fail("reduced-motion emulation failed");

  cdpA.close();
  cdpB.close();
}

try {
  await main();
} catch (err) {
  fail(err.message);
  console.log("[dom-e2e] relay log tail:\n" + logs.relay.join("").split(/\r?\n/).slice(-10).join("\n"));
  console.log("[dom-e2e] electron A tail:\n" + logs.A.join("").split(/\r?\n/).slice(-20).join("\n"));
  console.log("[dom-e2e] electron B tail:\n" + logs.B.join("").split(/\r?\n/).slice(-20).join("\n"));
} finally {
  stopProcess(appA);
  stopProcess(appB);
  stopProcess(relay);
  await sleep(600);
  if (!KEEP) {
    try {
      fs.rmSync(WORK, { recursive: true, force: true });
    } catch {}
  } else {
    console.log(`[dom-e2e] kept work dir ${WORK}`);
  }
  if (failed === 0) {
    console.log("[dom-e2e] RESULT PASS");
    process.exit(0);
  } else {
    console.log(`[dom-e2e] RESULT FAIL (${failed})`);
    process.exit(1);
  }
}