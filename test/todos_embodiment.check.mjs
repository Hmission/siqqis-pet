// 具身桥 W3 真机门：mock dawangshan evolution/pending + accept/reject → 真启 Electron 桌宠。
// 断言：徽章/列表/两段式确认（未确认前零写入）/接受与拒绝流转/失败与不可达诚实态/关闭零请求。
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

const PENDING_ITEMS = [
  {
    suggestion_id: "360fa7e1-aaaa",
    created_at: "2026-12-23T06:01:14Z",
    source: "starmap_drift",
    metrics_snapshot: { recommendation: "复查星图对齐报告" },
    human_summary: "星图双向对齐：total_drifts=2",
    decision_level: "system",
    decision_label: "系统可自决",
  },
  {
    suggestion_id: "1c9c5390-bbbb",
    created_at: "2026-12-23T01:17:11Z",
    source: "spot_check_trace",
    metrics_snapshot: {},
    human_summary: "Spot-check：skip，置信度 high，涉及 1 个文件",
    decision_level: "king",
    decision_label: "需大王拍板",
  },
];

function startMock() {
  const state = { pending: PENDING_ITEMS.map((x) => ({ ...x })), calls: [] };
  const server = http.createServer((req, res) => {
    state.calls.push({ method: req.method, url: req.url });
    const send = (code, payload) => {
      const buf = Buffer.from(JSON.stringify(payload), "utf8");
      res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
      res.end(buf);
    };
    const url = req.url.split("?")[0];
    if (url === "/api/dawangshan/evolution/pending") {
      return send(200, { ok: true, pending_count: state.pending.length, pending: state.pending });
    }
    const m = url.match(/^\/api\/dawangshan\/evolution\/(accept|reject)\/(.+)$/);
    if (m && req.method === "POST") {
      const id = decodeURIComponent(m[2]);
      const before = state.pending.length;
      state.pending = state.pending.filter((x) => x.suggestion_id !== id);
      if (state.pending.length === before) return send(200, { ok: false, error: `未找到: ${id}` });
      return send(200, { ok: true, action: m[1], suggestion_id: id });
    }
    if (url.startsWith("/api/king/outbox")) {
      return send(200, { ok: true, view: "inbox", items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 }, config_enabled: false });
    }
    if (url === "/api/dawangshan/skyeye") {
      return send(200, { governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } }, weakest_chain: null, bridges: { healthy: 1, total: 1 }, daemon: { status: "running" }, inbox_pending: 0, hotspots: [] });
    }
    if (url === "/api/dawangshan/vitals") return send(200, { ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
    send(404, { ok: false });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, state }));
  });
}

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "pet-todos-check-"));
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
  await waitFor(() => getJson(PORT, "/api/pet/todos").then((r) => r.status === 200 && r.data).catch(() => null), 60000, "pet 启动", 500);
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
    // ── A：连通 ──
    const first = await launch({ dawangshanUrl: `http://127.0.0.1:${mock.port}` });
    const todos = (await getJson(first.PORT, "/api/pet/todos")).data;
    if (todos.ok === true && todos.state === "connected" && todos.pending_count === 2 && todos.items.length === 2 && todos.items[0].summary.includes("星图双向对齐")) {
      ok("A 连通：/api/pet/todos pending_count=2 且条目归一");
    } else bad("A /api/pet/todos 不符", JSON.stringify(todos).slice(0, 260));

    const snap = (await getJson(first.PORT, "/api/pet/embodiment")).data;
    const tcap = snap.capabilities && snap.capabilities.todos;
    if (tcap && tcap.available === true && tcap.pending_count === 2) ok("A 聚合快照 capabilities.todos.pending_count=2");
    else bad("A 快照 todos 不符", JSON.stringify(tcap));

    // ── B：写闸门 ──
    const noToken = await fetch(`http://127.0.0.1:${first.PORT}/api/pet/todos/decide`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: "360fa7e1-aaaa", action: "accept" }),
    });
    const noTokenBody = await noToken.json().catch(() => ({}));
    if (noToken.status === 403 && noTokenBody.code === "token_required") ok("B 写闸门：无令牌 POST decide 返回 403 token_required");
    else bad("B 写闸门失效", `${noToken.status} ${JSON.stringify(noTokenBody)}`);

    // ── C：渲染 + 两段式确认 ──
    const cdp = await attachCdp(first.PORT, first.DBG);
    await waitFor(
      () => cdp.evaluate(`(() => { const el = document.getElementById('rail-todos-badge'); return el && !el.hidden && el.textContent === '2'; })()`),
      15000,
      "左栏待办徽章=2",
    );
    ok("C 渲染：左栏「待办」徽章=2");

    await cdp.evaluate("document.getElementById('rail-todos').click(); true");
    await waitFor(() => cdp.evaluate("document.getElementById('todos-panel').classList.contains('open')"), 8000, "待办面板打开");
    const listInfo = await waitFor(
      () => cdp.evaluate(`(() => {
        const cards = [...document.querySelectorAll('#todos-list .todo-item')];
        return cards.length === 2 ? { count: cards.length, first: cards[0].textContent } : null;
      })()`),
      10000,
      "待办列表渲染 2 条",
    );
    if (listInfo.first.includes("星图双向对齐") && listInfo.first.includes("系统可自决") && listInfo.first.includes("复查星图对齐报告")) {
      ok("C 渲染：列表含摘要/决策级别/建议说明");
    } else bad("C 列表内容不符", listInfo.first.slice(0, 160));
    const card2 = await cdp.evaluate("(() => { const c = [...document.querySelectorAll('#todos-list .todo-item')]; return c.length > 1 ? c[1].textContent || '' : ''; })()");
    if (card2.includes("代码抽检") && card2.includes("跳过") && card2.includes("置信度高") && !/Spot-check|skip|high/.test(card2)) {
      ok("C 映射：待办摘要英文全中文化（代码抽检 / 跳过 / 置信度高）");
    } else bad("C 待办中文映射不全", card2.slice(0, 160));

    // 点「接受」→ 只出现确认条，不得发写请求
    await cdp.evaluate("document.querySelector('#todos-list .todo-item .todo-btn.is-accept').click(); true");
    const confirmInfo = await waitFor(
      () => cdp.evaluate(`(() => {
        const c = document.querySelector('#todos-list .todo-item .todo-confirm');
        return c ? c.textContent : null;
      })()`),
      6000,
      "两段式确认条出现",
    );
    const acceptBefore = mock.state.calls.filter((c) => c.url.includes("/evolution/accept/")).length;
    if (confirmInfo.includes("不会自动执行") && acceptBefore === 0) {
      ok("C 两段式：点接受仅出确认条（含「不会自动执行」），未发写请求");
    } else bad("C 两段式失效", `info=${confirmInfo.slice(0, 80)} acceptCalls=${acceptBefore}`);

    // 点确认接受
    await cdp.evaluate("document.querySelector('#todos-list .todo-item .todo-confirm .todo-btn.is-accept').click(); true");
    await waitFor(
      () => Promise.resolve(mock.state.calls.some((c) => c.url === "/api/dawangshan/evolution/accept/360fa7e1-aaaa")),
      8000,
      "mock 收到 accept",
    );
    await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const cards = document.querySelectorAll('#todos-list .todo-item');
          const b = document.getElementById('rail-todos-badge');
          return cards.length === 1 && b && !b.hidden && b.textContent === '1';
        })()`),
      10000,
      "列表与徽章刷新为 1",
    );
    ok("C 写：确认接受 → 母仓 accept 收到 → 列表 1 条 / 徽章=1");

    // 拒绝剩余一条
    await cdp.evaluate("document.querySelector('#todos-list .todo-item .todo-btn.is-reject').click(); true");
    await waitFor(
      () => cdp.evaluate("!!document.querySelector('#todos-list .todo-item .todo-confirm .todo-btn.is-reject')"),
      6000,
      "拒绝确认条出现",
    );
    const rejectBefore = mock.state.calls.filter((c) => c.url.includes("/evolution/reject/")).length;
    if (rejectBefore === 0) ok("C 两段式：点拒绝仅出确认条，未发写请求");
    else bad("C 拒绝未确认就发请求", `rejectCalls=${rejectBefore}`);
    await cdp.evaluate("document.querySelector('#todos-list .todo-item .todo-confirm .todo-btn.is-reject').click(); true");
    await waitFor(
      () => Promise.resolve(mock.state.calls.some((c) => c.url === "/api/dawangshan/evolution/reject/1c9c5390-bbbb")),
      8000,
      "mock 收到 reject",
    );
    await waitFor(
      () => cdp.evaluate(`(() => {
        const cards = document.querySelectorAll('#todos-list .todo-item');
        const b = document.getElementById('rail-todos-badge');
        const empty = document.querySelector('#todos-list .todo-empty');
        return cards.length === 0 && b && b.hidden && empty && empty.textContent.includes('暂无待决策');
      })()`),
      10000,
      "拒绝后列表空/徽章隐藏",
    );
    ok("C 写：确认拒绝 → 母仓 reject 收到 → 列表空 / 徽章隐藏");

    stopApp();

    // ── D：不可达 ──
    const deadPort = await freePort();
    const second = await launch({ dawangshanUrl: `http://127.0.0.1:${deadPort}` });
    const todos2 = (await getJson(second.PORT, "/api/pet/todos")).data;
    if (todos2.ok === false && todos2.state === "unavailable" && todos2.pending_count === null && todos2.items.length === 0) {
      ok(`D 不可达：state=unavailable、pending_count=null（reason=${todos2.reason}）`);
    } else bad("D 不可达口径不符", JSON.stringify(todos2));

    const cdp2 = await attachCdp(second.PORT, second.DBG);
    await waitFor(
      () => cdp2.evaluate(`(() => { const el = document.getElementById('rail-todos-badge'); return el && el.hidden; })()`),
      15000,
      "不可达态徽章隐藏",
    );
    await cdp2.evaluate("document.getElementById('rail-todos').click(); true");
    const empty2 = await waitFor(
      () => cdp2.evaluate(`(() => {
        const open = document.getElementById('todos-panel').classList.contains('open');
        const body = document.getElementById('todos-list');
        const text = body ? body.textContent || '' : '';
        return open && text.includes('未连上硅炁') ? text : null;
      })()`),
      8000,
      "不可达态诚实文案",
    );
    if (empty2.includes("待决策列表未知")) ok("D 渲染：面板诚实写「未连上硅炁 / 待决策列表未知」");
    else bad("D 空态文案不诚实", empty2.slice(0, 160));
    stopApp();

    // ── E：关闭态零请求 ──
    const before = mock.state.calls.length;
    const third = await launch({ dawangshanUrl: `http://127.0.0.1:${mock.port}`, embodiment: "off" });
    const todos3 = (await getJson(third.PORT, "/api/pet/todos")).data;
    if (todos3.state === "disabled" && todos3.pending_count === null) ok("E 关闭：/api/pet/todos state=disabled");
    else bad("E 关闭态不符", JSON.stringify(todos3).slice(0, 200));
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

  console.log(fail === 0 ? "[todos-embodiment] RESULT PASS" : `[todos-embodiment] RESULT FAIL (${fail})`);
  process.exit(fail === 0 ? 0 : 1);
}

main().catch((err) => {
  stopApp();
  console.error("执行异常", err);
  process.exit(1);
});
