// 具身桥 W2 真机门：mock dawangshan skyeye/vitals → 真启 Electron 桌宠 → 态势面板/小标/三态。
//
// 断言：
//   A 连通：/api/pet/situation 透传治理/九链/体征；/api/pet/embodiment capabilities.situation 汇总
//   B 渲染：左栏「态势」治理分小标=93；点开面板含 治理/九链/体征/运行/热点 以及关键读数
//   C 不可达：state=unavailable、governance=null；页面小标隐藏，面板诚实写「未连上 dawangshan」
//   D 关闭：PET_EMBODIMENT=off → disabled 且零上游请求；面板写「具身模式已关闭」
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

const SKYEYE = {
  governance: { score: 93, passed: 45, failed: 2, total: 55 },
  nine_chains: {
    intelligence: { score: 98.0, blind: false },
    trust: { score: 88.0, blind: false },
    business: { score: 65.0, blind: false },
  },
  weakest_chain: "business",
  bridges: { healthy: 5, total: 6 },
  daemon: { status: "running" },
  inbox_pending: 6,
  hotspots: [
    { type: "weakest_chain", chain: "business", score: 65.0 },
    { type: "governance", name: "cross_validator", score: 10 },
  ],
};
const VITALS = {
  ecg: { bpm: 65.0, rhythm: "normal", source_age_sec: 27 },
  eeg: { dominant: "alpha" },
  ultrasound: { alerts_count: 0 },
  freshness: { freshness_tier: "fresh" },
};

function startMock() {
  const state = { calls: [] };
  const server = http.createServer((req, res) => {
    state.calls.push(req.url);
    const send = (code, payload) => {
      const buf = Buffer.from(JSON.stringify(payload), "utf8");
      res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
      res.end(buf);
    };
    if (req.url === "/api/dawangshan/skyeye") return send(200, SKYEYE);
    if (req.url === "/api/dawangshan/vitals") return send(200, VITALS);
    if (req.url.startsWith("/api/king/outbox?")) {
      return send(200, { ok: true, view: "inbox", items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 }, config_enabled: false });
    }
    if (req.url === "/api/king/outbox/stream") {
      res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8" });
      res.write('data: {"event":"ping"}\n\n');
      return;
    }
    send(404, { ok: false });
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
  await waitFor(() => getJson(PORT, "/api/pet/situation").then((r) => r.status === 200 && r.data).catch(() => null), 60000, "pet 启动", 500);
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
    // ── A/B：连通态 ──
    const first = await launch({ dawangshanUrl: `http://127.0.0.1:${mock.port}` });
    const sit = (await getJson(first.PORT, "/api/pet/situation")).data;
    if (sit.ok === true && sit.state === "connected" && sit.governance && sit.governance.score === 93 && sit.weakest_chain === "business" && sit.vitals && sit.vitals.bpm === 65) {
      ok("A 连通：/api/pet/situation 透传治理分 93 / 最弱链 business / 体征 65bpm");
    } else bad("A /api/pet/situation 不符", JSON.stringify(sit).slice(0, 300));

    const snap = (await getJson(first.PORT, "/api/pet/embodiment")).data;
    const sitCap = snap.capabilities && snap.capabilities.situation;
    if (sitCap && sitCap.available === true && sitCap.governance && sitCap.governance.score === 93 && sitCap.nine_chains_count === 3 && sitCap.vitals_bpm === 65) {
      ok("A 聚合快照 capabilities.situation 汇总正确");
    } else bad("A 聚合快照 situation 不符", JSON.stringify(sitCap));

    const cdp = await attachCdp(first.PORT, first.DBG);
    await waitFor(
      () => cdp.evaluate(`(() => { const el = document.getElementById('rail-situation-score'); return el && !el.hidden && el.textContent === '93'; })()`),
      15000,
      "左栏态势小标显示 93",
    );
    ok("B 渲染：左栏「态势」治理分小标=93");

    await cdp.evaluate("document.getElementById('rail-situation').click(); true");
    await waitFor(() => cdp.evaluate("document.getElementById('situation-panel').classList.contains('open')"), 8000, "态势面板打开");
    const panel = await waitFor(
      () =>
        cdp.evaluate(`(() => {
          const body = document.getElementById('situation-body');
          if (!body) return null;
          const text = body.textContent || '';
          const blocks = [...body.querySelectorAll('.situation-block-title')].map((e) => e.textContent);
          return text.includes('93') && text.includes('business') && text.includes('65 bpm') ? { text, blocks } : null;
        })()`),
      10000,
      "态势面板内容渲染",
    );
    const needBlocks = ["治理", "九链", "体征", "运行", "热点"];
    if (needBlocks.every((b) => panel.blocks.includes(b)) && panel.text.includes("running") && panel.text.includes("5 / 6")) {
      ok("B 渲染：面板含 治理/九链/体征/运行/热点 与守护/桥读数");
    } else bad("B 面板内容不符", JSON.stringify({ blocks: panel.blocks, sample: panel.text.slice(0, 200) }));

    stopApp();

    // ── C：不可达 ──
    const deadPort = await freePort();
    const second = await launch({ dawangshanUrl: `http://127.0.0.1:${deadPort}` });
    const sit2 = (await getJson(second.PORT, "/api/pet/situation")).data;
    if (sit2.ok === false && sit2.state === "unavailable" && sit2.governance === null && sit2.nine_chains === null && sit2.vitals === null && sit2.hotspots.length === 0) {
      ok(`C 不可达：state=unavailable、全 null（reason=${sit2.reason}）`);
    } else bad("C 不可达口径不符", JSON.stringify(sit2));

    const cdp2 = await attachCdp(second.PORT, second.DBG);
    await waitFor(
      () => cdp2.evaluate(`(() => { const el = document.getElementById('rail-situation-score'); return el && el.hidden; })()`),
      15000,
      "不可达态小标隐藏",
    );
    await cdp2.evaluate("document.getElementById('rail-situation').click(); true");
    const emptyText = await waitFor(
      () =>
        cdp2.evaluate(`(() => {
          const open = document.getElementById('situation-panel').classList.contains('open');
          const body = document.getElementById('situation-body');
          const text = body ? body.textContent || '' : '';
          return open && text.includes('未连上 dawangshan') ? text : null;
        })()`),
      8000,
      "不可达态面板诚实文案",
    );
    if (emptyText.includes("数据未知")) ok("C 渲染：面板诚实写「未连上 dawangshan / 数据未知」");
    else bad("C 空态文案缺诚实提示", emptyText.slice(0, 160));

    stopApp();

    // ── D：关闭态（PET_EMBODIMENT=off）零上游请求 ──
    const before = mock.state.calls.length;
    const third = await launch({ dawangshanUrl: `http://127.0.0.1:${mock.port}`, embodiment: "off" });
    const sit3 = (await getJson(third.PORT, "/api/pet/situation")).data;
    const snap3 = (await getJson(third.PORT, "/api/pet/embodiment")).data;
    if (sit3.state === "disabled" && snap3.state === "disabled" && snap3.capabilities.situation.available === false) {
      ok("D 关闭：/api/pet/situation 与聚合快照均为 disabled");
    } else bad("D 关闭态口径不符", JSON.stringify({ sit3, snap3 }).slice(0, 260));

    const cdp3 = await attachCdp(third.PORT, third.DBG);
    await cdp3.evaluate("document.getElementById('rail-situation').click(); true");
    const offText = await waitFor(
      () =>
        cdp3.evaluate(`(() => {
          const body = document.getElementById('situation-body');
          const chip = document.getElementById('situation-state-chip');
          const text = body ? body.textContent || '' : '';
          return chip && chip.textContent.includes('具身模式已关闭') && text.includes('具身模式已关闭') ? { chip: chip.textContent, text } : null;
        })()`),
      8000,
      "关闭态面板文案",
    );
    ok(`D 渲染：关闭态面板写「${offText.chip}」`);
    await sleep(400);
    if (mock.state.calls.length === before) ok("D 关闭：零上游请求");
    else bad("D 关闭态仍发了上游请求", `delta=${mock.state.calls.length - before}`);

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
