// 具身桥 W1 真机门：mock siqqis 收件箱端点 → 真启 Electron 桌宠 → 读写/渲染/负对照。
//
// 断言：
//   A 连通：/api/pet/embodiment connected + counts 透传；/api/pet/inbox 透传条目
//   B 写闸门：无令牌 POST → 403 token_required
//   C 渲染：左栏「邮件」徽章显示未读；点开面板列 2 条；点条目读信；点「已读回信」→ mock 收到 ack、列表与徽章刷新
//   D 不可达：state=unavailable，counts=null（不报 0）；页面显示「未连接 siqqis」，徽章隐藏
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

// ── mock siqqis（口径与 siqqis_core outbox_body 路由一致） ──
function startMock() {
  const state = {
    items: [
      { id: "m1", source: "digest_scheduler", title: "奴家有话说", body: "**第一封** 正文", created_at: "2026-12-23T10:00:00Z", read_at: null, priority: "normal", action_url: "" },
      { id: "m2", source: "patrol", title: "链路健康巡检异常", body: "第二封 正文", created_at: "2026-12-23T09:00:00Z", read_at: null, priority: "important", action_url: "" },
    ],
    archived: [],
    calls: [],
    sseClients: 0,
  };
  const counts = () => ({ raw_unread: state.items.length, visible_unread: state.items.length, archived_unread: 0 });
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (c) => (body += c));
    req.on("end", () => {
      let parsed = null;
      try {
        parsed = body ? JSON.parse(body) : null;
      } catch {}
      state.calls.push({ method: req.method, url: req.url, body: parsed });
      const send = (code, payload) => {
        const buf = Buffer.from(JSON.stringify(payload), "utf8");
        res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
        res.end(buf);
      };
      const u = new URL(req.url, "http://127.0.0.1");
      if (req.method === "GET" && u.pathname === "/api/siqqis/outbox") {
        const view = u.searchParams.get("view") || "inbox";
        const items = view === "archived" ? state.archived : state.items;
        return send(200, { ok: true, view, items, counts: counts(), policy_version: "0.2:mock", config_enabled: false, config_error: "", source: "mock/outbox_to_user.json" });
      }
      if (req.method === "GET" && u.pathname === "/api/siqqis/outbox/stream") {
        state.sseClients += 1;
        res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-cache" });
        res.write('data: {"event":"ping"}\n\n');
        return;
      }
      if (req.method === "POST" && u.pathname === "/api/siqqis/outbox/ack-batch") {
        const ids = new Set((parsed && parsed.ids) || []);
        const before = state.items.length;
        state.items = state.items.filter((it) => !ids.has(it.id));
        return send(200, { ok: true, count: before - state.items.length });
      }
      if (req.method === "POST" && u.pathname === "/api/siqqis/outbox/ack-all") {
        const count = state.items.length;
        state.items = [];
        return send(200, { ok: true, count });
      }
      if (req.method === "POST" && u.pathname === "/api/siqqis/outbox/restore-batch") {
        return send(200, { ok: true, restored: (parsed && parsed.action_ids) || [] });
      }
      send(404, { ok: false });
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, state }));
  });
}

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "pet-inbox-check-"));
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

async function launch({ siqqisUrl }) {
  const PORT = await freePort();
  const DBG = await freePort();
  const USER_DATA = path.join(WORK, `user-data-${PORT}`);
  const env = {
    ...process.env,
    SIQQIS_PET_PORT: String(PORT),
    SIQQIS_ACTIVITY_ROOT: DATA_ROOT,
    SIQQIS_CORE_AUTOSTART: "off",
    PET_EMBODIMENT: "on",
    SIQQIS_CORE_URL: siqqisUrl,
    PET_EMBODIMENT_TIMEOUT_MS: "1200",
    PET_WORKSHOP_LOCAL_CONFIG: path.join(WORK, "missing-workshop.local.json"),
  };
  delete env.ELECTRON_RUN_AS_NODE;
  const app = spawn(
    electronExe(),
    [".", `--user-data-dir=${USER_DATA}`, "--disable-gpu", `--remote-debugging-port=${DBG}`],
    { cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"], windowsHide: true },
  );
  const logs = [];
  app.stdout.on("data", (c) => logs.push(c.toString()));
  app.stderr.on("data", (c) => logs.push(c.toString()));
  current = { app, cdp: null, logs };
  await waitFor(() => getJson(PORT, "/api/pet/embodiment").then((r) => r.status === 200 && r.data).catch(() => null), 60000, "pet 启动", 500);
  return { PORT, DBG, env };
}

async function attachCdp(PORT, DBG) {
  const targets = await waitFor(
    async () => {
      const res = await fetch(`http://127.0.0.1:${DBG}/json/list`, { cache: "no-store" });
      const list = await res.json();
      return list.find((t) => t.type === "page" && String(t.url).includes(`127.0.0.1:${PORT}`)) || null;
    },
    30000,
    "渲染页 target",
    400,
  );
  const cdp = new CDP(targets.webSocketDebuggerUrl);
  await cdp.ready;
  current.cdp = cdp;
  await waitFor(() => cdp.evaluate("typeof window.siqqisPet === 'object' && window.siqqisPet !== null"), 30000, "页面初始化");
  return cdp;
}

async function main() {
  const mock = await startMock();
  try {
    // ── A/B/C：连通态 ──
    const { PORT, DBG } = await launch({ siqqisUrl: `http://127.0.0.1:${mock.port}` });

    const snap = (await getJson(PORT, "/api/pet/embodiment")).data;
    if (snap.state === "connected" && snap.capabilities && snap.capabilities.inbox && snap.capabilities.inbox.counts && snap.capabilities.inbox.counts.raw_unread === 2) {
      ok("A 连通：/api/pet/embodiment connected，counts 透传 raw_unread=2");
    } else bad("A 连通快照不符", JSON.stringify(snap));

    const inbox = (await getJson(PORT, "/api/pet/inbox?view=inbox")).data;
    if (inbox.ok === true && Array.isArray(inbox.items) && inbox.items.length === 2 && inbox.state === "connected") {
      ok("A 连通：/api/pet/inbox 返回 2 条");
    } else bad("/api/pet/inbox 返回异常", JSON.stringify(inbox).slice(0, 200));

    const noToken = await fetch(`http://127.0.0.1:${PORT}/api/pet/inbox/ack-batch`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: ["m1"] }),
    });
    const noTokenBody = await noToken.json().catch(() => ({}));
    if (noToken.status === 403 && noTokenBody.code === "token_required") ok("B 写闸门：无令牌 POST 返回 403 token_required");
    else bad("B 写闸门失效", `${noToken.status} ${JSON.stringify(noTokenBody)}`);

    const unknown = await getJson(PORT, "/api/definitely-missing");
    if (unknown.status === 404 && unknown.data.code === "endpoint_not_found") ok("A 路由顺序：未知 /api/* 仍 404（catch-all 未被破坏）");
    else bad("catch-all 异常", JSON.stringify(unknown));

    const cdp = await attachCdp(PORT, DBG);

    await waitFor(
      () => cdp.evaluate(`(() => { const b = document.getElementById('rail-inbox-badge'); return b && !b.hidden && b.textContent === '2'; })()`),
      15000,
      "左栏邮件徽章显示 2",
    );
    ok("C 渲染：左栏「邮件」徽章显示 2");

    await cdp.evaluate("document.getElementById('rail-inbox').click(); true");
    await waitFor(() => cdp.evaluate("document.getElementById('inbox-panel').classList.contains('open')"), 8000, "收件箱面板打开");
    const listInfo = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const rows = [...document.querySelectorAll('#inbox-list .inbox-item')];
          return rows.length === 2 ? { count: rows.length, first: rows[0].querySelector('.inbox-item-title').textContent, counts: document.getElementById('inbox-counts').textContent } : null;
        })()`),
      10000,
      "邮件列表渲染 2 条",
    );
    if (listInfo.count === 2 && listInfo.counts.includes("总未读 2")) ok("C 渲染：面板列出 2 条并显示三项计数");
    else bad("C 列表面板不符", JSON.stringify(listInfo));

    await cdp.evaluate("document.querySelector('#inbox-list .inbox-item').click(); true");
    await waitFor(() => cdp.evaluate("!document.getElementById('inbox-detail').hidden"), 8000, "读信详情打开");
    const letter = await cdp.evaluate(`(() => ({
      title: document.getElementById('inbox-letter-title').textContent,
      body: document.getElementById('inbox-letter-body').textContent,
      ackHidden: document.getElementById('inbox-letter-ack').hidden,
    }))()`);
    if (letter.title === "奴家有话说" && letter.body.includes("第一封") && letter.ackHidden === false) {
      ok("C 渲染：点开信件显示标题/正文与「已读回信」");
    } else bad("C 读信详情不符", JSON.stringify(letter));

    await cdp.evaluate("document.getElementById('inbox-letter-ack').click(); true");
    await waitFor(() => Promise.resolve(mock.state.items.length === 1), 8000, "mock 收到 ack-batch");
    const ackCall = mock.state.calls.find((c) => c.url === "/api/siqqis/outbox/ack-batch");
    if (ackCall && ackCall.body && Array.isArray(ackCall.body.ids) && ackCall.body.ids.includes("m1")) {
      ok("C 写：已读回信 → 母仓 ack-batch 收到 m1");
    } else bad("C 写未转发", JSON.stringify(ackCall));

    await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const rows = document.querySelectorAll('#inbox-list .inbox-item');
          const b = document.getElementById('rail-inbox-badge');
          return document.getElementById('inbox-detail').hidden && rows.length === 1 && b && b.textContent === '1';
        })()`),
      10000,
      "列表与徽章刷新为 1",
    );
    ok("C 刷新：已读后返回列表剩 1 条、徽章=1");

    if (mock.state.sseClients >= 1) ok("C 推送：已订阅母仓 /api/siqqis/outbox/stream");
    else bad("C 推送未订阅", `sseClients=${mock.state.sseClients}`);

    stopApp();

    // ── D：上游不可达 → 诚实 unavailable，不报 0 ──
    const deadPort = await freePort();
    const second = await launch({ siqqisUrl: `http://127.0.0.1:${deadPort}` });
    const snap2 = (await getJson(second.PORT, "/api/pet/embodiment")).data;
    const inboxCap = snap2.capabilities && snap2.capabilities.inbox;
    if (snap2.state === "unavailable" && inboxCap && inboxCap.available === false && inboxCap.counts === null) {
      ok(`D 不可达：state=unavailable，counts=null（reason=${snap2.reason}）`);
    } else bad("D 不可达三态不符", JSON.stringify(snap2));

    const inbox2 = (await getJson(second.PORT, "/api/pet/inbox?view=inbox")).data;
    if (inbox2.ok === false && inbox2.state === "unavailable" && inbox2.counts === null && Array.isArray(inbox2.items) && inbox2.items.length === 0) {
      ok("D 不可达：/api/pet/inbox 不返回合成 0，items=[]");
    } else bad("D /api/pet/inbox 不可达口径不符", JSON.stringify(inbox2));

    const cdp2 = await attachCdp(second.PORT, second.DBG);
    await waitFor(
      () =>
        cdp2.evaluate(`(() => {
          const chip = document.getElementById('inbox-state-chip');
          const b = document.getElementById('rail-inbox-badge');
          return chip && chip.textContent.includes('未连接') && b && b.hidden;
        })()`),
      15000,
      "页面显示未连接且徽章隐藏",
    );
    await cdp2.evaluate("document.getElementById('rail-inbox').click(); true");
    await waitFor(() => cdp2.evaluate("document.getElementById('inbox-panel').classList.contains('open')"), 8000, "不可达态面板打开");
    const emptyText = await waitFor(
      () =>
        cdp2.evaluate(`(() => {
          const empty = document.querySelector('#inbox-list .inbox-empty');
          return empty && empty.textContent.includes('未连上硅炁') ? { empty: empty.textContent, counts: document.getElementById('inbox-counts').textContent } : null;
        })()`),
      8000,
      "不可达态空列表提示",
    );
    if (emptyText.counts.includes("计数未知")) ok("D 渲染：面板诚实写「未连上硅炁 / 计数未知」");
    else bad("D 渲染口径不符", JSON.stringify(emptyText));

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

  console.log(fail === 0 ? "[inbox-embodiment] RESULT PASS" : `[inbox-embodiment] RESULT FAIL (${fail})`);
  process.exit(fail === 0 ? 0 : 1);
}

main().catch((err) => {
  stopApp();
  console.error("执行异常", err);
  process.exit(1);
});
