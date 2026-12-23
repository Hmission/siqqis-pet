// 具身桥 W5 真机门：mock dawangshan 演化闭环三件套 → 真启 Electron 桌宠 → 复盘面板三态。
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
async function waitFor(fn, timeoutMs, label, intervalMs = 300) {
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

const LOOP = {
  generated_at: "2026-12-23T09:54:59Z",
  loop_health: { overall: "healthy", active_count: 9, total_stages: 9, completeness_pct: 100.0, broken_stages: [], weak_stages: [] },
};
const STATS = { total: 68, pending: 44, accepted: 24, rejected: 0, applied: 8, evaluated: 18, acceptance_rate_pct: 100.0, application_rate_pct: 33.3, evaluation_rate_pct: 75.0 };
const TIMELINE = {
  total: 15,
  events: [
    { type: "alert", timestamp: "2026-12-23T12:50:13Z", title: "告警", detail: "" },
    { type: "retrospective", timestamp: "2026-12-23T12:40:00Z", title: "系统复盘", detail: "W4 收口" },
  ],
};

function startMock() {
  const state = { calls: [], statsFail: false, timelineFail: false };
  const server = http.createServer((req, res) => {
    state.calls.push(req.url);
    const send = (code, payload) => {
      const buf = Buffer.from(JSON.stringify(payload), "utf8");
      res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
      res.end(buf);
    };
    const url = req.url.split("?")[0];
    if (url === "/api/dawangshan/evolution/loop-status") return send(200, LOOP);
    if (url === "/api/dawangshan/evolution/stats") return state.statsFail ? send(500, { ok: false }) : send(200, STATS);
    if (url === "/api/dawangshan/evolution-timeline") return state.timelineFail ? send(500, { ok: false }) : send(200, TIMELINE);
    if (url === "/api/dawangshan/evolution/pending") return send(200, { ok: true, pending_count: 0, pending: [] });
    if (url === "/api/dawangshan/mind-full") return send(200, { unfulfilled_promises: { count: 0, items: [] }, fork_awareness: { peer_count: 0, peers: [] } });
    if (url === "/api/dawangshan/session-memory") return send(200, { date: "2026-12-23", total: 0, entries: [] });
    if (url.startsWith("/api/king/outbox?")) {
      return send(200, { ok: true, view: "inbox", items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 }, config_enabled: false });
    }
    if (url === "/api/king/outbox/stream") {
      res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8" });
      res.write('data: {"event":"ping"}\n\n');
      return;
    }
    if (url === "/api/dawangshan/skyeye") {
      return send(200, { governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } }, bridges: { healthy: 1, total: 1 }, daemon: { status: "running" }, inbox_pending: 0, hotspots: [] });
    }
    if (url === "/api/dawangshan/vitals") return send(200, { ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
    send(404, { ok: false });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, state }));
  });
}

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "pet-evolution-check-"));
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

async function launch({ dawangshanUrl, embodiment = "on" }) {
  const PORT = await freePort();
  const DBG = await freePort();
  const env = {
    ...process.env,
    PET_PORT: String(PORT),
    PET_ACTIVITY_ROOT: DATA_ROOT,
    PET_EMBODIMENT: embodiment,
    PET_DAWANGSHAN_URL: dawangshanUrl,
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
  await waitFor(() => getJson(PORT, "/api/pet/evolution").then((r) => r.status === 200 && r.data).catch(() => null), 60000, "pet 启动", 500);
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
    // ── A：API ──
    const first = await launch({ dawangshanUrl: `http://127.0.0.1:${mock.port}` });
    const data = (await getJson(first.PORT, "/api/pet/evolution")).data;
    if (
      data.ok === true && data.state === "connected" &&
      data.loop && data.loop.overall === "healthy" && data.loop.active_count === 9 &&
      data.stats && data.stats.total === 68 && data.stats.pending === 44 &&
      data.events.length === 2 && data.timeline_total === 15
    ) {
      ok("A 连通：/api/pet/evolution 归一 loop/stats/timeline");
    } else bad("A /api/pet/evolution 不符", JSON.stringify(data).slice(0, 300));

    const snap = (await getJson(first.PORT, "/api/pet/embodiment")).data;
    const ecap = snap.capabilities && snap.capabilities.evolution;
    if (ecap && ecap.available === true && ecap.loop_overall === "healthy" && ecap.pending === 44 && ecap.applied === 8 && ecap.timeline_total === 15) {
      ok("A 聚合快照 capabilities.evolution 汇总正确");
    } else bad("A 聚合快照 evolution 不符", JSON.stringify(ecap));

    // ── B：渲染 ──
    const cdp = await attachCdp(first.PORT, first.DBG);
    await cdp.evaluate("document.getElementById('rail-evolution').click(); true");
    await waitFor(() => cdp.evaluate("document.getElementById('evolution-panel').classList.contains('open')"), 8000, "复盘面板打开");
    const panel = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const body = document.getElementById('evolution-body');
          if (!body) return null;
          const text = body.textContent || '';
          const blocks = [...body.querySelectorAll('.mind-block-title')].map((e) => e.textContent);
          return text.includes('healthy') && text.includes('系统复盘') ? { text, blocks } : null;
        })()`),
      10000,
      "复盘面板内容渲染",
    );
    const need = ["闭环健康", "演化统计", "近期时间线"];
    if (
      need.every((b) => panel.blocks.includes(b)) &&
      panel.text.includes("9 / 9") &&
      panel.text.includes("100%") &&
      panel.text.includes("68") &&
      panel.text.includes("44")
    ) {
      ok("B 渲染：三分块齐（healthy / 9-9 / 100% / 68 / 44 / 时间线）");
    } else bad("B 面板内容不符", JSON.stringify({ blocks: panel.blocks, sample: panel.text.slice(0, 200) }));

    // ── C：stats 字段级降级 ──
    mock.state.statsFail = true;
    await cdp.evaluate("document.getElementById('rail-evolution').click(); true");
    await waitFor(() => cdp.evaluate("!document.getElementById('evolution-panel').classList.contains('open')"), 4000, "关闭复盘面板");
    await cdp.evaluate("document.getElementById('rail-evolution').click(); true");
    const degraded = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const t = (document.getElementById('evolution-body') || {}).textContent || '';
          return t.includes('未知（http_500）') && t.includes('healthy') ? t : null;
        })()`),
      8000,
      "stats 降级文案",
    );
    if (degraded.includes("演化统计")) ok("C 降级：stats 失败 → 演化统计「未知（http_500）」，闭环健康仍正常");
    else bad("C 降级口径不符", degraded.slice(0, 160));
    mock.state.statsFail = false;

    stopApp();

    // ── D：不可达 ──
    const deadPort = await freePort();
    const second = await launch({ dawangshanUrl: `http://127.0.0.1:${deadPort}` });
    const data2 = (await getJson(second.PORT, "/api/pet/evolution")).data;
    if (data2.ok === false && data2.state === "unavailable" && data2.loop === null && data2.stats === null && data2.events.length === 0) {
      ok(`D 不可达：state=unavailable、全 null（reason=${data2.reason}）`);
    } else bad("D 不可达口径不符", JSON.stringify(data2).slice(0, 220));

    const cdp2 = await attachCdp(second.PORT, second.DBG);
    await cdp2.evaluate("document.getElementById('rail-evolution').click(); true");
    const empty2 = await waitFor(
      () =>
        cdp2.evaluate(`(() => {
          const t = (document.getElementById('evolution-body') || {}).textContent || '';
          return t.includes('未连上 dawangshan') ? t : null;
        })()`),
      8000,
      "不可达态诚实文案",
    );
    if (empty2.includes("演化复盘未知")) ok("D 渲染：面板写「未连上 dawangshan / 演化复盘未知」");
    else bad("D 空态文案不诚实", empty2.slice(0, 160));
    stopApp();

    // ── E：关闭态零请求 ──
    const before = mock.state.calls.length;
    const third = await launch({ dawangshanUrl: `http://127.0.0.1:${mock.port}`, embodiment: "off" });
    const data3 = (await getJson(third.PORT, "/api/pet/evolution")).data;
    if (data3.state === "disabled" && data3.loop === null) ok("E 关闭：/api/pet/evolution state=disabled");
    else bad("E 关闭态不符", JSON.stringify(data3).slice(0, 200));
    await sleep(400);
    if (mock.state.calls.length === before) ok("E 关闭：零上游请求");
    else bad("E 关闭态仍发请求", `delta=${mock.state.calls.length - before}`);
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

  console.log(fail === 0 ? "[evolution-embodiment] RESULT PASS" : `[evolution-embodiment] RESULT FAIL (${fail})`);
  process.exit(fail === 0 ? 0 : 1);
}

main().catch((err) => {
  stopApp();
  console.error("执行异常", err);
  process.exit(1);
});
