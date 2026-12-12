// 记忆链规则测试（**单源**契约，2026-12-12 链路修复 D3/D4/E）
// 用法：node test/memory_api.check.mjs
//
// 与旧版的区别：旧版断言"P1 本地优先、无引擎也能读"，那是双源；
// 现在断言的是"没有第二条取数路径"，所以旧断言必须反转——这不是放宽，是收紧。
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";

const require = createRequire(import.meta.url);
const api = require("../apps/pet/memory_api.js");
const { MemoryApi, normalizeNotes, chainLogDir } = api;

let failed = 0;
const ok = (m) => console.log(`[mem] PASS ${m}`);
const fail = (m) => {
  failed += 1;
  console.log(`[mem] FAIL ${m}`);
};
const eq = (a, b, label) => (a === b ? ok(label) : fail(`${label}: 期望 ${b} 实际 ${a}`));

function tmpRoot() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "memroot-"));
}
function rm(p) {
  fs.rmSync(p, { recursive: true, force: true });
}
const NO_SUPERVISOR = null;

/** 起一个假引擎：path → 状态码。用来验证"只问引擎"这条唯一路径。 */
function stubEngine(routes) {
  return new Promise((resolve) => {
    const srv = http.createServer((req, res) => {
      const code = routes[req.url.split("?")[0]] || 404;
      res.writeHead(code, { "content-type": "application/json" });
      res.end(
        JSON.stringify(
          code === 200
            ? {
                ok: true,
                has_notes: false,
                note_count: 0,
                item_count: 0,
                clarity_score: null,
                latest_note: "",
                latest_ts: "",
                date: "2026-12-12",
                entries: [],
                total: 0,
              }
            : { detail: "not mounted" }
        )
      );
    });
    srv.listen(0, "127.0.0.1", () => resolve({ srv, port: srv.address().port }));
  });
}

function stubSupervisor(port, state = "running") {
  return {
    root: null,
    host: "127.0.0.1",
    port,
    status: () => ({ state, port, error: null }),
  };
}

// ── R1 normalizeNotes ────────────────────────────────────────────────
{
  const five = normalizeNotes(["a", "b", "c", "d", "e", "f"]);
  eq(five.length, 5, "notes 截断为 5 条");
  eq(normalizeNotes("单个字符串").length, 1, "字符串 → 1 条");
  eq(normalizeNotes([]).length, 0, "空数组 → 0 条");
  const long = normalizeNotes(["x".repeat(500)]);
  eq(long[0].length, 200, "单条截断 200 字");
}

// ── R2 写入 → 落盘（写路径不变：仍写 chain_logs，由引擎投影出来）──────
const rootA = tmpRoot();
try {
  const m = new MemoryApi({ supervisor: NO_SUPERVISOR, socialRuntime: {}, engineRoot: rootA });
  const w = m.writeEvent({ kind: "conversation", session_id: "s1", notes: ["今天修好了登录"], ts: "2026-12-12T10:00:00Z" });
  eq(w.ok, true, "写入 ok");
  eq(w.appended, 1, "追加 1 行");
  const file = path.join(chainLogDir(rootA), "2026-12-12.jsonl");
  eq(fs.existsSync(file), true, "落盘到 chain_logs/<day>.jsonl");

  // R3 【D3 核心】本地有数据、引擎不在 → 必须明说引擎不可用，**不许**回落到本地读
  const g1 = await m.gain();
  eq(g1.ok, false, "引擎不在时 gain 不 ok（不再本地直读）");
  eq(g1.code, "engine_unavailable", "gain → engine_unavailable（D-3 显式报错）");
  const s1 = await m.session();
  eq(s1.code, "engine_unavailable", "session → engine_unavailable");

  // R4 去重（与本改动无关，防回归）
  const dup = m.writeEvent({ kind: "conversation", session_id: "s1", notes: ["今天修好了登录"], ts: "2026-12-12T10:00:00Z" });
  eq(dup.duplicate, true, "同 kind/session/ts 去重");

  // R5 能力位：无引擎 → 全 false，且**没有** sources.local 这一源
  const caps = await m.capabilities();
  eq(caps.memory.gain, false, "无引擎 capabilities.gain=false");
  eq(caps.memory.session, false, "无引擎 capabilities.session=false");
  eq(caps.memory.recall, false, "无引擎 capabilities.recall=false");
  eq(caps.memory.relations, true, "relations 能力位=true（本地社交数据）");
  eq(caps.sources.engine, false, "sources.engine=false");
  eq(Object.prototype.hasOwnProperty.call(caps.sources, "local"), false, "sources 里已无 local 源（单源）");
} finally {
  rm(rootA);
}

// ── R6 【G-3】静态断言：模块里不存在第二条取数路径 ────────────────────
{
  const src = fs.readFileSync(path.join(path.dirname(new URL(import.meta.url).pathname.replace(/^\//, "")), "..", "apps", "pet", "memory_api.js"), "utf8");
  for (const banned of ["readLocalChain", "gainFromLocal", "sessionFromLocal", "listChainLogFiles"]) {
    eq(src.includes(banned), false, `源码不含 ${banned}`);
  }
  eq(Object.prototype.hasOwnProperty.call(api, "readLocalChain"), false, "导出里不含 readLocalChain");
  eq(/source\s*:\s*"local"/.test(src.split("relations()")[0] || ""), false, "relations 之外没有 source:\"local\"");
}

// ── R7 引擎在 + 上游 200 → 走单一来源，空态不是错误 ─────────────────
{
  const { srv, port } = await stubEngine({
    "/api/dawangshan/session-memory": 200,
    "/api/dawangshan/context-gain/snapshot": 200,
    "/api/dawangshan/memory/recall": 404,
  });
  try {
    const m = new MemoryApi({ supervisor: stubSupervisor(port), socialRuntime: {}, engineRoot: tmpRoot() });
    const caps = await m.capabilities();
    eq(caps.memory.session, true, "有引擎 probe session=true");
    eq(caps.memory.gain, true, "有引擎 probe gain=true");
    eq(caps.memory.recall, false, "上游 404 → recall=false");

    const g = await m.gain();
    eq(g.ok, true, "空数据 gain 仍 ok（空态不是错误）");
    eq(g.source, "engine", "gain.source=engine（不是 local）");
    eq(g.has_notes, false, "空数据 has_notes=false");

    const s = await m.session();
    eq(s.ok, true, "空数据 session 仍 ok");
    eq(s.source, "engine", "session.source=engine");
    eq(typeof s.empty_message_cn, "string", "空态有文案");

    const r = await m.recall("测试");
    eq(r.code, "capability_missing", "recall 无路由 → capability_missing");
  } finally {
    srv.close();
  }
}

// ── R8 引擎在但接口全 404（未挂载）→ capability_missing，不换源 ──────
{
  const { srv, port } = await stubEngine({});
  try {
    const m = new MemoryApi({ supervisor: stubSupervisor(port), socialRuntime: {}, engineRoot: tmpRoot() });
    const g = await m.gain();
    eq(g.code, "capability_missing", "路由未挂载 → capability_missing（不是 502 也不是本地读）");
    eq(g.capability, "gain", "报告缺失的能力名");
  } finally {
    srv.close();
  }
}

// ── R9 非法写入 ─────────────────────────────────────────────────────
const rootC = tmpRoot();
try {
  const m = new MemoryApi({ supervisor: NO_SUPERVISOR, socialRuntime: {}, engineRoot: rootC });
  eq(m.writeEvent({ notes: [] }).code, "invalid_event", "空 notes 被拒");
  eq(m.writeEvent({ schema: "wrong", notes: ["x"] }).code, "invalid_event", "错 schema 被拒");
} finally {
  rm(rootC);
}

// ── R10 relations 不依赖引擎（唯一例外）─────────────────────────────
{
  const m = new MemoryApi({ supervisor: NO_SUPERVISOR, socialRuntime: {}, engineRoot: null });
  const r = m.relations();
  eq(r.ok, true, "relations 无引擎可用");
  eq(r.total, 0, "relations 初始为空");
  eq(r.source, "local", "relations.source=local（唯一例外，显式声明）");
  eq(typeof r.empty_message_cn, "string", "relations 有空态文案");
}

console.log(failed === 0 ? "[mem] RESULT PASS" : `[mem] RESULT FAIL (${failed})`);
process.exit(failed === 0 ? 0 : 1);