// 具身桥 W2（收口版）真机门：态势大面板已撤下 → 只留状态胶囊一句话（治理分/失败数/心跳）。
// 断言：/api/pet/embodiment 汇总仍可用；/api/pet/situation 已退役 404；无 rail-situation/面板 DOM；
// 胶囊文本正确；不可达/关闭态胶囊隐藏、关闭零请求。
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

let fail = 0;
const ok = (m) => console.log(`PASS ${m}`);
const bad = (m, d) => {
  console.log(`FAIL ${m}${d ? " — " + d : ""}`);
  fail++;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function electronExe() {
  if (process.platform === "win32") return path.join(ROOT, "node_modules", "electron", "dist", "electron.exe");
  return path.join(ROOT, "node_modules", ".bin", "electron");
}
function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}
async function waitFor(fn, timeoutMs, label, intervalMs = 250) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    try {
      const v = await fn();
      if (v) return v;
      last = "falsy";
    } catch (err) {
      last = err.message;
    }
    await sleep(intervalMs);
  }
  throw new Error(`${label} 超时（${timeoutMs}ms，最后：${last}）`);
}
async function getJson(port, urlPath) {
  const res = await fetch(`http://127.0.0.1:${port}${urlPath}`, { cache: "no-store" });
  return { status: res.status, data: await res.json() };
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
      if (msg.error) entry.reject(new Error(msg.error.message || "cdp error"));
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
    if (result && result.exceptionDetails) throw new Error(result.exceptionDetails.text || "evaluate exception");
    return result && result.result ? result.result.value : undefined;
  }
  close() {
    try {
      this.ws.close();
    } catch {}
  }
}

function startMock() {
  const state = { calls: [] };
  const server = http.createServer((req, res) => {
    state.calls.push(req.url);
    const send = (code, payload) => {
      const buf = Buffer.from(JSON.stringify(payload), "utf8");
      res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
      res.end(buf);
    };
    const url = req.url.split("?")[0];
    if (url === "/api/siqqis/skyeye") {
      return send(200, {
        governance: { score: 93, passed: 45, failed: 2, total: 55 },
        nine_chains: { intelligence: { score: 98, blind: false }, business: { score: 65, blind: false } },
        weakest_chain: "business",
        bridges: { healthy: 5, total: 6 },
        daemon: { status: "running" },
        inbox_pending: 6,
        hotspots: [{ type: "weakest_chain", chain: "business", score: 65 }],
      });
    }
    if (url === "/api/siqqis/vitals") {
      return send(200, { ecg: { bpm: 65, rhythm: "normal", source_age_sec: 27 }, eeg: { dominant: "alpha" }, ultrasound: { alerts_count: 0 }, freshness: { freshness_tier: "fresh" } });
    }
    if (url.startsWith("/api/siqqis/outbox?")) {
      return send(200, { ok: true, view: "inbox", items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 }, config_enabled: false });
    }
    if (url === "/api/siqqis/outbox/stream") {
      res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8" });
      res.write('data: {"event":"ping"}\n\n');
      return;
    }
    if (url === "/api/siqqis/evolution/pending") return send(200, { ok: true, pending_count: 0, pending: [] });
    if (url === "/api/siqqis/observation") return send(200, { channels: [] });
    if (url === "/api/siqqis/firewall/situation") {
      return send(200, { schema: "siqqis_core.firewall.situation.v1", verdict: "unknown", summary_cn: "攻性防壁 · 未知", posture_level: "off", layers_on: 0, layers_total: 8, live_on: 0, stranger_attempts: { honey_triggered_24h: 0, data_quality: "ok" }, emergency_state: { kill_signal_active: false, env_master_off: false }, control: { available: false, reason: "admin_token_not_configured" }, external_edge: { status: "unknown" } });
    }
    send(404, { ok: true, endpoint: "not_found" });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, state }));
  });
}

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "pet-situation-check-"));
const DATA_ROOT = path.join(WORK, "activity-root");
fs.mkdirSync(DATA_ROOT, { recursive: true });
let current = null;

function stopApp() {
  if (!current) return;
  if (current.cdp) current.cdp.close();
  if (current.app && !current.app.killed) {
    if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(current.app.pid), "/T", "/F"], { stdio: "ignore" });
    else current.app.kill("SIGTERM");
  }
  current = null;
}

async function launch({ siqqisUrl, embodiment = "on" }) {
  const PORT = await freePort();
  const DBG = await freePort();
  const env = {
    ...process.env,
    SIQQIS_PET_PORT: String(PORT),
    SIQQIS_ACTIVITY_ROOT: DATA_ROOT,
    SIQQIS_CORE_AUTOSTART: "off",
    PET_EMBODIMENT: embodiment,
    SIQQIS_CORE_URL: siqqisUrl,
    PET_EMBODIMENT_TIMEOUT_MS: "1200",
    PET_WORKSHOP_LOCAL_CONFIG: path.join(WORK, "missing-workshop.local.json"),
  };
  delete env.ELECTRON_RUN_AS_NODE;
  const app = spawn(
    electronExe(),
    [".", `--user-data-dir=${path.join(WORK, `ud-${PORT}`)}`, "--disable-gpu", `--remote-debugging-port=${DBG}`],
    { cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"], windowsHide: true },
  );
  const logs = [];
  app.stdout.on("data", (c) => logs.push(c.toString()));
  app.stderr.on("data", (c) => logs.push(c.toString()));
  current = { app, cdp: null, logs };
  await waitFor(() => getJson(PORT, "/api/pet/embodiment").then((r) => r.status === 200 && r.data).catch(() => null), 60000, "pet 启动", 500);
  return { PORT, DBG };
}

async function attachCdp(PORT, DBG) {
  const target = await waitFor(
    async () => {
      const res = await fetch(`http://127.0.0.1:${DBG}/json/list`, { cache: "no-store" });
      const list = await res.json();
      return list.find((t) => t.type === "page" && String(t.url).includes(`127.0.0.1:${PORT}`)) || null;
    },
    30000,
    "渲染页 target",
    400,
  );
  const cdp = new CDP(target.webSocketDebuggerUrl);
  await cdp.ready;
  current.cdp = cdp;
  await waitFor(() => cdp.evaluate("typeof window.siqqisPet === 'object' && window.siqqisPet !== null"), 30000, "页面初始化");
  return cdp;
}

async function main() {
  const mock = await startMock();
  try {
    const first = await launch({ siqqisUrl: `http://127.0.0.1:${mock.port}` });

    // ── A：快照汇总仍在；/api/pet/situation 路由已退役 ──
    const snap = (await getJson(first.PORT, "/api/pet/embodiment")).data;
    const sit = snap.capabilities && snap.capabilities.situation;
    if (snap.state === "connected" && sit && sit.available === true && sit.governance && sit.governance.score === 93 && sit.governance.failed === 2 && sit.vitals_bpm === 65) {
      ok("A 聚合快照 capabilities.situation 摘要可用（治理 93 / 失败 2 / 心跳 65）");
    } else bad("A 快照 situation 摘要不符", JSON.stringify(sit));

    const retired = await getJson(first.PORT, "/api/pet/situation");
    if (retired.status === 404 && retired.data.code === "endpoint_not_found") ok("A 收口：/api/pet/situation 已退役 404");
    else bad("A /api/pet/situation 未退役", `${retired.status} ${JSON.stringify(retired.data)}`);

    // ── B：DOM 收口 + 状态胶囊 ──
    const cdp = await attachCdp(first.PORT, first.DBG);
    const dom = await cdp.evaluate(`(() => ({
      rail: !!document.getElementById('rail-situation'),
      panel: !!document.getElementById('situation-panel'),
      capsuleExists: !!document.getElementById('dw-capsule'),
    }))()`);
    if (!dom.rail && !dom.panel && dom.capsuleExists) ok("B 收口：态势 rail 与面板 DOM 已移除，胶囊存在于 DOM");
    else bad("B 态势收口 DOM 不符", JSON.stringify(dom));

    const capText = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const el = document.getElementById('dw-capsule');
          if (!el || el.hidden) return null;
          const t = el.textContent || '';
          return t.includes('硅炁') && t.includes('有 2 项需关注') ? t : null;
        })()`),
      15000,
      "状态胶囊显示",
    );
    if (capText.includes("有 2 项需关注") && capText.includes("心跳 65 次/分")) {
      ok(`B 胶囊：${capText}`);
    } else bad("B 胶囊文案不全", capText);

    const capPos = await cdp.evaluate(`(() => {
      const r = document.getElementById('dw-capsule').getBoundingClientRect();
      return { cx: r.left + r.width / 2, top: r.top, vw: window.innerWidth };
    })()`);
    if (Math.abs(capPos.cx - capPos.vw / 2) <= 2 && capPos.top >= 18 && capPos.top <= 40) {
      ok(`B 胶囊位置：顶部居中（top=${Math.round(capPos.top)}，水平偏移=${Math.round(capPos.cx - capPos.vw / 2)}px）`);
    } else bad("B 胶囊位置不符（应顶部居中）", JSON.stringify(capPos));

    stopApp();

    // ── C：不可达 → 胶囊隐藏 ──
    const deadPort = await freePort();
    const second = await launch({ siqqisUrl: `http://127.0.0.1:${deadPort}` });
    const cdp2 = await attachCdp(second.PORT, second.DBG);
    await waitFor(() => cdp2.evaluate(`(() => { const el = document.getElementById('dw-capsule'); return el && el.hidden; })()`), 12000, "不可达胶囊隐藏");
    ok("C 不可达：状态胶囊隐藏");
    stopApp();

    // ── D：关闭态零请求 ──
    const before = mock.state.calls.length;
    const third = await launch({ siqqisUrl: `http://127.0.0.1:${mock.port}`, embodiment: "off" });
    const cdp3 = await attachCdp(third.PORT, third.DBG);
    await waitFor(() => cdp3.evaluate(`(() => { const el = document.getElementById('dw-capsule'); return el && el.hidden; })()`), 8000, "关闭态胶囊隐藏");
    await sleep(400);
    if (mock.state.calls.length === before) ok("D 关闭：胶囊隐藏且零上游请求");
    else bad("D 关闭态仍发请求", `delta=${mock.state.calls.length - before}`);
    stopApp();
  } finally {
    stopApp();
    try {
      mock.server.close();
    } catch {}
    try {
      fs.rmSync(WORK, { recursive: true, force: true });
    } catch {}
  }

  console.log(fail === 0 ? "[situation-embodiment] RESULT PASS" : `[situation-embodiment] RESULT FAIL (${fail})`);
  process.exit(fail === 0 ? 0 : 1);
}

main().catch((err) => {
  stopApp();
  console.error("执行异常", err);
  process.exit(1);
});
