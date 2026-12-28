// 具身桥 W6 真机门：mock siqqis chat/stream（SSE）→ 真启 Electron 桌宠 → 对话面板/写闸门/历史/失败/关闭态。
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
async function clickSessionMenuAction(cdp, title, actionText) {
  return cdp.evaluate(`(() => {
    const find = () => [...document.querySelectorAll('#chat-session-list .chat-session-item')]
      .find((x) => (x.textContent || '').includes(${JSON.stringify(title)}));
    let it = find();
    if (!it) return false;
    if (it.querySelector('.chat-session-menu')) {
      const open = it.querySelector('.chat-session-more');
      if (open) open.click();
      it = find();
    }
    const more = it && it.querySelector('.chat-session-more');
    if (!more) return false;
    more.click();
    it = find();
    const btn = it && [...it.querySelectorAll('.chat-session-menu button')]
      .find((b) => (b.textContent || '').trim() === ${JSON.stringify(actionText)});
    if (!btn) {
      const m = it && it.querySelector('.chat-session-more');
      if (m) m.click();
      return false;
    }
    btn.click();
    return true;
  })()`);
}
async function clickOpenMenuButton(cdp, title, text) {
  return cdp.evaluate(`(() => {
    const it = [...document.querySelectorAll('#chat-session-list .chat-session-item')]
      .find((x) => (x.textContent || '').includes(${JSON.stringify(title)}));
    const btn = it && [...it.querySelectorAll('.chat-session-menu button')]
      .find((b) => (b.textContent || '').includes(${JSON.stringify(text)}));
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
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
  const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  const state = {
    calls: [], chatCalls: [], chatMode: "normal", deleted: [], purged: [], stopped: [], memoryAdds: [], approvalDecides: [],
    sessions: [{
      id: "sess-history-1", title: "历史巡检", status: "active", pinned: false,
      message_count: 2, updated_at: nowIso(), mode: "assistant", permission: "standard",
      summary: "历史会话摘要：检查过系统与治理状态。",
    }, {
      id: "sess-page-1", title: "长对话分页", status: "active", pinned: false,
      message_count: 35, updated_at: nowIso(), mode: "assistant", permission: "standard",
      summary: "长对话摘要",
    }],
    messages: {
      "sess-history-1": [
        { id: 1, role: "user", content: "之前的问题", created_at: nowIso() },
        { id: 2, role: "assistant", content: "历史回答", created_at: nowIso() },
      ],
      "sess-page-1": Array.from({ length: 35 }, (_, i) => ({
        id: i + 1, role: i % 2 === 0 ? "user" : "assistant",
        content: "分页消息 " + (i + 1), created_at: nowIso(),
      })),
    },
    todos: [
      { id: "todo-1", text: "查看治理告警", status: "pending" },
      { id: "todo-2", text: "检查防壁", status: "done" },
    ],
    runs: {
      "sess-history-1": [{
        id: "run-1", created_at: nowIso(), status: "completed", iterations: 2, tool_calls: 1,
        steps: [
          { seq: 1, kind: "reasoning", result_text: "先看状态" },
          { seq: 2, kind: "tool_call", tool: "system_status", result_text: "ok" },
        ],
      }],
    },
  };
  let nextId = 0;
  function ensureSession(sid, title) {
    let s = state.sessions.find((x) => x.id === sid);
    if (!s) {
      s = {
        id: sid, title: title || "新对话", status: "active", pinned: false,
        message_count: 2, updated_at: nowIso(), mode: "assistant", permission: "standard",
        summary: "",
      };
      state.sessions.push(s);
    }
    return s;
  }
  function sessionDetail(sid) {
    const sess = state.sessions.find((x) => x.id === sid);
    if (!sess) return null;
    return {
      ok: true, schema: "siqqis.chat.session.v1", session: sess,
      todos: state.todos, usage: { runs: 1, iterations: 2, tool_calls: 1, approvals: 0, duration_ms: 1200,
        input_tokens: 100, output_tokens: 20, cache_tokens: 12, total_tokens: 120, estimated: false },
      pending_approval: null, latest_run: null,
      events: [{ event: "created", payload: {}, created_at: nowIso() },
        { event: "permission_changed", payload: { from: "standard", to: "readonly" }, created_at: nowIso() }],
      checkpoints: [], context: { tokens: 120, budget: 32000, percent: 1.0, message_count: sess.message_count || 0 },
    };
  }
  const server = http.createServer((req, res) => {
    state.calls.push(req.url);
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", () => {
      const send = (code, payload) => {
        const buf = Buffer.from(JSON.stringify(payload), "utf8");
        res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
        res.end(buf);
      };
      const url = req.url.split("?")[0];
      const query = new URL(req.url, "http://127.0.0.1").searchParams;
      let body = null;
      try { body = raw ? JSON.parse(raw) : {}; } catch {}
      // ── 轻量 ReAct 工作台会话 API ──
      if (url === "/api/siqqis/chat/sessions" && req.method === "GET") {
        const status = query.get("status") || "";
        const q = (query.get("q") || "").toLowerCase();
        let list = state.sessions.filter((x) => !status || x.status === status);
        if (q) list = list.filter((x) => String(x.title || "").toLowerCase().includes(q));
        return send(200, { ok: true, sessions: list, total: list.length,
          usage: { sessions: list.length, runs: 1, total_tokens: 120, cache_tokens: 12 } });
      }
      if (url === "/api/siqqis/chat/sessions" && req.method === "POST") {
        const sid = "sess-new-" + (++nextId);
        const sess = ensureSession(sid, (body && body.title) || "新对话");
        if (body && body.mode) sess.mode = body.mode;
        if (body && body.permission) sess.permission = body.permission;
        return send(200, { ok: true, session: sess });
      }
      const sm = url.match(/^\/api\/siqqis\/chat\/sessions\/([A-Za-z0-9_.:-]{1,80})(?:\/(messages|runs|todos|compact|close|stop))?$/);
      if (sm) {
        const sid = sm[1], sub = sm[2] || "";
        const sess = state.sessions.find((x) => x.id === sid);
        if (!sess) return send(404, { ok: false, error: "session_not_found" });
        if (!sub && req.method === "GET") return send(200, sessionDetail(sid));
        if (!sub && req.method === "PATCH") {
          if (body && typeof body.title === "string" && body.title.trim()) sess.title = body.title.trim();
          if (body && typeof body.pinned === "boolean") sess.pinned = body.pinned;
          if (body && (body.status === "active" || body.status === "archived")) sess.status = body.status;
          if (body && body.mode) sess.mode = body.mode;
          if (body && body.permission) sess.permission = body.permission;
          sess.updated_at = nowIso();
          return send(200, sessionDetail(sid));
        }
        if (!sub && req.method === "DELETE") {
          state.deleted.push(sid);
          if (query.get("purge") === "true") state.purged.push(sid);
          state.sessions = state.sessions.filter((x) => x.id !== sid);
          return send(200, { ok: true, session_id: sid, purged: query.get("purge") === "true" });
        }
        if (sub === "messages" && req.method === "GET") {
          const all = state.messages[sid] || [];
          const limit = Math.max(1, Math.min(100, Number(query.get("limit")) || 50));
          const beforeId = query.get("before_id") ? Number(query.get("before_id")) : null;
          let end = beforeId != null ? all.findIndex((m) => m.id >= beforeId) : all.length;
          if (end < 0) end = all.length;
          const start = Math.max(0, end - limit);
          const page = all.slice(start, end);
          return send(200, { ok: true, session_id: sid, messages: page, count: page.length, total: all.length,
            has_more: start > 0, oldest_id: page.length ? page[0].id : null,
            newest_id: page.length ? page[page.length - 1].id : null });
        }
        if (sub === "runs" && req.method === "GET") {
          return send(200, { ok: true, session_id: sid, runs: state.runs[sid] || [], approvals: [],
            usage: sessionDetail(sid).usage });
        }
        if (sub === "todos" && req.method === "GET") return send(200, { ok: true, session_id: sid, todos: state.todos });
        if (sub === "todos" && req.method === "PATCH") {
          if (body && body.id) {
            const t = state.todos.find((x) => x.id === body.id);
            if (t && body.status) t.status = body.status;
          } else if (body && Array.isArray(body.items)) {
            state.todos = body.items.map((it, i) => ({ id: "todo-" + (i + 1), text: it.text || "", status: it.status || "pending" }));
          }
          return send(200, { ok: true, session_id: sid, todos: state.todos });
        }
        if (sub === "compact" && req.method === "POST") {
          return send(200, { ok: true, compacted: true, session_id: sid, summary: "整理后的较早对话摘要",
            tokens_before: 120, tokens_after: 60, checkpoint_id: "ckpt-1", kept_messages: 2, source: "local_extract" });
        }
        if (sub === "close" && req.method === "POST") {
          return send(200, { ok: true, session_id: sid, handoff: Boolean(body && body.handoff),
            summary: "会话收口摘要：检查系统与治理状态。",
            memory_candidates: [{ text: "记住：我偏好精简回答", scope: "user", source_message_id: 1,
              reason: "user_explicit_or_preference_cue" }], checkpoint_id: "ckpt-2" });
        }
        if (sub === "stop" && req.method === "POST") {
          state.stopped.push(sid);
          return send(200, { ok: true, session_id: sid, stopped: 1, runs: [{ id: "run-1", status: "interrupted" }] });
        }
      }
      const am = url.match(/^\/api\/siqqis\/chat\/approvals\/([A-Za-z0-9_.:-]{1,80})\/decide$/);
      if (am && req.method === "POST") {
        const decision = String((body && body.decision) || "");
        state.approvalDecides.push({ id: am[1], decision });
        const rejected = decision === "reject";
        return send(200, { ok: true, schema: "siqqis.chat.approval_decision.v1",
          approval: { id: am[1], status: rejected ? "rejected" : "executed", decision: rejected ? "reject" : "approve" },
          executed: !rejected, result: rejected ? null : { ok: true },
          response: rejected ? "已取消：开启并部署常规防护。" : "已执行：开启并部署常规防护。" });
      }
      if (url === "/api/siqqis/memory/add" && req.method === "POST") {
        state.memoryAdds.push(body || {});
        return send(200, { ok: true, entry: { id: "mem-" + state.memoryAdds.length, content: (body && body.content) || "" } });
      }
      if (req.method === "POST" && url === "/api/siqqis/chat/stream") {
        let body = null;
        try {
          body = JSON.parse(raw || "{}");
        } catch {}
        state.chatCalls.push(body);
        const metaSid = state.chatMode === "tools" ? "sess-tools-1" : (state.chatMode === "confirm" ? "sess-confirm-1" : "sess-mock-1");
        ensureSession(metaSid, String((body && body.message) || "对话").slice(0, 20));
        res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-cache" });
        const emit = (obj) => res.write(`data: ${JSON.stringify(obj)}\n\n`);
        if (state.chatMode === "error") {
          emit({ type: "error", message: "模型不可用" });
          res.end();
          return;
        }
        if (state.chatMode === "not_configured") {
          emit({ type: "error", message: "model_not_configured: 在桌宠「对话 → 模型设置」填写 API Key / 模型 / 接口地址，或设置 SIQQIS_MODEL_ENDPOINT / SIQQIS_MODEL_NAME" });
          res.end();
          return;
        }
        if (state.chatMode === "tools") {
          emit({ type: "meta", session_id: "sess-tools-1", model: "mock-model" });
          emit({ type: "tool_call", tool: "system_status", args: {} });
          emit({ type: "tool_result", tool: "system_status", ok: true, result: "{}" });
          emit({ type: "set", kind: "response", content: "系统状态正常" });
          emit({ type: "done", session_id: "sess-tools-1", model: "mock-model", response: "系统状态正常", tool_calls: 1, iterations: 1, tool_fire: true });
          res.end();
          return;
        }
        if (state.chatMode === "confirm") {
          emit({ type: "meta", session_id: "sess-confirm-1", model: "mock-model" });
          emit({ type: "tool_call", tool: "firewall_action", args: { action: "deploy" }, pending: true });
          emit({ type: "approval", approval_id: "appr-1", tool: "firewall_action", summary: "开启并部署常规防护", risk: "medium", expires_at: new Date(Date.now() + 300000).toISOString() });
          emit({ type: "set", kind: "response", content: "即将执行：开启并部署常规防护。请确认。" });
          emit({ type: "done", session_id: "sess-confirm-1", model: "mock-model", response: "即将执行：开启并部署常规防护。请确认。", phase: "recon", needs_confirmation: true, approval_id: "appr-1", tool_calls: 1, iterations: 1 });
          res.end();
          return;
        }
        if (state.chatMode === "slow") {
          ensureSession("sess-slow-1", "慢任务");
          emit({ type: "meta", session_id: "sess-slow-1", model: "mock-model" });
          emit({ type: "tool_call", tool: "system_status", args: {} });
          const timer = setTimeout(() => {
            if (!res.writableEnded) {
              emit({ type: "done", session_id: "sess-slow-1", model: "mock-model", response: "慢慢来" });
              res.end();
            }
          }, 5000);
          state.slowTimer = timer;
          req.on("close", () => clearTimeout(timer));
          return;
        }
        const msg = (body && body.message) || "";
        emit({ type: "meta", session_id: "sess-mock-1", model: "mock-model" });
        emit({ type: "routing", agent_name: "狐美人", agent_self: "美人", display_text: "接单" });
        emit({ type: "set", kind: "thinking", content: "想一下" });
        emit({ type: "set", kind: "response", content: `你好，我是硅炁（收到：${msg}）` });
        emit({ type: "done", session_id: "sess-mock-1", model: "mock-model", response: `你好，我是硅炁（收到：${msg}）` });
        res.end();
        return;
      }
      if (url === "/api/chat/history" && req.method === "GET") {
        return send(200, { ok: true, sessions: [] });
      }
      if (url.startsWith("/api/siqqis/outbox?")) {
        return send(200, { ok: true, view: "inbox", items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 }, config_enabled: false });
      }
      if (url === "/api/siqqis/outbox/stream") {
        res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8" });
        res.write('data: {"event":"ping"}\n\n');
        return;
      }
      if (url === "/api/siqqis/skyeye") {
        return send(200, { governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } }, bridges: { healthy: 1, total: 1 }, daemon: { status: "running" }, inbox_pending: 0, hotspots: [] });
      }
      if (url === "/api/siqqis/vitals") return send(200, { ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
      if (url === "/api/siqqis/evolution/pending") return send(200, { ok: true, pending_count: 0, pending: [] });
      if (url === "/api/siqqis/mind-full") return send(200, { unfulfilled_promises: { count: 0, items: [] }, fork_awareness: { peer_count: 0, peers: [] } });
      if (url === "/api/siqqis/session-memory") return send(200, { date: "2026-12-23", total: 0, entries: [] });
      if (url === "/api/siqqis/evolution/loop-status") return send(200, { loop_health: { overall: "healthy", active_count: 9, total_stages: 9, completeness_pct: 100, broken_stages: [], weak_stages: [] } });
      if (url === "/api/siqqis/evolution/stats") return send(200, { total: 1, pending: 0, accepted: 1, rejected: 0, applied: 0, evaluated: 0 });
      if (url === "/api/siqqis/evolution-timeline") return send(200, { total: 0, events: [] });
      send(404, { ok: false });
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, state }));
  });
}

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "pet-chat-check-"));
const MODEL_CFG = path.join(WORK, "model-config.json");
const MODEL_CFG_BODY = JSON.stringify({ schema: "siqqis.model_config.v1", provider: "openai_compatible", endpoint: "http://127.0.0.1:9/v1", model: "mock-model", api_key: "sk-mock" });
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
    SIQQIS_MODEL_CONFIG_FILE: MODEL_CFG,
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
    fs.writeFileSync(MODEL_CFG, MODEL_CFG_BODY);
    const first = await launch({ siqqisUrl: `http://127.0.0.1:${mock.port}` });
    const cdp = await attachCdp(first.PORT, first.DBG);
    const token = await cdp.evaluate(`(document.querySelector('meta[name="pet-local-token"]') || {}).content || ""`);

    // ── A：写闸门 / 参数校验 ──
    const noToken = await fetch(`http://127.0.0.1:${first.PORT}/api/pet/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: "hi" }),
    });
    const noTokenBody = await noToken.json().catch(() => ({}));
    if (noToken.status === 403 && noTokenBody.code === "token_required") ok("A 写闸门：无令牌 POST chat/stream 返回 403 token_required");
    else bad("A 写闸门失效", `${noToken.status} ${JSON.stringify(noTokenBody)}`);

    const empty = await fetch(`http://127.0.0.1:${first.PORT}/api/pet/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-pet-token": token },
      body: JSON.stringify({ message: "   " }),
    });
    const emptyBody = await empty.json().catch(() => ({}));
    if (empty.status === 400 && emptyBody.reason === "empty_message") ok("A 校验：空消息 → 400 empty_message");
    else bad("A 空消息校验不符", `${empty.status} ${JSON.stringify(emptyBody)}`);
    if (mock.state.chatCalls.length === 0) ok("A 校验失败不发上游请求");
    else bad("A 校验失败仍发上游", `calls=${mock.state.chatCalls.length}`);

    // ── B：面板渲染 + 发送 + 流式回复 ──
    await cdp.evaluate("document.getElementById('rail-chat').click(); true");
    await waitFor(() => cdp.evaluate("document.getElementById('chat-panel').classList.contains('open')"), 8000, "对话面板打开");
    await waitFor(() => cdp.evaluate("(() => { const p = document.getElementById('dws-chat-panel'); return p && p.classList.contains('open'); })()"), 8000, "对话客户端打开");
    const headUi = await cdp.evaluate(`(() => {
      const head = document.querySelector('#chat-panel .chat-head');
      const card = document.querySelector('#chat-panel .chat-card');
      const chip = document.getElementById('chat-state-chip');
      const title = document.getElementById('chat-session-title');
      const extra = document.querySelector('#chat-panel .chat-head-extra');
      if (!head || !card || !chip || !title || !extra) return null;
      const hr = head.getBoundingClientRect(), cr = card.getBoundingClientRect();
      const chipR = chip.getBoundingClientRect(), titleR = title.getBoundingClientRect();
      return {
        note: Boolean(document.querySelector('#chat-panel .chat-note')),
        overflow: head.scrollWidth > head.clientWidth + 2 || head.scrollHeight > head.clientHeight + 2,
        withinCard: hr.right <= cr.right + 1 && hr.left >= cr.left - 1 && hr.bottom <= cr.bottom + 1,
        chipOk: chipR.width > 10 && chipR.height <= 24 && chipR.width >= chipR.height,
        titleOk: titleR.width > 20 && titleR.height <= 22,
        extraHidden: getComputedStyle(extra).display === 'none',
        paneTogglesHidden: getComputedStyle(document.getElementById('chat-toggle-sessions')).display === 'none'
          && getComputedStyle(document.getElementById('chat-toggle-side')).display === 'none',
      };
    })()`);
    if (headUi && !headUi.note && !headUi.overflow && headUi.withinCard && headUi.chipOk && headUi.titleOk && headUi.extraHidden && headUi.paneTogglesHidden) {
      ok("B 顶栏：说明行已移除，窄窗标题/状态不挤压且仅保留核心操作");
    } else bad("B 顶栏布局异常", JSON.stringify(headUi));
    const brandText = await cdp.evaluate("document.body.innerText || ''");
    const legacyRe = new RegExp(["dawang" + "shan", "a" + "ios"].join("|"), "i");
    const legacyBrand = brandText.match(legacyRe);
    if (brandText.includes("硅炁") && !legacyBrand && !/siqqis/i.test(brandText)) ok("B 品牌：页面可见文本为 硅炁（无旧称/旧英文名）");
    else bad("B 品牌不符", JSON.stringify({ hasGuiQi: brandText.includes("硅炁"), legacyBrand, siqqis: (brandText.match(/siqqis/gi) || []).slice(0, 3) }));

    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '在吗'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    const reply1 = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const bodies = [...document.querySelectorAll('#dws-chat-messages .dws-reply-body')];
          const t = bodies.length ? bodies[bodies.length - 1].textContent || '' : '';
          return t.includes('你好，我是硅炁') ? t : null;
        })()`),
      15000,
      "首条流式回复渲染",
    );
    if (reply1.includes("收到：在吗")) ok("B 发送：原对话客户端发出首条消息并渲染流式回复（Markdown 通道）");
    else bad("B 回复内容不符", reply1.slice(0, 120));
    const call1 = mock.state.chatCalls[0] || {};
    if (call1.message === "在吗" && Array.isArray(call1.history) && call1.history.length === 0 && call1.session_id === "") {
      ok("B 上游入参：首轮 message=在吗 / history=[] / session_id 空");
    } else bad("B 上游入参不符", JSON.stringify(call1).slice(0, 200));
    const sendReady = await waitFor(
      () => cdp.evaluate("(() => { const b = document.getElementById('dws-chat-send'); return b && b.disabled === false ? (b.textContent || '') : null; })()"),
      8000,
      "首轮完成",
    );
    if (sendReady === "发送") ok("B 完成态：发送按钮恢复「发送」");
    else bad("B 完成态异常", sendReady);

    // ── C：第二轮带 history + session_id ──
    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '第二句'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    await waitFor(() => Promise.resolve(mock.state.chatCalls.length >= 2 && String(mock.state.chatCalls[1].message) === "第二句"), 12000, "第二轮到达 mock");
    const call2 = mock.state.chatCalls[1] || {};
    if (
      call2.session_id === "sess-mock-1" &&
      Array.isArray(call2.history) && call2.history.length === 2 &&
      call2.history[0].role === "user" && call2.history[0].content === "在吗" &&
      call2.history[1].role === "assistant" && call2.history[1].content.includes("你好，我是硅炁")
    ) {
      ok("C 续聊：第二轮带 history(2 条) + 复用 session_id=sess-mock-1");
    } else bad("C 续聊入参不符", JSON.stringify(call2).slice(0, 260));
    await waitFor(
      () => cdp.evaluate("(() => { const b = document.getElementById('dws-chat-send'); return b && b.disabled === false; })()"),
      10000,
      "第二轮完成",
    );

    // ── G：工具调用 / 确认条（单包全量对话 P1/P2 UI 回归） ──
    mock.state.chatMode = "tools";
    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '查看系统状态'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    const toolUi = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const action = [...document.querySelectorAll('#dws-chat-messages .dws-action-line')].find((e) => (e.textContent || '').includes('system_status'));
          const bodies = [...document.querySelectorAll('#dws-chat-messages .dws-reply-body')];
          const last = bodies.length ? (bodies[bodies.length - 1].textContent || '') : '';
          const status = [...document.querySelectorAll('#dws-chat-messages .dws-status-line')].find((e) => (e.textContent || '').includes('工具 1 次'));
          return action && last.includes('系统状态正常') && status ? { action: action.textContent, status: status.textContent } : null;
        })()`),
      15000,
      "工具调用 UI",
    );
    if (toolUi && toolUi.action.includes("system_status") && toolUi.status.includes("工具 1 次")) {
      ok("G 工具链 UI：动作行 + 状态正常回复 + 工具徽章");
    } else bad("G 工具链 UI 不符", JSON.stringify(toolUi));
    await waitFor(
      () => cdp.evaluate("(() => { const b = document.getElementById('dws-chat-send'); return b && b.disabled === false; })()"),
      10000,
      "工具轮完成",
    );

    mock.state.chatMode = "confirm";
    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '部署防壁'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    const confirmUi = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const bar = document.querySelector('.dws-confirm-bar');
          return bar && (bar.textContent || '').includes('确认执行') ? bar.textContent : null;
        })()`),
      12000,
      "确认行动条",
    );
    if (confirmUi && confirmUi.includes("取消") && confirmUi.includes("风险：中等")) ok("G 确认条：写动作进入待确认并显示「确认执行 / 取消 / 风险」");
    else bad("G 确认条缺失或交互不全", confirmUi);
    await waitFor(
      () => cdp.evaluate("(() => { const b = document.getElementById('dws-chat-send'); return b && b.disabled === false; })()"),
      10000,
      "确认条完成态",
    );
    const beforeConfirmCalls = mock.state.chatCalls.length;
    mock.state.chatMode = "normal";
    await cdp.evaluate("(() => { const b = document.querySelector('.dws-confirm-bar button'); if (b) b.click(); return true; })()");
    await waitFor(
      () => Promise.resolve(mock.state.chatCalls.length > beforeConfirmCalls && mock.state.chatCalls[mock.state.chatCalls.length - 1].message === "确认"),
      10000,
      "确认发送字面确认",
    );
    const confirmCall = mock.state.chatCalls[mock.state.chatCalls.length - 1] || {};
    if (confirmCall.message === "确认") ok("G 确认动作：点击「确认执行」发送字面「确认」");
    else bad("G 确认发送不符", JSON.stringify(confirmCall).slice(0, 160));
    await waitFor(
      () => cdp.evaluate("(() => { const b = document.getElementById('dws-chat-send'); return b && b.disabled === false; })()"),
      10000,
      "确认轮完成",
    );
    // 审批条取消按钮 → 统一审批接口 reject
    mock.state.chatMode = "confirm";
    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '部署防壁'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    await waitFor(() => cdp.evaluate("(() => { const bar = document.querySelector('.dws-confirm-bar'); return bar && [...bar.querySelectorAll('button')].some((b) => b.textContent === '取消') ? true : null; })()"), 12000, "确认条取消按钮");
    await cdp.evaluate("(() => { const bar = document.querySelector('.dws-confirm-bar'); const b = bar && [...bar.querySelectorAll('button')].find((b) => b.textContent === '取消'); if (b) b.click(); return !!b; })()");
    await waitFor(() => Promise.resolve(mock.state.approvalDecides.some((x) => x.decision === 'reject')), 8000, "审批取消接口");
    ok("G 审批取消：确认条「取消」走统一审批接口 reject");
    await waitFor(
      () => cdp.evaluate("(() => { const b = document.getElementById('dws-chat-send'); return b && b.disabled === false; })()"),
      10000,
      "取消轮完成态",
    );
    mock.state.chatMode = "normal";

    // ── H：工作台 / 会话管理 / 右抽屉 / 上下文整理 ──
    await cdp.evaluate("document.getElementById('chat-workbench-toggle').click(); true");
    await waitFor(() => cdp.evaluate("document.querySelector('#chat-panel .chat-card').classList.contains('workbench')"), 6000, "工作台展开");
    await waitFor(() => cdp.evaluate("(() => { const e = document.querySelector('#chat-panel .chat-head-extra'); return e && getComputedStyle(e).display !== 'none'; })()"), 4000, "工作台顶栏扩展控件");
    await cdp.evaluate("document.getElementById('chat-toggle-sessions').click(); true");
    await waitFor(() => cdp.evaluate("(() => { const c = document.querySelector('#chat-panel .chat-card'); const d = document.getElementById('chat-session-drawer'); return c.classList.contains('sessions-collapsed') && getComputedStyle(d).display === 'none'; })()"), 4000, "会话栏收起");
    await cdp.evaluate("document.getElementById('chat-toggle-sessions').click(); true");
    await waitFor(() => cdp.evaluate("(() => { const c = document.querySelector('#chat-panel .chat-card'); const d = document.getElementById('chat-session-drawer'); return !c.classList.contains('sessions-collapsed') && getComputedStyle(d).display !== 'none'; })()"), 4000, "会话栏展开");
    await cdp.evaluate("document.getElementById('chat-toggle-side').click(); true");
    await waitFor(() => cdp.evaluate("(() => { const c = document.querySelector('#chat-panel .chat-card'); const d = document.getElementById('chat-side-drawer'); return c.classList.contains('side-collapsed') && getComputedStyle(d).display === 'none'; })()"), 4000, "右侧栏收起");
    await cdp.evaluate("document.getElementById('chat-toggle-side').click(); true");
    await waitFor(() => cdp.evaluate("(() => { const c = document.querySelector('#chat-panel .chat-card'); const d = document.getElementById('chat-side-drawer'); return !c.classList.contains('side-collapsed') && getComputedStyle(d).display !== 'none'; })()"), 4000, "右侧栏展开");
    ok("H 侧栏折叠：左右两栏可独立收起/展开");
    const sessListText = await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('chat-session-list') || {}).textContent || ''; return t.includes('历史巡检') ? t : null; })()`),
      8000, "会话列表渲染",
    );
    if (sessListText.includes("历史巡检")) ok("H 工作台：会话侧栏加载历史会话");
    else bad("H 会话侧栏未渲染", sessListText.slice(0, 120));
    await cdp.evaluate(`(() => { const it = [...document.querySelectorAll('#chat-session-list .chat-session-item')].find((x) => (x.textContent || '').includes('历史巡检')); if (it) it.click(); return !!it; })()`);
    const histText = await waitFor(
      () => cdp.evaluate(`(() => { const t = [...document.querySelectorAll('#dws-chat-messages .dws-chat-bubble')].map((x) => x.textContent || '').join('|'); return t.includes('历史回答') ? t : null; })()`),
      8000, "历史消息加载",
    );
    const titleAfterSelect = await cdp.evaluate("(document.getElementById('chat-session-title') || {}).textContent || ''");
    if (histText.includes("之前的问题") && titleAfterSelect.includes("历史巡检")) ok("H 会话切换：加载历史消息并更新标题");
    else bad("H 会话切换异常", JSON.stringify({ hist: histText.slice(0, 80), title: titleAfterSelect }));

    // 重命名（内联输入 + Enter）
    await clickSessionMenuAction(cdp, '历史巡检', '重命名');
    await waitFor(() => cdp.evaluate("!!document.querySelector('#chat-session-list .chat-session-rename')"), 5000, "重命名输入框");
    await cdp.evaluate(`(() => { const inp = document.querySelector('#chat-session-list .chat-session-rename'); inp.value = '改名巡检'; inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); return true; })()`);
    await waitFor(() => Promise.resolve(mock.state.sessions.some((s) => s.title === '改名巡检')), 6000, "重命名保存");
    const renamedTitle = await cdp.evaluate("(document.getElementById('chat-session-title') || {}).textContent || ''");
    if (renamedTitle.includes("改名巡检")) ok("H 会话管理：重命名生效");
    else bad("H 重命名 UI 未更新", renamedTitle);
    // 置顶
    await clickSessionMenuAction(cdp, '改名巡检', '置顶');
    await waitFor(() => Promise.resolve(mock.state.sessions.find((s) => s.id === 'sess-history-1').pinned === true), 6000, "置顶生效");
    ok("H 会话管理：置顶生效");

    // 右抽屉：待办 / 概览 / 活动记录
    await waitFor(() => cdp.evaluate("(document.getElementById('chat-todo-list') || {}).textContent.includes('查看治理告警')"), 6000, "待办列表");
    await cdp.evaluate("document.querySelector('#chat-todo-list input[type=checkbox]').click(); true");
    await waitFor(() => Promise.resolve(mock.state.todos[0].status === 'done'), 6000, "待办勾选");
    await cdp.evaluate("document.getElementById('chat-side-tab-overview').click(); true");
    await waitFor(() => cdp.evaluate("(document.getElementById('chat-overview-body') || {}).textContent.includes('历史会话摘要')"), 6000, "会话概览");
    await cdp.evaluate("document.getElementById('chat-side-tab-activity').click(); true");
    await waitFor(() => cdp.evaluate("(document.getElementById('chat-activity-list') || {}).textContent.includes('system_status')"), 6000, "活动记录");
    ok("H 右抽屉：待办勾选 + 会话概览 + 活动记录");

    // 整理上下文
    await cdp.evaluate("document.getElementById('chat-compact-btn').click(); true");
    await waitFor(() => Promise.resolve(mock.state.calls.includes('/api/siqqis/chat/sessions/sess-history-1/compact')), 6000, "整理上下文请求");
    ok("H 整理上下文：经会话接口触发");

    // 交接摘要 + 记忆候选确认 + 导出
    await cdp.evaluate("document.getElementById('chat-handoff-btn').click(); true");
    const handoffUi = await waitFor(
      () => cdp.evaluate(`(() => {
        const sum = (document.getElementById('chat-handoff-summary') || {}).textContent || '';
        const cand = (document.getElementById('chat-memory-candidates') || {}).textContent || '';
        return sum.includes('会话收口摘要') && cand.includes('偏好精简回答') ? { sum, cand } : null;
      })()`),
      8000, "交接摘要与记忆候选",
    );
    if (handoffUi) ok("H 交接：摘要与记忆候选展示");
    else bad("H 交接 UI 缺失", JSON.stringify(handoffUi));
    await cdp.evaluate("document.querySelector('#chat-memory-candidates button').click(); true");
    await waitFor(() => Promise.resolve(mock.state.memoryAdds.some((x) => String(x.content || '').includes('偏好精简回答'))), 6000, "记忆候选写入");
    ok("H 记忆候选：确认后写入 memories.db 接口");
    await cdp.evaluate(`(() => {
      window.__downloads = [];
      const origCreate = URL.createObjectURL;
      URL.createObjectURL = function (b) { window.__downloads.push(b); return origCreate.call(URL, b); };
      HTMLAnchorElement.prototype.click = function () { window.__lastDownload = this.download; };
      return true;
    })()`);
    await cdp.evaluate("document.getElementById('chat-handoff-export-md').click(); true");
    await waitFor(() => cdp.evaluate("window.__lastDownload === 'handoff_sess-history-1.md'"), 5000, "导出 Markdown");
    await cdp.evaluate("document.getElementById('chat-handoff-export-json').click(); true");
    await waitFor(() => cdp.evaluate("window.__lastDownload === 'handoff_sess-history-1.json'"), 5000, "导出 JSON");
    ok("H 交接导出：Markdown / JSON 下载可用");

    // 顶栏模式/权限选择器
    await cdp.evaluate(`(() => {
      const m = document.getElementById('chat-session-mode'); m.value = 'governance'; m.dispatchEvent(new Event('change', { bubbles: true }));
      const p = document.getElementById('chat-session-permission'); p.value = 'readonly'; p.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    })()`);
    await waitFor(() => Promise.resolve((() => { const s = mock.state.sessions.find((x) => x.id === 'sess-history-1'); return s && s.mode === 'governance' && s.permission === 'readonly'; })()), 6000, "模式权限切换");
    ok("H 模式/权限：顶栏选择器 PATCH 生效");

    // 消息分页：加载更早
    await cdp.evaluate(`(() => { const it = [...document.querySelectorAll('#chat-session-list .chat-session-item')].find((x) => (x.textContent || '').includes('长对话分页')); if (it) it.click(); return !!it; })()`);
    await waitFor(() => cdp.evaluate("(document.getElementById('dws-chat-messages') || {}).textContent.includes('分页消息 35') && !document.getElementById('chat-load-older').hidden"), 8000, "分页首屏");
    await cdp.evaluate("document.getElementById('chat-load-older').click(); true");
    await waitFor(() => cdp.evaluate(`(() => {
      const texts = [...document.querySelectorAll('#dws-chat-messages .dws-chat-bubble')].map((e) => (e.textContent || '').trim());
      return texts.includes('分页消息 1') && texts.includes('分页消息 35');
    })()`), 8000, "加载更早消息");
    await waitFor(() => cdp.evaluate("document.getElementById('chat-load-older').hidden === true"), 5000, "加载更早按钮收起");
    ok("H 分页：加载更早按钮按 before_id 合并并收起");
    await cdp.evaluate(`(() => { const it = [...document.querySelectorAll('#chat-session-list .chat-session-item')].find((x) => (x.textContent || '').includes('改名巡检')); if (it) it.click(); return !!it; })()`);
    await waitFor(() => cdp.evaluate("(document.getElementById('chat-session-title') || {}).textContent.includes('改名巡检')"), 8000, "切回会话");

    // 归档 / 恢复 / 两次确认删除
    await clickSessionMenuAction(cdp, '改名巡检', '归档');
    await waitFor(() => Promise.resolve(mock.state.sessions.find((s) => s.id === 'sess-history-1').status === 'archived'), 6000, "归档生效");
    await cdp.evaluate("document.getElementById('chat-session-filter-archived').click(); true");
    await waitFor(() => clickSessionMenuAction(cdp, '改名巡检', '恢复'), 7000, "已归档列表恢复菜单");
    await waitFor(() => Promise.resolve(mock.state.sessions.find((s) => s.id === 'sess-history-1').status === 'active'), 6000, "恢复生效");
    await cdp.evaluate("document.getElementById('chat-session-filter-active').click(); true");
    await waitFor(() => cdp.evaluate("(document.getElementById('chat-session-list') || {}).textContent.includes('改名巡检')"), 6000, "进行中列表恢复");
    await clickSessionMenuAction(cdp, '改名巡检', '删除');
    const armedDelete = await waitFor(
      () => cdp.evaluate(`(() => { const it = [...document.querySelectorAll('#chat-session-list .chat-session-item')].find((x) => (x.textContent || '').includes('改名巡检')); const b = it && [...it.querySelectorAll('.chat-session-menu button')].find((b) => (b.textContent || '').includes('再点确认删除')); return b ? true : null; })()`),
      5000, "删除二次确认",
    );
    if (armedDelete && mock.state.deleted.length === 0) ok("H 删除保护：第一次点击只进入二次确认");
    else bad("H 删除保护异常", JSON.stringify({ armedDelete, deleted: mock.state.deleted }));
    await clickOpenMenuButton(cdp, '改名巡检', '再点确认删除');
    await waitFor(() => Promise.resolve(mock.state.deleted.includes('sess-history-1')), 6000, "删除生效");
    ok("H 归档/恢复/删除：会话生命周期操作生效");

    // 彻底删除 UI（二次确认 + purge=true）
    await clickSessionMenuAction(cdp, '长对话分页', '彻底删除');
    await waitFor(() => cdp.evaluate(`(() => { const it = [...document.querySelectorAll('#chat-session-list .chat-session-item')].find((x) => (x.textContent || '').includes('长对话分页')); const b = it && [...it.querySelectorAll('.chat-session-menu button')].find((b) => (b.textContent || '').includes('再点确认彻底删除')); return b ? true : null; })()`), 5000, "彻底删除二次确认");
    await clickOpenMenuButton(cdp, '长对话分页', '再点确认彻底删除');
    await waitFor(() => Promise.resolve(mock.state.purged.includes('sess-page-1')), 6000, "彻底删除生效");
    ok("H 彻底删除：二次确认后带 purge=true");

    // 新对话 + 收起工作台
    await cdp.evaluate("document.getElementById('chat-new-session').click(); true");
    await waitFor(() => cdp.evaluate("document.getElementById('dws-chat-empty').hidden === false"), 6000, "新对话空态");
    ok("H 新对话：清空当前视图并进入空态");
    await cdp.evaluate("document.getElementById('chat-workbench-toggle').click(); true");
    await waitFor(() => cdp.evaluate("!document.querySelector('#chat-panel .chat-card').classList.contains('workbench')"), 5000, "工作台收起");

    // ── D：SSE error → 失败诚实 + 可再次发送 ──
    mock.state.chatMode = "error";
    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '坏消息'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    const errBubble = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const el = document.querySelector('#dws-chat-messages .dws-chat-bubble.is-error');
          return el && (el.textContent || '').includes('发送失败：模型不可用') ? el.textContent : null;
        })()`),
      12000,
      "SSE error 失败气泡",
    );
    const sendDisabled = await cdp.evaluate("document.getElementById('dws-chat-send').disabled");
    if (errBubble && sendDisabled === false) ok("D 失败诚实：显示「发送失败：模型不可用」且发送按钮恢复可用");
    else bad("D 失败态不符", `${errBubble} disabled=${sendDisabled}`);
    mock.state.chatMode = "normal";

    // ── D1.5：停止执行 → 会话不锁死，可继续发送 ──
    mock.state.chatMode = "slow";
    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '慢任务'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    await waitFor(() => cdp.evaluate("(() => { const b = document.getElementById('dws-chat-stop'); return b && !b.hidden ? true : null; })()"), 8000, "停止按钮出现");
    await waitFor(() => cdp.evaluate("localStorage.getItem('king_current_session_id') === 'sess-slow-1'"), 8000, "慢任务会话 id 到位");
    await cdp.evaluate("document.getElementById('dws-chat-stop').click(); true");
    await waitFor(() => Promise.resolve(mock.state.stopped.length > 0), 8000, "停止接口调用");
    await waitFor(() => cdp.evaluate("(() => { const b = document.getElementById('dws-chat-send'); return b && b.disabled === false; })()"), 8000, "停止后发送恢复");
    mock.state.chatMode = "normal";
    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '停止后继续'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    const afterStop = await waitFor(
      () => cdp.evaluate(`(() => { const bodies = [...document.querySelectorAll('#dws-chat-messages .dws-reply-body')]; const t = bodies.length ? bodies[bodies.length - 1].textContent || '' : ''; return t.includes('停止后继续') ? t : null; })()`),
      12000, "停止后继续发送",
    );
    if (afterStop && mock.state.stopped.length > 0) ok("D1.5 停止：停止按钮中止执行并调用 stop 接口，同会话可继续发送");
    else bad("D1.5 停止链路异常", JSON.stringify({ afterStop, stopped: mock.state.stopped }));

    // ── D2：未配置模型 → 中文可操作错误 + 对话面板配置引导 ──
    mock.state.chatMode = "not_configured";
    await cdp.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '你好'; return true; })()`);
    await cdp.evaluate("document.getElementById('dws-chat-send').click(); true");
    const modelErr = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const els = [...document.querySelectorAll('#dws-chat-messages .dws-chat-bubble.is-error')];
          const el = els[els.length - 1];
          return el && (el.textContent || '').includes('尚未配置模型') ? el.textContent : null;
        })()`),
      12000,
      "未配置模型错误提示",
    );
    if (modelErr.includes("模型设置")) ok("D2 未配置模型：错误气泡提示「尚未配置模型」并指路「对话 → 模型设置」");
    else bad("D2 未配置模型错误文案不符", modelErr.slice(0, 160));
    mock.state.chatMode = "normal";

    // 移除模型配置 → 关闭再打开对话面板：内嵌模型设置自动展开、发送被禁用、提示直达
    fs.unlinkSync(MODEL_CFG);
    await cdp.evaluate("document.getElementById('chat-close').click(); true");
    await sleep(200);
    await cdp.evaluate("document.getElementById('rail-chat').click(); true");
    const unconfigured = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const hint = document.getElementById('chat-model-hint');
          const settings = document.getElementById('chat-model-settings');
          const input = document.getElementById('dws-chat-input');
          const send = document.getElementById('dws-chat-send');
          if (!hint || hint.hidden || !settings || settings.hidden) return null;
          const t = hint.textContent || '';
          if (!t.includes('尚未配置模型') || !t.includes('去配置模型')) return null;
          return { hint: t, settingsVisible: !settings.hidden, inputDisabled: Boolean(input && input.disabled), sendDisabled: Boolean(send && send.disabled) };
        })()`),
      8000,
      "对话内嵌模型设置自动展开",
    );
    if (unconfigured.settingsVisible && unconfigured.inputDisabled && unconfigured.sendDisabled) {
      ok("D2 未配置模型：对话面板自动展开「模型设置」、提示可见、输入/发送禁用（自然无法对话）");
    } else bad("D2 未配置模型 UI 不符", JSON.stringify(unconfigured));
    // 回归：粘贴 API Key 后，状态刷新/关闭重开对话不得清空输入
    await cdp.evaluate(`(() => { const el = document.getElementById('model-api-key'); el.value = 'sk-paste-secret'; el.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
    await cdp.evaluate("document.getElementById('chat-close').click(); true");
    await sleep(150);
    await cdp.evaluate("document.getElementById('rail-chat').click(); true");
    await waitFor(() => cdp.evaluate("(() => { const s = document.getElementById('chat-model-settings'); return s && !s.hidden; })()"), 8000, "重开对话设置区");
    await sleep(450);
    const keptKey = await cdp.evaluate("document.getElementById('model-api-key').value");
    if (keptKey === "sk-paste-secret") ok("D2 模型输入：API Key 粘贴后不被状态刷新清空");
    else bad("D2 API Key 被刷新清空", JSON.stringify(keptKey));
    const stayedOpen = await cdp.evaluate(`(() => {
      document.getElementById('chat-open-model').click();
      const cp = document.getElementById('chat-panel');
      const settings = document.getElementById('chat-model-settings');
      return Boolean(cp && cp.classList.contains('open') && settings && !settings.hidden);
    })()`);
    if (stayedOpen) ok("D2 引导条交互：点击「去配置模型」保持在对话面板内展开内嵌模型设置");
    else bad("D2 引导条交互失败");
    await cdp.evaluate("document.getElementById('chat-close').click(); true");

    stopApp();
    fs.writeFileSync(MODEL_CFG, MODEL_CFG_BODY);

    // ── E：上游不可达 ──
    const deadPort = await freePort();
    const second = await launch({ siqqisUrl: `http://127.0.0.1:${deadPort}` });
    const cdp2 = await attachCdp(second.PORT, second.DBG);
    await cdp2.evaluate("document.getElementById('rail-chat').click(); true");
    await waitFor(() => cdp2.evaluate("(() => { const p = document.getElementById('dws-chat-panel'); return p && p.classList.contains('open'); })()"), 8000, "对话客户端打开2");
    await cdp2.evaluate(`(() => { const el = document.getElementById('dws-chat-input'); el.value = '在吗'; return true; })()`);
    await cdp2.evaluate("document.getElementById('dws-chat-send').click(); true");
    const err2 = await waitFor(
      () =>
        cdp2.evaluate(`(() => {
          const el = document.querySelector('#dws-chat-messages .dws-chat-bubble.is-error');
          return el && (el.textContent || '').startsWith('发送失败：') ? el.textContent : null;
        })()`),
      12000,
      "不可达失败气泡",
    );
    if (err2.includes("无法连接硅炁")) ok(`E 不可达：诚实失败气泡「${err2}」`);
    else bad("E 不可达文案不符", err2);
    stopApp();

    // ── F：关闭态零请求 ──
    const before = mock.state.calls.length;
    const third = await launch({ siqqisUrl: `http://127.0.0.1:${mock.port}`, embodiment: "off" });
    const cdp3 = await attachCdp(third.PORT, third.DBG);
    const token3 = await cdp3.evaluate(`(document.querySelector('meta[name="pet-local-token"]') || {}).content || ""`);
    const offRes = await fetch(`http://127.0.0.1:${third.PORT}/api/pet/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-pet-token": token3 },
      body: JSON.stringify({ message: "hi" }),
    });
    const offBody = await offRes.json().catch(() => ({}));
    if (offRes.status === 503 && offBody.state === "disabled" && offBody.reason === "embodiment_disabled") {
      ok("F 关闭：/api/pet/chat/stream 返回 503 disabled");
    } else bad("F 关闭态不符", `${offRes.status} ${JSON.stringify(offBody)}`);
    await waitFor(
      () => cdp3.evaluate(`(() => { const el = document.getElementById('chat-state-chip'); return el && el.textContent.includes('已关闭'); })()`),
      10000,
      "关闭态芯片文案",
    );
    await sleep(400);
    if (mock.state.calls.length === before) ok("F 关闭：零上游请求");
    else bad("F 关闭态仍发请求", `delta=${mock.state.calls.length - before}`);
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

  console.log(fail === 0 ? "[chat-embodiment] RESULT PASS" : `[chat-embodiment] RESULT FAIL (${fail})`);
  process.exit(fail === 0 ? 0 : 1);
}

main().catch((err) => {
  stopApp();
  console.error("执行异常", err);
  process.exit(1);
});
