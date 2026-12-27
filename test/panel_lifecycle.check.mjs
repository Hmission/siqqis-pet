// 具身桥面板全生命周期真机门：mock siqqis core → 真启 Electron 桌宠 → 项目/记忆/知识面板读写交互。
// 断言：
//   1) 写闸门：无 x-pet-token/同源头的 POST 被拒 403（项目/记忆/防壁控制）
//   2) 项目：表单登记 → 登记成功并自动脉动 → 重复 id 错误诚实展示 → 两次点击移除 → 列表消失
//   3) 记忆：编辑预填 → 更新记忆（POST /update）→ 列表刷新 → 两次点击删除 → 列表空态
//   4) 知识：点击节点 → 详情（节点+入/出边）→ 点击邻居跳转 → 关闭详情
// 隔离：只打本进程起的 mock 端口；临时 userData；结束只杀自起进程。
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

const DEMO_NODE = {
  id: "code:demo.py",
  type: "code_unit",
  label: "demo.py",
  module: "core-demo",
  path: "engine/demo.py",
};
const MODULE_NODE = {
  id: "module:m",
  type: "module",
  label: "核心模块",
  module: "core-demo",
  path: "engine/module",
};

function subreposView(state, extra = {}) {
  return {
    ok: true,
    schema: "siqqis.subrepos.v1",
    generated_at: "2026-12-26T00:00:05Z",
    registry_ok: true,
    registry_error: null,
    mother_repo_id: "siqqis_core-mother",
    pulse: {
      available: state.pulseAvailable,
      probed_at: state.pulseAvailable ? "2026-12-26T00:00:00Z" : null,
      age_seconds: state.pulseAvailable ? 5 : null,
      stale: false,
      stale_after_s: 21600,
      summary: state.pulseAvailable ? { total: state.repos.length } : null,
      error: state.pulseAvailable ? null : "pulse_missing",
    },
    repos: state.repos.map((r) => ({ ...r })),
    counts: {
      total: state.repos.length,
      limbs: state.repos.filter((r) => r.role === "limb").length,
      ok: state.repos.filter((r) => r.pulse_state === "ok").length,
      dirty: 0,
      unreachable: 0,
      unpulsed: state.repos.filter((r) => r.pulse_state === "unpulsed").length,
    },
    ...extra,
  };
}

function startMock() {
  const state = {
    calls: [],
    pulseAvailable: true,
    repos: [
      { id: "siqqis_core-mother", name: "硅炁", path: "F:/SiqqisPet", role: "mother", kind: "system", tier: "full", pulse_state: "ok", head: "abc1234", branch: "master", dirty_count: 0, git_commits: 10 },
      { id: "alpha", name: "Alpha 项目", path: "D:/work/alpha", role: "limb", kind: "agent_light", tier: "light", pulse_state: "ok", head: "aaa1111", branch: "main", dirty_count: 0, git_commits: 3 },
    ],
    memories: [
      { id: "mem_1", scope: "user", project_id: "", kind: "note", title: "旧标题", content: "旧内容", tags: ["t1"], updated_at: "2026-12-26T00:00:00Z", source: "manual" },
    ],
  };
  const server = http.createServer((req, res) => {
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", () => {
      let body = null;
      try { body = raw ? JSON.parse(raw) : null; } catch {}
      const url = req.url.split("?")[0];
      const query = new URLSearchParams((req.url.split("?")[1] || ""));
      state.calls.push({ method: req.method, url: req.url, path: url, body });
      const send = (code, payload) => {
        const buf = Buffer.from(JSON.stringify(payload), "utf8");
        res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
        res.end(buf);
      };
      // 项目/连仓
      if (url === "/api/siqqis/subrepos" && req.method === "GET") return send(200, subreposView(state));
      if (url === "/api/siqqis/subrepos/pulse" && req.method === "POST") {
        state.pulseAvailable = true;
        for (const r of state.repos) r.pulse_state = "ok";
        return send(200, subreposView(state, { pulse_ran: true, pulse_rc: 0, pulse_error: null }));
      }
      if (url === "/api/siqqis/subrepos/register" && req.method === "POST") {
        const b = body || {};
        if (!b.path) return send(400, { ok: false, schema: "siqqis.subrepos.v1", code: "path_required", error: "请填写项目目录路径" });
        if (b.id === "dup" || state.repos.some((r) => r.id === b.id && b.id)) {
          return send(400, { ok: false, schema: "siqqis.subrepos.v1", code: "id_exists", error: `id 已存在: ${b.id || ""}` });
        }
        const id = b.id || String(b.path).split("/").filter(Boolean).pop() || "repo";
        const name = b.name || id;
        state.repos.push({ id, name, path: b.path, role: "limb", kind: b.kind || "agent_light", tier: b.tier || "light", pulse_state: "unpulsed", head: null, branch: null, dirty_count: null, git_commits: null });
        return send(200, subreposView(state, { added: { id, name, path: b.path }, created_mother: false }));
      }
      if (url === "/api/siqqis/subrepos/remove" && req.method === "POST") {
        const id = String((body && body.id) || "");
        if (!id) return send(400, { ok: false, schema: "siqqis.subrepos.v1", code: "id_required", error: "缺少要移除的项目 id" });
        if (id === "siqqis_core-mother") return send(400, { ok: false, schema: "siqqis.subrepos.v1", code: "cannot_remove_mother", error: "不能移除母仓（自身安装）" });
        state.repos = state.repos.filter((r) => r.id !== id);
        return send(200, subreposView(state, { removed: id }));
      }
      // 记忆
      if (url === "/api/siqqis/memory" && req.method === "GET") {
        const q = (query.get("q") || "").toLowerCase();
        const scope = query.get("scope") || "";
        const items = state.memories.filter((m) => {
          if (scope && m.scope !== scope) return false;
          if (!q) return true;
          return `${m.title} ${m.content} ${(m.tags || []).join(" ")}`.toLowerCase().includes(q);
        });
        return send(200, {
          ok: true,
          schema: "siqqis.memory.v1",
          items,
          count: items.length,
          stats: { total: state.memories.length, by_scope: { user: state.memories.filter((m) => m.scope === "user").length, project: state.memories.filter((m) => m.scope === "project").length } },
        });
      }
      if (url === "/api/siqqis/memory/add" && req.method === "POST") {
        const b = body || {};
        if (!b.content) return send(400, { ok: false, schema: "siqqis.memory.v1", error: "content_required" });
        const entry = { id: `mem_${state.memories.length + 1}`, scope: b.scope || "user", project_id: b.project_id || "", kind: b.kind || "note", title: b.title || "未命名记忆", content: b.content, tags: b.tags || [], updated_at: "2026-12-26T00:00:01Z", source: "manual" };
        state.memories.push(entry);
        return send(200, { ok: true, entry });
      }
      if (url === "/api/siqqis/memory/update" && req.method === "POST") {
        const b = body || {};
        if (!b.id) return send(400, { ok: false, schema: "siqqis.memory.v1", error: "id_required" });
        const item = state.memories.find((m) => m.id === b.id);
        if (!item) return send(404, { ok: false, schema: "siqqis.memory.v1", error: "memory_not_found" });
        for (const k of ["title", "content", "kind", "tags", "scope", "project_id"]) {
          if (b[k] !== undefined) item[k] = b[k];
        }
        item.updated_at = "2026-12-26T00:00:02Z";
        return send(200, { ok: true, entry: { ...item } });
      }
      if (url === "/api/siqqis/memory/delete" && req.method === "POST") {
        const id = String((body && body.id) || "");
        if (!id) return send(400, { ok: false, schema: "siqqis.memory.v1", error: "id_required" });
        if (!state.memories.some((m) => m.id === id)) return send(404, { ok: false, schema: "siqqis.memory.v1", error: "memory_not_found" });
        state.memories = state.memories.filter((m) => m.id !== id);
        return send(200, { ok: true, id, hard: false, stats: { total: state.memories.length } });
      }
      // 知识图谱
      if (url === "/api/siqqis/kg/search" && req.method === "GET") {
        const q = (query.get("q") || "").toLowerCase();
        const items = q && !q.includes("demo") && !q.includes("m") ? [] : [{ ...DEMO_NODE, score: 100 }];
        return send(200, {
          ok: true,
          schema: "siqqis.kg_search.v1",
          graph: { available: true, built_at: "2026-12-26T00:00:00Z", node_count: 2, edge_count: 1, by_type: { code_unit: 1, module: 1 } },
          query: { q, type: null, limit: 30 },
          items,
          count: items.length,
          total_matched: items.length,
        });
      }
      if (url === "/api/siqqis/kg/node" && req.method === "GET") {
        const id = query.get("id") || "";
        if (id === DEMO_NODE.id) {
          return send(200, {
            ok: true,
            schema: "siqqis.kg_node.v1",
            node: DEMO_NODE,
            out_edges: [{ relation: "belongs_to", neighbor: { id: MODULE_NODE.id, type: "module", label: MODULE_NODE.label } }],
            in_edges: [],
            counts: { out: 1, in: 0 },
          });
        }
        if (id === MODULE_NODE.id) {
          return send(200, {
            ok: true,
            schema: "siqqis.kg_node.v1",
            node: MODULE_NODE,
            out_edges: [],
            in_edges: [{ relation: "belongs_to", neighbor: { id: DEMO_NODE.id, type: "code_unit", label: DEMO_NODE.label } }],
            counts: { out: 0, in: 1 },
          });
        }
        return send(404, { ok: false, schema: "siqqis.kg_node.v1", error: "node_not_found", id });
      }
      // 知识/记忆生命周期总览（P0-B）
      if (url === "/api/siqqis/knowledge/overview" && req.method === "GET") {
        return send(200, {
          ok: true, schema: "siqqis.knowledge_overview.v1", generated_at: "2026-12-27T03:00:00Z",
          memory: { available: true, stats: { total: state.memories.length, deleted: 0, by_scope: { user: state.memories.length, project: 0 }, by_kind: { note: state.memories.length }, by_project: {} }, deleted_ratio: 0,
            last_ingest: { at: "2026-12-27T02:00:00Z", freshness: { state: "fresh", age_sec: 60 }, run: { ran: true, files_scanned: 1, inserted: 1, updated: 0 } },
            rotation: { mode: "soft_delete_only", auto_archive: false, note: "当前仅支持软删除；未启用自动归档/清理策略" } },
          knowledge_graph: { available: true, summary: { built_at: "2026-12-27T02:30:00Z", by_type: { code_unit: 1, module: 1 }, by_relation: { belongs_to: 1 }, counts: { nodes: 2, edges: 1 } },
            confidence: { usage_policy: "citable", coverage: 1, ambiguous_ratio: 0 }, last_build: { at: "2026-12-27T02:30:00Z", freshness: { state: "fresh", age_sec: 60 }, run: { rc: 0 } } },
          nine_d: { available: false, reason: "not_integrated", note: "单发行包未接入 9D 记忆总线（无 nine_d_memories.json）；当前产品记忆库为 memories.db" },
          governance: { warnings: ["not_integrated"], kg_policy: "citable", kg_coverage: 1, memory_deleted_ratio: 0 },
        });
      }
      // 桌宠轮询所需的底座端点（最小诚实响应）
      if (url === "/api/siqqis/firewall/situation") return send(200, { schema: "siqqis_core.firewall.situation.v1", verdict: "quiet", summary_cn: "攻性防壁 · 安静" });
      if (url === "/api/siqqis/skyeye") return send(200, { governance: { score: 95, passed: 46, failed: 1, total: 55 }, nine_chains: {}, bridges: { healthy: 5, total: 6 }, daemon: { status: "running" }, inbox_pending: 0, hotspots: [] });
      if (url === "/api/siqqis/vitals") return send(200, { ecg: { bpm: 65, rhythm: "normal", source_age_sec: 10 }, freshness: { freshness_tier: "fresh" } });
      if (url === "/api/siqqis/outbox") return send(200, { ok: true, view: query.get("view") || "inbox", items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 }, config_enabled: false });
      if (url === "/api/siqqis/outbox/stream") {
        res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8" });
        res.write('data: {"event":"ping"}\n\n');
        return;
      }
      if (url === "/api/siqqis/evolution/pending") return send(200, { ok: true, pending_count: 0, pending: [] });
      if (url === "/api/siqqis/observation") return send(200, { channels: [{ id: "growth", status: "measured", value: { skill_tree: { total_score: 41.5, data_available: true }, thinking: { verdict: "active", nodes_total: 18 } } }] });
      send(404, { ok: false });
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, state }));
  });
}

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "pet-panels-check-"));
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
    [".", `--user-data-dir=${path.join(WORK, `ud-${PORT}`)}`, "--disable-gpu", `--remote-debugging-port=${DBG}`],
    { cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"], windowsHide: true },
  );
  const logs = [];
  app.stdout.on("data", (c) => logs.push(c.toString()));
  app.stderr.on("data", (c) => logs.push(c.toString()));
  current = { app, cdp: null, logs };
  await waitFor(() => getJson(PORT, "/api/pet/status").then((r) => r.status === 200 && r.data).catch(() => null), 60000, "pet 启动", 500);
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
    const app = await launch({ siqqisUrl: `http://127.0.0.1:${mock.port}` });

    // ── 0：写闸门（无令牌/无同源 → 403，不触达 core） ──
    const gatePaths = [
      ["/api/pet/projects/add", { path: "D:/work/x" }],
      ["/api/pet/projects/remove", { id: "alpha" }],
      ["/api/pet/memory/update", { id: "mem_1", content: "x" }],
      ["/api/pet/memory/delete", { id: "mem_1" }],
      ["/api/pet/firewall/control", { action: "deploy" }],
    ];
    const gateResults = [];
    for (const [p, b] of gatePaths) {
      const res = await fetch(`http://127.0.0.1:${app.PORT}${p}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(b),
      });
      gateResults.push({ path: p, status: res.status });
    }
    if (gateResults.every((g) => g.status === 403)) ok("0 写闸门：5 条新写面在无本机令牌时全部 403");
    else bad("0 写闸门未拦截", JSON.stringify(gateResults));
    if (!mock.state.calls.some((c) => c.path === "/api/siqqis/subrepos/register" || c.path === "/api/siqqis/memory/update")) {
      ok("0 写闸门：被拒请求未触达 core");
    } else bad("0 写闸门：被拒请求仍触达 core", JSON.stringify(mock.state.calls.filter((c) => c.method === "POST")));

    const cdp = await attachCdp(app.PORT, app.DBG);

    // ── 1：项目面板（登记 → 脉动 → 错误 → 移除） ──
    await cdp.evaluate("document.getElementById('rail-projects').click(); true");
    await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('projects-list') || {}).textContent || ''; return t.includes('Alpha 项目') ? t : null; })()`),
      10000,
      "项目面板首屏",
    );
    await cdp.evaluate(`(() => {
      document.getElementById('projects-path').value = 'D:/work/beta';
      document.getElementById('projects-id').value = 'beta';
      document.getElementById('projects-display-name').value = 'Beta 项目';
      return true;
    })()`);
    await cdp.evaluate("document.getElementById('projects-add').click(); true");
    const afterAdd = await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('projects-list') || {}).textContent || ''; return t.includes('Beta 项目') ? t : null; })()`),
      12000,
      "登记后列表出现 Beta",
    );
    const regCall = mock.state.calls.find((c) => c.path === "/api/siqqis/subrepos/register" && c.method === "POST");
    if (afterAdd.includes("Beta 项目") && regCall && regCall.body.path === "D:/work/beta" && regCall.body.id === "beta" && regCall.body.name === "Beta 项目" && regCall.body.kind === "agent_light" && regCall.body.tier === "light") {
      ok("1 项目登记：表单 → /api/siqqis/subrepos/register（path/id/name/kind/tier 全传）+ 自动脉动刷新");
    } else bad("1 项目登记不符", JSON.stringify(regCall && regCall.body));
    if (mock.state.calls.some((c) => c.path === "/api/siqqis/subrepos/pulse" && c.method === "POST")) ok("1 项目登记后自动触发脉动");
    else bad("1 项目登记后未触发脉动");

    // 重复 id 错误
    await cdp.evaluate(`(() => {
      document.getElementById('projects-path').value = 'D:/work/dup';
      document.getElementById('projects-id').value = 'dup';
      document.getElementById('projects-display-name').value = '';
      return true;
    })()`);
    await cdp.evaluate("document.getElementById('projects-add').click(); true");
    const errStatus = await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('projects-status') || {}).textContent || ''; return t.includes('登记失败') && t.includes('id 已存在') ? t : null; })()`),
      8000,
      "登记失败提示",
    );
    if (errStatus.includes("id 已存在: dup")) ok("1 项目错误：重复 id 诚实显示「登记失败：id 已存在: dup」");
    else bad("1 项目错误文案不符", errStatus.slice(0, 160));

    // 两次点击移除 beta
    const removeBefore = mock.state.calls.filter((c) => c.path === "/api/siqqis/subrepos/remove").length;
    await cdp.evaluate(`(() => {
      const row = [...document.querySelectorAll('#projects-list .projects-row')].find((r) => (r.textContent || '').includes('Beta 项目'));
      const btn = row && row.querySelector('.projects-row-actions button');
      if (btn) btn.click();
      return !!btn;
    })()`);
    const armedText = await waitFor(
      () => cdp.evaluate(`(() => {
        const row = [...document.querySelectorAll('#projects-list .projects-row')].find((r) => (r.textContent || '').includes('Beta 项目'));
        const btn = row && row.querySelector('.projects-row-actions button');
        return btn && btn.textContent.includes('再点确认移除') ? btn.textContent : null;
      })()`),
      5000,
      "移除按钮进入待确认",
    );
    if (armedText.includes("再点确认移除") && mock.state.calls.filter((c) => c.path === "/api/siqqis/subrepos/remove").length === removeBefore) {
      ok("1 项目移除：第一次点击转为「再点确认移除」，未发请求");
    } else bad("1 项目移除首次点击异常", `armed=${armedText} delta=${mock.state.calls.filter((c) => c.path === "/api/siqqis/subrepos/remove").length - removeBefore}`);
    await cdp.evaluate(`(() => {
      const row = [...document.querySelectorAll('#projects-list .projects-row')].find((r) => (r.textContent || '').includes('Beta 项目'));
      const btn = row && row.querySelector('.projects-row-actions button');
      if (btn) btn.click();
      return !!btn;
    })()`);
    const gone = await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('projects-list') || {}).textContent || ''; return t.includes('Alpha 项目') && !t.includes('Beta 项目') ? t : null; })()`),
      12000,
      "移除后列表刷新",
    );
    const removeCall = mock.state.calls.find((c) => c.path === "/api/siqqis/subrepos/remove" && c.method === "POST");
    if (gone.includes("Alpha 项目") && removeCall && removeCall.body.id === "beta") ok("1 项目移除：第二次点击 → /api/siqqis/subrepos/remove（id=beta）→ 列表消失");
    else bad("1 项目移除链路不符", JSON.stringify(removeCall && removeCall.body));

    await cdp.evaluate("document.getElementById('projects-close').click(); true");

    // ── 2：知识面板（合并：总览/记忆/图谱）→ 记忆编辑/更新/删除 ──
    await cdp.evaluate("document.getElementById('rail-knowledge').click(); true");
    const overviewText = await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('knowledge-overview') || {}).textContent || ''; return t.includes('记忆池') && t.includes('生命周期') && t.includes('9D 记忆') ? t : null; })()`),
      10000,
      "知识总览首屏",
    );
    if (overviewText.includes("知识图谱") && overviewText.includes("状态概览") && overviewText.includes("尚未接入")) {
      ok("2 知识总览：合并面板默认总览展示 记忆池/知识图谱/生命周期/9D 尚未接入/状态概览");
    } else bad("2 知识总览渲染不符", overviewText.slice(0, 200));
    await cdp.evaluate("document.getElementById('knowledge-tab-memory').click(); true");
    await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('memory-list') || {}).textContent || ''; return t.includes('旧标题') ? t : null; })()`),
      10000,
      "记忆分栏首屏",
    );
    await cdp.evaluate(`(() => {
      const item = [...document.querySelectorAll('#memory-list .memory-item')].find((r) => (r.textContent || '').includes('旧标题'));
      const btn = item && [...item.querySelectorAll('.memory-item-actions button')].find((b) => b.textContent.trim() === '编辑');
      if (btn) btn.click();
      return !!btn;
    })()`);
    const editPrefill = await waitFor(
      () => cdp.evaluate(`(() => {
        const out = {
          title: document.getElementById('memory-title').value,
          content: document.getElementById('memory-content').value,
          kind: document.getElementById('memory-kind').value,
          tags: document.getElementById('memory-tags').value,
          scope: document.getElementById('memory-add-scope').value,
          btn: (document.getElementById('memory-add') || {}).textContent,
          hint: !document.getElementById('memory-edit-hint').hidden,
        };
        return out.title === '旧标题' && out.content === '旧内容' && out.kind === 'note' && out.tags.includes('t1') && out.btn.includes('更新记忆') && out.hint ? out : null;
      })()`),
      6000,
      "编辑预填",
    );
    if (editPrefill.title === "旧标题" && editPrefill.content === "旧内容" && editPrefill.kind === "note" && editPrefill.tags.includes("t1") && editPrefill.btn.includes("更新记忆") && editPrefill.hint) {
      ok("2 记忆编辑：点击编辑预填标题/内容/类型/标签/范围，按钮切「更新记忆」+ 提示可见");
    } else bad("2 记忆编辑预填不符", JSON.stringify(editPrefill));

    await cdp.evaluate(`(() => {
      document.getElementById('memory-title').value = '新标题';
      document.getElementById('memory-content').value = '新内容';
      document.getElementById('memory-tags').value = 'a, b';
      document.getElementById('memory-add').click();
      return true;
    })()`);
    const updated = await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('memory-list') || {}).textContent || ''; return t.includes('新标题') && t.includes('新内容') ? t : null; })()`),
      10000,
      "更新后列表刷新",
    );
    const updCall = mock.state.calls.find((c) => c.path === "/api/siqqis/memory/update" && c.method === "POST");
    if (updated.includes("新标题") && updCall && updCall.body.id === "mem_1" && updCall.body.title === "新标题" && updCall.body.content === "新内容" && Array.isArray(updCall.body.tags) && updCall.body.tags.join(",") === "a,b") {
      ok("2 记忆更新：POST /api/siqqis/memory/update（id=mem_1 + 标题/内容/标签）→ 列表刷新");
    } else bad("2 记忆更新链路不符", JSON.stringify(updCall && updCall.body));

    const delBefore = mock.state.calls.filter((c) => c.path === "/api/siqqis/memory/delete").length;
    await cdp.evaluate(`(() => {
      const item = [...document.querySelectorAll('#memory-list .memory-item')].find((r) => (r.textContent || '').includes('新标题'));
      const btn = item && [...item.querySelectorAll('.memory-item-actions button')].find((b) => b.textContent.includes('删除'));
      if (btn) btn.click();
      return !!btn;
    })()`);
    const delArmed = await waitFor(
      () => cdp.evaluate(`(() => {
        const item = [...document.querySelectorAll('#memory-list .memory-item')].find((r) => (r.textContent || '').includes('新标题'));
        const btn = item && [...item.querySelectorAll('.memory-item-actions button')].find((b) => b.textContent.includes('删除'));
        return btn && btn.textContent.includes('再点确认删除') ? btn.textContent : null;
      })()`),
      5000,
      "删除按钮进入待确认",
    );
    if (delArmed.includes("再点确认删除") && mock.state.calls.filter((c) => c.path === "/api/siqqis/memory/delete").length === delBefore) {
      ok("2 记忆删除：第一次点击转为「再点确认删除」，未发请求");
    } else bad("2 记忆删除首次点击异常", `armed=${delArmed}`);
    await cdp.evaluate(`(() => {
      const item = [...document.querySelectorAll('#memory-list .memory-item')].find((r) => (r.textContent || '').includes('新标题'));
      const btn = item && [...item.querySelectorAll('.memory-item-actions button')].find((b) => b.textContent.includes('删除'));
      if (btn) btn.click();
      return !!btn;
    })()`);
    const memEmpty = await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('memory-list') || {}).textContent || ''; return t.includes('暂无记忆') ? t : null; })()`),
      10000,
      "删除后列表空态",
    );
    const delCall = mock.state.calls.find((c) => c.path === "/api/siqqis/memory/delete" && c.method === "POST");
    if (memEmpty.includes("暂无记忆") && delCall && delCall.body.id === "mem_1") ok("2 记忆删除：第二次点击 → /api/siqqis/memory/delete（id=mem_1）→ 空态");
    else bad("2 记忆删除链路不符", JSON.stringify(delCall && delCall.body));

    await cdp.evaluate("document.getElementById('knowledge-tab-kg').click(); true");
    await waitFor(
      () => cdp.evaluate(`(() => { const t = (document.getElementById('kg-list') || {}).textContent || ''; return t.includes('demo.py') ? t : null; })()`),
      10000,
      "图谱分栏首屏",
    );
    await cdp.evaluate(`(() => {
      const row = [...document.querySelectorAll('#kg-list .kg-item')].find((r) => (r.textContent || '').includes('demo.py'));
      if (row) row.click();
      return !!row;
    })()`);
    const detail1 = await waitFor(
      () => cdp.evaluate(`(() => {
        const d = document.getElementById('kg-detail');
        if (!d || d.hidden) return null;
        const t = d.textContent || '';
        return t.includes('demo.py') && t.includes('归属') && t.includes('核心模块') && t.includes('关联') ? t : null;
      })()`),
      10000,
      "节点详情渲染",
    );
    if (detail1.includes("关联") && detail1.includes("归属") && detail1.includes("核心模块") && detail1.includes("engine/demo.py")) {
      ok("3 知识详情：点击节点 → 节点/位置/关联关系与邻居可见");
    } else bad("3 知识详情不符", detail1.slice(0, 200));

    await cdp.evaluate(`(() => {
      const btn = document.querySelector('#kg-detail .kg-edge-btn');
      if (btn) btn.click();
      return !!btn;
    })()`);
    const detail2 = await waitFor(
      () => cdp.evaluate(`(() => {
        const d = document.getElementById('kg-detail');
        if (!d || d.hidden) return null;
        const title = ((d.querySelector('.kg-detail-title') || {}).textContent || '');
        const t = d.textContent || '';
        return title.includes('核心模块') && t.includes('被关联') && t.includes('demo.py') ? t : null;
      })()`),
      10000,
      "邻居跳转详情",
    );
    const nodeCalls = mock.state.calls.filter((c) => c.path === "/api/siqqis/kg/node");
    if (detail2.includes("核心模块") && nodeCalls.length >= 2 && nodeCalls[0].url.includes("code%3Ademo.py") && nodeCalls[1].url.includes("module%3Am")) {
      ok("3 知识跳转：点击关联邻居 → 拉取模块详情（被关联回到 demo.py）");
    } else bad("3 知识跳转链路不符", JSON.stringify(nodeCalls.map((c) => c.url)));

    await cdp.evaluate("document.querySelector('#kg-detail .kg-detail-close').click(); true");
    const closed = await waitFor(
      () => cdp.evaluate("(() => { const d = document.getElementById('kg-detail'); return d && d.hidden ? true : null; })()"),
      5000,
      "关闭节点详情",
    );
    if (closed) ok("3 知识详情关闭：详情隐藏，列表保留");
    else bad("3 知识详情关闭失败");

    await cdp.evaluate("document.getElementById('knowledge-close').click(); true");
    const knowledgeClosed = await waitFor(
      () => cdp.evaluate("(() => { const p = document.getElementById('knowledge-panel'); return p && p.hidden && !p.classList.contains('open') ? true : null; })()"),
      5000,
      "关闭知识面板",
    );
    if (knowledgeClosed) ok("3 知识面板关闭：合并面板整体关闭");
    else bad("3 知识面板关闭失败");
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

  console.log(fail === 0 ? "[panels] RESULT PASS" : `[panels] RESULT FAIL (${fail})`);
  process.exit(fail === 0 ? 0 : 1);
}

main().catch((err) => {
  stopApp();
  console.error("执行异常", err);
  process.exit(1);
});
