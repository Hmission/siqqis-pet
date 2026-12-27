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
  const state = { calls: [], chatCalls: [], chatMode: "normal" };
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
      if (req.method === "POST" && url === "/api/siqqis/chat/stream") {
        let body = null;
        try {
          body = JSON.parse(raw || "{}");
        } catch {}
        state.chatCalls.push(body);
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
          emit({ type: "set", kind: "response", content: "即将执行：开启并部署常规防护。请确认。" });
          emit({ type: "done", session_id: "sess-confirm-1", model: "mock-model", response: "即将执行：开启并部署常规防护。请确认。", phase: "recon", needs_confirmation: true, tool_calls: 1, iterations: 1 });
          res.end();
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
    const note = await cdp.evaluate("(document.querySelector('#chat-panel .chat-note') || {}).textContent || ''");
    if (note.includes("硅炁") && note.includes("模型费用") && note.includes("仅在明确发送时调用")) ok("B 渲染：原对话客户端挂载 + 成本/副作用告知（硅炁品牌）");
    else bad("B 成本告知缺失", note.slice(0, 120));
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
    if (confirmUi) ok("G 确认条：写动作进入待确认并显示「确认执行」");
    else bad("G 确认条缺失", confirmUi);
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
