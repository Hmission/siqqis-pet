// 具身桥 W8 真机门：mock siqqis firewall/situation → 真启 Electron 桌宠 → 攻性防壁面板 + 暴露面收口。
// 断言：/api/pet/home-guard 归一；快照 capabilities.home_guard；rail 仅 5 个具身入口（待办/邮件/对话/防壁/成长）；
// 态势/记忆/复盘 rail 与面板 DOM 已移除；攻性防壁面板结论/图谱/控制台/敲门/边界 + 中文标签；quiet 态；
// 图形化布防图谱点击→确认条→确认→执行→刷新；档位步进取消/确认；不可达/关闭诚实、零请求。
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

const FIREWALL_UNKNOWN = {
  schema: "siqqis_core.firewall.situation.v1",
  verdict: "unknown",
  security_verdict: "unknown",
  summary_cn: "攻性防壁 · 未知",
  posture_level: "off",
  posture: "all_disabled",
  layers_on: 0,
  layers_total: 8,
  live_on: 0,
  stranger_attempts: { honey_triggered_24h: 0, data_quality: "ok", window: "sampled_tail_24h" },
  emergency_state: { kill_signal_active: false, env_master_off: false },
  control: { available: false, reason: "admin_token_not_configured" },
  external_edge: { status: "unknown", reason: "nginx_frpc_not_observed_by_this_process" },
};
const FIREWALL_QUIET = {
  schema: "siqqis_core.firewall.situation.v1",
  verdict: "quiet",
  summary_cn: "攻性防壁 · 安静",
  posture_level: "high",
  configured_on: 8,
  configured_total: 8,
  configured_posture_level: "high",
  layers_on: 8,
  layers_total: 8,
  live_on: 6,
  detector: { verdict: "quiet", reason: null, data_quality: "ok", freshness: { state: "fresh", age_sec: 5 } },
  stranger_attempts: {
    honey_triggered: 3, honey_triggered_24h: 3, synthetic_excluded: 1, data_quality: "ok", window: "sampled_tail_24h",
    by_type: { banner_served: 1, honey_triggered: 2 },
    recent_events: [
      { ts: "2026-12-27T00:00:00Z", type: "banner_served", path: "/.env", method: "GET", decoy_kind: "fake_env" },
      { ts: "2026-12-27T00:01:00Z", type: "honey_triggered", path: "/api/honey/free-login", method: "POST", trap_kind: "invisible_button_free_login" },
    ],
    latest_event_ts: "2026-12-27T00:01:00Z",
  },
  emergency_state: { kill_signal_active: false, env_master_off: false, signal_mtime: null, data_quality: "ok" },
  control: { available: true, reason: null, auth: "bearer_admin_token+short_lived_confirm_token", confirm_ttl_sec: 120, token_source: "env" },
  external_edge: { status: "quiet", reason: null },
  arsenal: {
    loaded: true,
    data_quality: "ok",
    posture: "full",
    configured_on: 8,
    configured_total: 8,
    configured_posture: "full",
    configured_posture_level: "high",
    layers_on: 8,
    layers_total: 8,
    live_on: 6,
    weapons: {
      on: 7,
      total: 7,
      items: {
        eggshell: { enabled: true, effective_enabled: true, state: "live", note: "边界防护", impl: "i.py" },
        detector: { enabled: true, effective_enabled: true, state: "live", note: "威胁检测", impl: "i.py" },
        honeytrap: { enabled: true, effective_enabled: true, state: "live", note: "蜜罐", impl: "i.py" },
        semantic_guard: { enabled: true, effective_enabled: true, state: "live", note: "语义守卫", impl: "i.py" },
        immune_learner: { enabled: true, effective_enabled: true, state: "live", note: "免疫学习", impl: "i.py" },
        control_plane: { enabled: true, effective_enabled: true, state: "live", note: "控制中枢", impl: "i.py" },
        observability: { enabled: true, effective_enabled: true, state: "live", note: "观测面", impl: "i.py" },
      },
    },
    deception: { on: 1, total: 1, items: { deception: { enabled: true, effective_enabled: true, state: "live", note: "伪装", impl: "i.py" } } },
    skill_counterattack: { on: 0, total: 0, items: {} },
  },
};
FIREWALL_QUIET.boundary = {
  slot: "eggshell", enabled: true, effective_enabled: true, state: "running", configured: true, implemented: true,
  mounted: true, running: true, observed: false, data_quality: "ok", freshness: { state: "fresh", age_sec: 5 },
  note: "边界防护", mode: "shadow", forms_loaded: true, forms_status: "ok", forms_reason: null,
  forms: {
    input_sanitizer: { enabled: true, mode: "shadow" }, security_headers: { enabled: true, mode: "enforce" },
    csrf_guard: { enabled: true, mode: "shadow" }, brute_force_guard: { enabled: true, mode: "shadow" },
    request_body_guard: { enabled: true, mode: "shadow" }, ssrf_guard: { enabled: true, mode: "shadow" },
  },
};
FIREWALL_QUIET.offensive_configured_on = 7;
FIREWALL_QUIET.offensive_configured_total = 7;
FIREWALL_QUIET.offensive_configured_posture_level = "high";
FIREWALL_QUIET.offensive_layers_on = 7;
FIREWALL_QUIET.offensive_layers_total = 7;
FIREWALL_QUIET.control.recent_actions = ["2026-12-27T00:00:00Z  DEPLOY weapons source=api"];
FIREWALL_QUIET.control.checks = [
  { id: "arsenal_config", label: "防壁配置可读", ok: true, detail: "arsenal.runtime.yaml" },
  { id: "eggshell_config", label: "蛋壳六式配置", ok: true, detail: "shadow" },
  { id: "eggshell_secret", label: "CSRF 本机密钥", ok: true, detail: "file" },
  { id: "detector_verdict", label: "探测器判词文件", ok: true, detail: "present" },
  { id: "runtime_mount", label: "运行态挂载证据", ok: true, detail: "control_plane, eggshell, observability" },
  { id: "control_token", label: "控制令牌", ok: true, detail: "env" },
];
for (const cat of ["weapons", "deception", "skill_counterattack"]) {
  for (const it of Object.values(((FIREWALL_QUIET.arsenal[cat] || {}).items) || {})) {
    Object.assign(it, { configured: true, implemented: true, mounted: true, running: true, observed: false, data_quality: "ok", freshness: { state: "fresh", age_sec: 5 } });
  }
}
for (const k of ["boundary", "offensive_configured_on", "offensive_configured_total", "offensive_configured_posture_level", "offensive_layers_on", "offensive_layers_total"]) {
  FIREWALL_QUIET.arsenal[k] = k === "boundary" ? FIREWALL_QUIET.boundary : FIREWALL_QUIET[k];
}

function startMock() {
  const state = { calls: [], firewall: FIREWALL_UNKNOWN, controlCalls: [] };
  const server = http.createServer((req, res) => {
    let raw = "";
    req.on("data", (c) => (raw += c));
    req.on("end", () => {
      state.calls.push(req.url);
      let body = null;
      try { body = raw ? JSON.parse(raw) : null; } catch {}
      const send = (code, payload) => {
        const buf = Buffer.from(JSON.stringify(payload), "utf8");
        res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
        res.end(buf);
      };
      const url = req.url.split("?")[0];
      if (url === "/api/siqqis/firewall/situation") return send(200, state.firewall);
      if (url === "/api/siqqis/firewall/control/confirm" || url === "/api/siqqis/firewall/control/apply") {
        state.controlCalls.push({ url, body, authorization: req.headers.authorization || "" });
        if (req.headers.authorization !== "Bearer test-fw-token") return send(401, { detail: "invalid_admin_token" });
        if (url.endsWith("/confirm")) return send(200, { confirm_token: `ct-${state.controlCalls.length}`, expires_in: 120, action: body });
        const fw = state.firewall;
        const arsenal = fw.arsenal || {};
        const recalc = () => {
          const wItems = ((arsenal.weapons || {}).items) || {};
          const dItems = ((arsenal.deception || {}).items) || {};
          const allEntries = [...Object.entries(wItems), ...Object.entries(dItems)];
          const offEntries = allEntries.filter(([n]) => n !== "eggshell");
          const cfgAll = allEntries.filter(([, x]) => x.enabled === true).length;
          const cfgOff = offEntries.filter(([, x]) => x.enabled === true).length;
          const effAll = allEntries.filter(([, x]) => x.effective_enabled === true).length;
          const effOff = offEntries.filter(([, x]) => x.effective_enabled === true).length;
          const lvlOf = (n, t) => (n === 0 ? "off" : t > 0 && n >= t ? "high" : "std");
          const postOf = (n, t) => (n === 0 ? "all_disabled" : t > 0 && n >= t ? "full" : "partial");
          fw.configured_on = cfgAll; fw.configured_total = allEntries.length;
          fw.configured_posture = postOf(cfgAll, allEntries.length); fw.configured_posture_level = lvlOf(cfgAll, allEntries.length);
          fw.layers_on = effAll; fw.layers_total = allEntries.length;
          fw.posture = postOf(effAll, allEntries.length); fw.posture_level = lvlOf(effAll, allEntries.length);
          fw.offensive_configured_on = cfgOff; fw.offensive_configured_total = offEntries.length;
          fw.offensive_configured_posture = postOf(cfgOff, offEntries.length); fw.offensive_configured_posture_level = lvlOf(cfgOff, offEntries.length);
          fw.offensive_layers_on = effOff; fw.offensive_layers_total = offEntries.length;
          Object.assign(arsenal, {
            configured_on: fw.configured_on, configured_total: fw.configured_total,
            configured_posture: fw.configured_posture, configured_posture_level: fw.configured_posture_level,
            layers_on: fw.layers_on, layers_total: fw.layers_total, posture: fw.posture,
            offensive_configured_on: fw.offensive_configured_on, offensive_configured_total: fw.offensive_configured_total,
            offensive_configured_posture: fw.offensive_configured_posture, offensive_configured_posture_level: fw.offensive_configured_posture_level,
            offensive_layers_on: fw.offensive_layers_on, offensive_layers_total: fw.offensive_layers_total,
          });
          const egg = wItems.eggshell || {};
          const eggOn = egg.enabled === true;
          fw.boundary = Object.assign({}, fw.boundary || {}, {
            enabled: eggOn, configured: eggOn, effective_enabled: egg.effective_enabled === true,
            state: egg.state || (eggOn ? "running" : "disabled"),
            mode: eggOn ? ((fw.boundary && fw.boundary.mode && fw.boundary.mode !== "disabled") ? fw.boundary.mode : "shadow") : "disabled",
          });
          arsenal.boundary = fw.boundary;
          if (arsenal.weapons) arsenal.weapons.on = Object.values(wItems).filter((x) => x.effective_enabled === true).length;
          if (arsenal.deception) arsenal.deception.on = Object.values(dItems).filter((x) => x.effective_enabled === true).length;
        };
        const pushLog = (line) => {
          if (fw.control && typeof fw.control === "object") {
            if (!Array.isArray(fw.control.recent_actions)) fw.control.recent_actions = [];
            fw.control.recent_actions.push(line);
          }
        };
        if (body && body.action === "set_weapon" && body.weapon) {
          const it = (arsenal.weapons && arsenal.weapons.items && arsenal.weapons.items[body.weapon]) || (arsenal.deception && arsenal.deception.items && arsenal.deception.items[body.weapon]);
          if (it) {
            it.enabled = body.enabled === true;
            it.configured = it.enabled;
            it.effective_enabled = it.enabled;
            it.running = it.enabled;
            it.state = it.enabled ? "live" : "disabled";
            recalc();
            pushLog(`2026-12-27T00:00:01Z  ${it.enabled ? "ENABLE" : "DISABLE"}  ${body.weapon}  source=api`);
            return send(200, { ok: true, message: `${it.enabled ? "enabled" : "disabled"} ${body.weapon}` });
          }
        }
        if (body && body.action === "teardown") {
          if (arsenal.weapons) for (const it of Object.values(arsenal.weapons.items || {})) { it.enabled = false; it.configured = false; it.effective_enabled = false; it.running = false; it.state = "disabled"; }
          if (arsenal.deception) for (const it of Object.values(arsenal.deception.items || {})) { it.enabled = false; it.configured = false; it.effective_enabled = false; it.running = false; it.state = "disabled"; }
          recalc();
          pushLog("2026-12-27T00:00:02Z  TEARDOWN weapons.*  source=api");
          return send(200, { ok: true, message: "disabled 8 weapons" });
        }
        if (body && (body.action === "deploy" || body.action === "deploy_full")) {
          const full = body.action === "deploy_full";
          const setSlot = (cat, name, en, eff) => {
            const it = arsenal[cat] && arsenal[cat].items && arsenal[cat].items[name];
            if (!it) return;
            it.enabled = en; it.configured = en; it.effective_enabled = eff; it.running = en && eff;
            it.state = eff ? "live" : en ? "mounted" : "disabled";
          };
          for (const n of ["eggshell", "detector", "honeytrap", "semantic_guard", "immune_learner", "control_plane", "observability"]) {
            const en = full ? true : !["honeytrap", "semantic_guard"].includes(n);
            const eff = en && ["eggshell", "control_plane", "observability"].includes(n);
            setSlot("weapons", n, en, eff);
          }
          setSlot("deception", "deception", full, false);
          recalc();
          pushLog(`2026-12-27T00:00:03Z  ${full ? "DEPLOY_FULL" : "DEPLOY"}  weapons.*  source=api`);
          return send(200, { ok: true, message: `deploy${full ? "_full" : ""} enabled ${full ? 3 : 5} slots` });
        }
        if (body && body.action === "reset_defaults") {
          for (const it of Object.values((arsenal.weapons || {}).items || {})) { it.enabled = false; it.configured = false; it.effective_enabled = false; it.running = false; it.state = "disabled"; }
          for (const it of Object.values((arsenal.deception || {}).items || {})) { it.enabled = false; it.configured = false; it.effective_enabled = false; it.running = false; it.state = "disabled"; }
          const egg = arsenal.weapons && arsenal.weapons.items && arsenal.weapons.items.eggshell;
          if (egg) { egg.enabled = true; egg.configured = true; egg.effective_enabled = true; egg.running = true; egg.state = "running"; }
          recalc();
          pushLog("2026-12-27T00:00:04Z  RESET_DEFAULTS  source=api");
          return send(200, { ok: true, message: "factory defaults restored (boundary shadow on; offensive weapons off)" });
        }
        return send(200, { ok: true, message: `${body && body.action ? body.action : "ok"} accepted` });
      }
      if (url === "/api/siqqis/skyeye") {
        return send(200, { governance: { score: 95, passed: 46, failed: 1, total: 55 }, nine_chains: { intelligence: { score: 98, blind: false } }, bridges: { healthy: 5, total: 6 }, daemon: { status: "running" }, inbox_pending: 6, hotspots: [] });
      }
      if (url === "/api/siqqis/vitals") return send(200, { ecg: { bpm: 65, rhythm: "normal", source_age_sec: 10 }, freshness: { freshness_tier: "fresh" } });
      if (url.startsWith("/api/siqqis/outbox?")) {
        return send(200, { ok: true, view: "inbox", items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 }, config_enabled: false });
      }
      if (url === "/api/siqqis/outbox/stream") {
        res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8" });
        res.write('data: {"event":"ping"}\n\n');
        return;
      }
      if (url === "/api/siqqis/evolution/pending") return send(200, { ok: true, pending_count: 0, pending: [] });
      if (url === "/api/siqqis/observation") {
        return send(200, { channels: [{ id: "growth", status: "measured", value: { skill_tree: { total_score: 41.5, data_available: true }, thinking: { verdict: "active", nodes_total: 18 } } }] });
      }
      send(404, { ok: false });
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, state }));
  });
}

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "pet-homeguard-check-"));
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
    SIQQIS_FIREWALL_ADMIN_TOKEN: "test-fw-token",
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
  await waitFor(() => getJson(PORT, "/api/pet/home-guard").then((r) => r.status === 200 && r.data).catch(() => null), 60000, "pet 启动", 500);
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

    // ── A：API + 快照 ──
    const data = (await getJson(first.PORT, "/api/pet/home-guard")).data;
    if (
      data.ok === true && data.schema === "siqqis.pet.home_guard.v1" && data.state === "connected" &&
      data.verdict === "unknown" && data.summary === "攻性防壁 · 未知" &&
      data.posture_level === "off" && data.layers_on === 0 && data.layers_total === 8 &&
      data.honey_triggered_24h === 0 && data.control && data.control.available === false &&
      data.control.reason === "admin_token_not_configured" && data.arsenal === null && data.detector === null
    ) {
      ok("A 连通：/api/pet/home-guard 归一（未设防 0/8 · 敲门 0 · 控制未开放）");
    } else bad("A /api/pet/home-guard 不符", JSON.stringify(data).slice(0, 300));

    const snap = (await getJson(first.PORT, "/api/pet/embodiment")).data;
    const caps = snap.capabilities || {};
    if (caps.home_guard && caps.home_guard.available === true && caps.home_guard.verdict === "unknown" && caps.home_guard.summary === "攻性防壁 · 未知") {
      ok("A 快照：capabilities.home_guard 汇总正确");
    } else bad("A 快照 home_guard 不符", JSON.stringify(caps.home_guard));
    if (!("mind" in caps) && !("evolution" in caps)) ok("A 快照：已撤下的 mind/evolution 不再出现");
    else bad("A 快照仍含已撤下能力", Object.keys(caps).join(","));

    // ── B：DOM 收口 + 攻性防壁面板（未知态：只读诚实 + 控制不可用） ──
    const cdp = await attachCdp(first.PORT, first.DBG);
    const dom = await cdp.evaluate(`(() => ({
      hasTodos: !!document.getElementById('rail-todos'), hasInbox: !!document.getElementById('rail-inbox'),
      hasChat: !!document.getElementById('rail-chat'), hasGuard: !!document.getElementById('rail-homeguard'),
      hasGrowth: !!document.getElementById('rail-growth'),
      hasOld: !!document.getElementById('rail-situation') || !!document.getElementById('rail-mind') || !!document.getElementById('rail-evolution'),
      hasOldPanels: !!document.getElementById('situation-panel') || !!document.getElementById('mind-panel') || !!document.getElementById('evolution-panel'),
      railGuardText: ((document.getElementById('rail-homeguard') || {}).textContent || '').trim(),
      railGuardTitle: (document.getElementById('rail-homeguard') || {}).title || '',
      guardAria: document.getElementById('homeguard-panel') ? document.getElementById('homeguard-panel').getAttribute('aria-label') : '',
      guardHead: ((document.querySelector('#homeguard-panel .homeguard-head h3') || {}).textContent || ''),
    }))()`);
    if (dom.hasTodos && dom.hasInbox && dom.hasChat && dom.hasGuard && dom.hasGrowth && !dom.hasOld && !dom.hasOldPanels) {
      ok("B 收口：具身入口=待办/邮件/对话/防壁/成长；态势/记忆/复盘入口与面板已全删");
    } else bad("B 收口 DOM 不符", JSON.stringify(dom));
    if (dom.railGuardText === "防壁" && dom.railGuardTitle.includes("攻性防壁") && dom.guardAria === "攻性防壁" && dom.guardHead.includes("攻性防壁")) {
      ok("B 改名：左栏=防壁 · 面板/标题=攻性防壁");
    } else bad("B 改名不符", JSON.stringify({ rail: dom.railGuardText, title: dom.railGuardTitle, aria: dom.guardAria, head: dom.guardHead }));

    await cdp.evaluate("document.getElementById('rail-homeguard').click(); true");
    await waitFor(() => cdp.evaluate("document.getElementById('homeguard-panel').classList.contains('open')"), 8000, "攻性防壁面板打开");
    const panel = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const body = document.getElementById('homeguard-body');
          if (!body) return null;
          const text = body.textContent || '';
          const blocks = [...body.querySelectorAll('.mind-block-title')].map((e) => e.textContent);
          const levels = [...body.querySelectorAll('.homeguard-level')];
          const nodes = [...body.querySelectorAll('svg g[data-weapon]')];
          const verdict = (document.getElementById('homeguard-verdict') || {}).textContent || '';
          return verdict.includes('攻性防壁 · 未知') && text.includes('当前：拆除')
            ? { text, blocks, verdict, levels: levels.length, disabledLevels: levels.filter((b) => b.disabled).length, nodes: nodes.length }
            : null;
        })()`),
      10000,
      "攻性防壁面板内容渲染",
    );
    const need = ["攻性防壁布防图谱", "攻性防壁控制台", "敲门记录", "应急与边界"];
    if (
      need.every((b) => panel.blocks.includes(b)) &&
      panel.text.includes("攻性已部署 0 / 0") && panel.text.includes("0 次") &&
      panel.text.includes("未配置管理员令牌") && panel.text.includes("本进程未观测到外沿") &&
      panel.text.includes("布防配置不可用") &&
      panel.levels === 3 && panel.disabledLevels === 3 && panel.nodes === 0
    ) {
      ok("B 渲染：四块齐（图谱/控制台/敲门/边界，无冗余结论卡）+ 头部态势芯片 + 控制不可用时档位全禁用、不画合成图");
    } else bad("B 面板内容不符", JSON.stringify({ blocks: panel.blocks, levels: panel.levels, disabledLevels: panel.disabledLevels, nodes: panel.nodes, sample: panel.text.slice(0, 260) }));

    // ── C：quiet 态 + 图形化交互全生命周期（节点开关 → 确认 → 执行 → 刷新；档位取消/确认） ──
    mock.state.firewall = FIREWALL_QUIET;
    mock.state.controlCalls = [];
    await cdp.evaluate("document.getElementById('rail-homeguard').click(); true");
    await waitFor(() => cdp.evaluate("!document.getElementById('homeguard-panel').classList.contains('open')"), 4000, "关闭攻性防壁面板");
    await cdp.evaluate("document.getElementById('rail-homeguard').click(); true");
    const quiet = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const body = document.getElementById('homeguard-body');
          if (!body) return null;
          const t = body.textContent || '';
          const nodes = body.querySelectorAll('svg g[data-weapon]').length;
          const fiveRows = body.querySelectorAll('.homeguard-five-row').length;
          return t.includes('安静') && t.includes('全员设防') && nodes === 7 && t.includes('边界盾 · Eggshell') && t.includes('影子模式') && t.includes('攻性已部署 7 / 7') && t.includes('运行自检 6 / 6') && fiveRows === 8 && t.includes('来源分布') && t.includes('最近敲门明细') && t.includes('最近敲门审计') && t.includes('外沿（nginx/frpc）未观测')
            ? { text: t, nodes, fiveRows, svg: !!body.querySelector('svg'), levels: body.querySelectorAll('.homeguard-level').length } : null;
        })()`),
      10000,
      "quiet 态图谱渲染",
    );
    if (quiet.text.includes("7 / 7") && quiet.text.includes("3 次") && quiet.text.includes("环境变量 SIQQIS_FIREWALL_ADMIN_TOKEN") && quiet.svg && quiet.levels === 3) {
      ok("C quiet：安静 / 全员设防 / 攻性 7/7 / 边界盾影子 / 7 节点图谱 / 五态 8 行 / 自检 6/6 / 3 档 / 令牌来源可见");
    } else bad("C quiet 渲染不符", JSON.stringify({ nodes: quiet.nodes, fiveRows: quiet.fiveRows, levels: quiet.levels, sample: quiet.text.slice(0, 260) }));

    const readability = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const body = document.getElementById('homeguard-body');
          if (!body) return null;
          const alpha = (c) => { const m = /rgba?\\(([^)]+)\\)/.exec(c || ''); if (!m) return 1; const p = m[1].split(',').map(Number); return p.length === 4 ? p[3] : 1; };
          const bg = (sel) => { const el = document.querySelector(sel); return el ? getComputedStyle(el).backgroundColor : null; };
          const hexSum = (c) => { const m = /rgba?\\(([^)]+)\\)/.exec(c || ''); if (!m) return null; return m[1].split(',').slice(0, 3).map(Number).reduce((a, b) => a + b, 0); };
          const themes = ['star-sea', 'moon', 'crimson'];
          const perTheme = {};
          for (const t of themes) {
            document.body.dataset.theme = t;
            const card = bg('#homeguard-panel .homeguard-card');
            const block = bg('#homeguard-body .mind-block');
            const level = bg('#homeguard-body .homeguard-level');
            perTheme[t] = { cardA: alpha(card), blockA: alpha(block), levelA: alpha(level) };
          }
          document.body.dataset.theme = 'star-sea';
          const graph = bg('#homeguard-body .homeguard-graph-box');
          const box = document.querySelector('#homeguard-body .homeguard-graph-box');
          const br = box ? box.getBoundingClientRect() : null;
          const labels = [...body.querySelectorAll('svg g[data-weapon] text:last-of-type')].map((el) => {
            const r = el.getBoundingClientRect();
            return { t: el.textContent, l: r.left, r: r.right, tp: r.top, b: r.bottom, fs: parseFloat(getComputedStyle(el).fontSize) };
          });
          let overlap = 0;
          for (let i = 0; i < labels.length; i++) {
            for (let j = i + 1; j < labels.length; j++) {
              const a = labels[i];
              const b = labels[j];
              const x = Math.min(a.r, b.r) - Math.max(a.l, b.l);
              const y = Math.min(a.b, b.b) - Math.max(a.tp, b.tp);
              if (x > 2 && y > 2) overlap++;
            }
          }
          const outOfBox = br ? labels.filter((a) => a.l < br.left - 1 || a.r > br.right + 1 || a.tp < br.top - 1 || a.b > br.bottom + 1).length : 0;
          return {
            themes: perTheme,
            graphA: alpha(graph),
            graphSum: hexSum(graph),
            labels: labels.length,
            labelFont: labels[0] ? labels[0].fs : 0,
            overlap,
            outOfBox,
            titleCount: (body.textContent.match(/攻性防壁布防图谱/g) || []).length,
          };
        })()`),
      10000,
      "视觉可读性探针",
    );
    const solid = ["star-sea", "moon", "crimson"].every((t) => readability.themes[t].cardA === 1 && readability.themes[t].blockA === 1 && readability.themes[t].levelA === 1);
    if (solid && readability.graphA === 1 && readability.graphSum != null && readability.graphSum < 200 && readability.labels === 7 && readability.labelFont >= 13 && readability.overlap === 0 && readability.outOfBox === 0 && readability.titleCount === 1) {
      ok(`C 视觉：三主题卡/内块/档位全实色 · 图谱深色不透明(rgb和${readability.graphSum}) · 7 标签字号${readability.labelFont}px 无重叠/不越界 · 标题不重复`);
    } else bad("C 视觉可读性不符", JSON.stringify(readability));

    const clickedNode = await cdp.evaluate(`(() => {
      const g = document.querySelector('#homeguard-body svg g[data-weapon="detector"]');
      if (!g) return false;
      g.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      return true;
    })()`);
    if (!clickedNode) bad("C 节点点击：未找到 detector 节点");
    const confirmOpen = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const bar = document.getElementById('homeguard-confirm');
          const txt = (document.getElementById('homeguard-confirm-text') || {}).textContent || '';
          return bar && !bar.hidden && txt.includes('关闭武器：威胁检测') ? txt : null;
        })()`),
      6000,
      "节点点击后确认条出现",
    );
    if (confirmOpen.includes("威胁检测") && confirmOpen.includes("确认后立即执行")) ok("C 节点点击：出现两段式确认条（关闭武器：威胁检测）");
    else bad("C 确认条文案不符", confirmOpen.slice(0, 160));

    if (mock.state.controlCalls.length !== 0) bad("C 确认前不应发控制请求", JSON.stringify(mock.state.controlCalls));
    await cdp.evaluate("document.getElementById('homeguard-confirm-ok').click(); true");
    const doneStatus = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const s = (document.getElementById('homeguard-status') || {}).textContent || '';
          return s.includes('已执行：关闭武器：威胁检测') ? s : null;
        })()`),
      8000,
      "节点开关执行状态",
    );
    if (doneStatus.includes("disabled detector")) ok("C 节点执行：状态显示已执行 + 上游 message");
    else bad("C 节点执行状态缺 message", doneStatus.slice(0, 160));

    const cc = mock.state.controlCalls;
    const c0 = cc[0] || {};
    const c1 = cc[1] || {};
    if (
      cc.length === 2 &&
      c0.url === "/api/siqqis/firewall/control/confirm" && c1.url === "/api/siqqis/firewall/control/apply" &&
      c0.authorization === "Bearer test-fw-token" && c1.authorization === "Bearer test-fw-token" &&
      c0.body && c0.body.action === "set_weapon" && c0.body.weapon === "detector" && c0.body.enabled === false &&
      c1.body && c1.body.confirm_token === "ct-1" && c1.body.action === "set_weapon" && c1.body.weapon === "detector" && c1.body.enabled === false
    ) {
      ok("C 控制链路：confirm→apply 两段式 + Bearer 令牌 + 一次性 confirm_token 正确");
    } else bad("C 控制链路请求不符", JSON.stringify(cc));

    const refreshedNode = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const g = document.querySelector('#homeguard-body svg g[data-weapon="detector"]');
          return g && g.dataset.enabled === '0' && g.dataset.effective === '0' ? { enabled: g.dataset.enabled, effective: g.dataset.effective } : null;
        })()`),
      8000,
      "执行后图谱刷新",
    );
    if (refreshedNode.enabled === "0" && refreshedNode.effective === "0") ok("C 执行后刷新：detector 节点变为关闭/未生效");
    else bad("C 刷新节点状态不符", JSON.stringify(refreshedNode));

    // 档位步进：取消不发请求；确认后 teardown 生效
    const beforeStepper = mock.state.controlCalls.length;
    await cdp.evaluate(`(() => {
      const btn = document.querySelector('#homeguard-body .homeguard-level[data-level="off"]');
      if (btn) btn.click();
      return !!btn;
    })()`);
    const stepConfirm = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const bar = document.getElementById('homeguard-confirm');
          const txt = (document.getElementById('homeguard-confirm-text') || {}).textContent || '';
          return bar && !bar.hidden && txt.includes('布防档位：拆除') ? txt : null;
        })()`),
      6000,
      "档位拆除确认条",
    );
    if (stepConfirm.includes("拆除全部武器")) ok("C 档位：点击「拆除」出现二次确认条");
    else bad("C 档位确认文案不符", stepConfirm.slice(0, 160));
    await cdp.evaluate("document.getElementById('homeguard-confirm-cancel').click(); true");
    await waitFor(() => cdp.evaluate("document.getElementById('homeguard-confirm').hidden === true"), 4000, "取消确认条关闭");
    if (mock.state.controlCalls.length === beforeStepper) ok("C 档位取消：不发控制请求");
    else bad("C 档位取消仍发请求", `delta=${mock.state.controlCalls.length - beforeStepper}`);

    await cdp.evaluate(`(() => {
      const btn = document.querySelector('#homeguard-body .homeguard-level[data-level="off"]');
      if (btn) btn.click();
      return !!btn;
    })()`);
    await waitFor(() => cdp.evaluate("!document.getElementById('homeguard-confirm').hidden"), 4000, "档位拆除确认条再次出现");
    await cdp.evaluate("document.getElementById('homeguard-confirm-ok').click(); true");
    await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const s = (document.getElementById('homeguard-status') || {}).textContent || '';
          return s.includes('已执行：布防档位：拆除') ? s : null;
        })()`),
      8000,
      "档位拆除执行状态",
    );
    const stepperCalls = mock.state.controlCalls;
    const s0 = stepperCalls[2] || {};
    const s1 = stepperCalls[3] || {};
    if (
      stepperCalls.length === 4 &&
      s0.url === "/api/siqqis/firewall/control/confirm" && s0.body && s0.body.action === "teardown" &&
      s1.url === "/api/siqqis/firewall/control/apply" && s1.body && s1.body.action === "teardown" && s1.body.confirm_token === "ct-3"
    ) {
      ok("C 档位确认：teardown 经 confirm→apply 生效（confirm_token=ct-3）");
    } else bad("C 档位 teardown 请求不符", JSON.stringify(stepperCalls));
    const offState = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const t = (document.getElementById('homeguard-body') || {}).textContent || '';
          return t.includes('当前：拆除') ? t : null;
        })()`),
      8000,
      "拆除后档位刷新",
    );
    if (offState.includes("当前：拆除")) ok("C 档位执行后刷新：控制台显示当前拆除");
    else bad("C 拆除后状态不符", offState.slice(0, 160));

    // 部署 → 控制台按钮应切换到「部署」（回归用户反馈：点部署不切换）
    await cdp.evaluate(`(() => { const btn = document.querySelector('#homeguard-body .homeguard-level[data-level="std"]'); if (btn) btn.click(); return !!btn; })()`);
    const deployConfirm = await waitFor(
      () => cdp.evaluate(`(() => { const bar = document.getElementById('homeguard-confirm'); const txt = (document.getElementById('homeguard-confirm-text') || {}).textContent || ''; return bar && !bar.hidden && txt.includes('布防档位：部署') ? txt : null; })()`),
      6000,
      "部署确认条",
    );
    if (deployConfirm.includes("常规防壁能力")) ok("C 部署：点击「部署」出现二次确认条");
    else bad("C 部署确认文案不符", deployConfirm.slice(0, 160));
    await cdp.evaluate("document.getElementById('homeguard-confirm-ok').click(); true");
    const deployedState = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const body = document.getElementById('homeguard-body');
          if (!body) return null;
          const t = body.textContent || '';
          const active = body.querySelector('.homeguard-level.is-active');
          const std = body.querySelector('.homeguard-level[data-level="std"]');
          const status = (document.getElementById('homeguard-status') || {}).textContent || '';
          if (!t.includes('当前：部署') || !active || active.dataset.level !== 'std' || !std || std.getAttribute('aria-checked') !== 'true') return null;
          if (!t.includes('攻性已部署 4 / 7') || !t.includes('运行确认 2 / 7')) return null;
          return { activeLevel: active.dataset.level, status, text: t };
        })()`),
      10000,
      "部署后控制台切换",
    );
    if (deployedState.activeLevel === "std" && deployedState.status.includes("已执行：布防档位：部署") && deployedState.status.includes("deploy enabled 5 slots")) {
      ok("C 部署：控制台切到「部署」✓ · 攻性已部署 4/7 · 运行确认 2/7 · 状态显示 deploy enabled 5 slots");
    } else bad("C 部署后切换不符", JSON.stringify(deployedState));

    const deployCalls = mock.state.controlCalls;
    const dc0 = deployCalls[4] || {};
    const dc1 = deployCalls[5] || {};
    if (
      deployCalls.length === 6 &&
      dc0.url === "/api/siqqis/firewall/control/confirm" && dc0.body && dc0.body.action === "deploy" &&
      dc1.url === "/api/siqqis/firewall/control/apply" && dc1.body && dc1.body.action === "deploy" && dc1.body.confirm_token === "ct-5"
    ) {
      ok("C 部署链路：confirm→apply action=deploy + 一次性 confirm_token=ct-5");
    } else bad("C 部署链路请求不符", JSON.stringify(deployCalls.slice(4)));

    // 升档 → 控制台切到「升档」
    await cdp.evaluate(`(() => { const btn = document.querySelector('#homeguard-body .homeguard-level[data-level="high"]'); if (btn) btn.click(); return !!btn; })()`);
    await waitFor(() => cdp.evaluate(`(() => { const bar = document.getElementById('homeguard-confirm'); const txt = (document.getElementById('homeguard-confirm-text') || {}).textContent || ''; return bar && !bar.hidden && txt.includes('布防档位：升档') ? txt : null; })()`), 6000, "升档确认条");
    await cdp.evaluate("document.getElementById('homeguard-confirm-ok').click(); true");
    const highState = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const body = document.getElementById('homeguard-body');
          if (!body) return null;
          const t = body.textContent || '';
          const active = body.querySelector('.homeguard-level.is-active');
          return t.includes('当前：升档') && active && active.dataset.level === 'high' && t.includes('攻性已部署 7 / 7') ? { activeLevel: active.dataset.level } : null;
        })()`),
      10000,
      "升档后控制台切换",
    );
    const highCalls = mock.state.controlCalls;
    if (highState.activeLevel === "high" && highCalls.length === 8 && highCalls[6].body && highCalls[6].body.action === "deploy_full" && highCalls[7].body && highCalls[7].body.action === "deploy_full" && highCalls[7].body.confirm_token === "ct-7") {
      ok("C 升档：控制台切到「升档」✓ · 攻性已部署 7/7 · action=deploy_full");
    } else bad("C 升档后切换不符", JSON.stringify({ state: highState, calls: highCalls.slice(6) }));

    // 恢复出厂默认 → 边界盾影子开 + 攻性全关
    await cdp.evaluate(`(() => { const btn = [...document.querySelectorAll('#homeguard-body .homeguard-btn')].find((b) => b.textContent.includes('恢复出厂默认')); if (btn) btn.click(); return !!btn; })()`);
    await waitFor(() => cdp.evaluate(`(() => { const bar = document.getElementById('homeguard-confirm'); const txt = (document.getElementById('homeguard-confirm-text') || {}).textContent || ''; return bar && !bar.hidden && txt.includes('恢复出厂默认') ? txt : null; })()`), 6000, "恢复出厂确认条");
    await cdp.evaluate("document.getElementById('homeguard-confirm-ok').click(); true");
    const resetState = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const body = document.getElementById('homeguard-body');
          if (!body) return null;
          const t = body.textContent || '';
          const active = body.querySelector('.homeguard-level.is-active');
          return t.includes('当前：拆除') && active && active.dataset.level === 'off' && t.includes('攻性已部署 0 / 7') && t.includes('影子模式') ? { active: active.dataset.level, text: t } : null;
        })()`),
      10000,
      "恢复出厂后控制台刷新",
    );
    const resetCalls = mock.state.controlCalls;
    if (resetState.active === "off" && resetCalls.length === 10 && resetCalls[8].body && resetCalls[8].body.action === "reset_defaults" && resetCalls[9].body && resetCalls[9].body.action === "reset_defaults" && resetCalls[9].body.confirm_token === "ct-9") {
      ok("C 恢复出厂默认：confirm→apply reset_defaults → 攻性 0/7 拆除 + 边界盾影子保留");
    } else bad("C 恢复出厂不符", JSON.stringify({ active: resetState && resetState.active, calls: resetCalls.slice(8) }));

    mock.state.firewall = FIREWALL_UNKNOWN;
    mock.state.controlCalls = [];

    stopApp();

    // ── D：不可达 ──
    const deadPort = await freePort();
    const second = await launch({ siqqisUrl: `http://127.0.0.1:${deadPort}` });
    const data2 = (await getJson(second.PORT, "/api/pet/home-guard")).data;
    if (data2.ok === false && data2.state === "unavailable" && data2.verdict === null) {
      ok(`D 不可达：state=unavailable、全 null（reason=${data2.reason}）`);
    } else bad("D 不可达口径不符", JSON.stringify(data2).slice(0, 220));

    const cdp2 = await attachCdp(second.PORT, second.DBG);
    await cdp2.evaluate("document.getElementById('rail-homeguard').click(); true");
    const empty2 = await waitFor(
      () =>
        cdp2.evaluate(`(() => {
          const t = (document.getElementById('homeguard-body') || {}).textContent || '';
          return t.includes('未连上硅炁') ? t : null;
        })()`),
      8000,
      "不可达态诚实文案",
    );
    if (empty2.includes("防壁态势未知")) ok("D 渲染：面板写「未连上硅炁 / 防壁态势未知」");
    else bad("D 空态文案不诚实", empty2.slice(0, 160));
    stopApp();

    // ── E：关闭态零请求 ──
    const before = mock.state.calls.length;
    const third = await launch({ siqqisUrl: `http://127.0.0.1:${mock.port}`, embodiment: "off" });
    const data3 = (await getJson(third.PORT, "/api/pet/home-guard")).data;
    if (data3.state === "disabled" && data3.verdict === null) ok("E 关闭：/api/pet/home-guard state=disabled");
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

  console.log(fail === 0 ? "[home-guard] RESULT PASS" : `[home-guard] RESULT FAIL (${fail})`);
  process.exit(fail === 0 ? 0 : 1);
}

main().catch((err) => {
  stopApp();
  console.error("执行异常", err);
  process.exit(1);
});
