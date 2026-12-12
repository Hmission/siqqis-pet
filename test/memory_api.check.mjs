// 记忆链规则测试：normalize / 写入 / P1 优先 / 空态 / 能力位 / 去重
// 用法：node test/memory_api.check.mjs
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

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

// R1 normalizeNotes
{
  const five = normalizeNotes(["a", "b", "c", "d", "e", "f"]);
  eq(five.length, 5, "notes 截断为 5 条");
  eq(normalizeNotes("单个字符串").length, 1, "字符串 → 1 条");
  eq(normalizeNotes([]).length, 0, "空数组 → 0 条");
  const long = normalizeNotes(["x".repeat(500)]);
  eq(long[0].length, 200, "单条截断 200 字");
}

// R2 写入 → 落盘
const rootA = tmpRoot();
try {
  const m = new MemoryApi({ supervisor: NO_SUPERVISOR, socialRuntime: {}, engineRoot: rootA });
  const w = m.writeEvent({ kind: "conversation", session_id: "s1", notes: ["今天修好了登录"], ts: "2026-12-12T10:00:00Z" });
  eq(w.ok, true, "写入 ok");
  eq(w.appended, 1, "追加 1 行");
  const file = path.join(chainLogDir(rootA), "2026-12-12.jsonl");
  eq(fs.existsSync(file), true, "落盘到 chain_logs/<day>.jsonl");

  // R3 G-n1：写一条 → gain +1（不需要批处理）
  const g1 = await m.gain();
  eq(g1.ok, true, "gain ok");
  eq(g1.source, "local", "P1 本地优先");
  eq(g1.note_count, 1, "写入后 note_count=1");
  eq(g1.has_notes, true, "has_notes=true");
  eq(g1.clarity_score, null, "本地直读不给 clarity（不编造）");

  // R4 去重
  const dup = m.writeEvent({ kind: "conversation", session_id: "s1", notes: ["今天修好了登录"], ts: "2026-12-12T10:00:00Z" });
  eq(dup.duplicate, true, "同 kind/session/ts 去重");
  const g2 = await m.gain();
  eq(g2.note_count, 1, "去重后 note_count 仍为 1");

  // R5 G-n2：无引擎（supervisor=null）仍可读
  const g3 = await m.gain();
  eq(g3.ok, true, "无引擎时 P1 仍可用");
  const s3 = await m.session();
  eq(s3.ok, true, "无引擎时 session 仍可用");
  eq(s3.total, 1, "session 聚合 1 条");

  // R6 G-n4：能力位随本地数据为真
  const caps = await m.capabilities();
  eq(caps.memory.gain, true, "capabilities.gain=true（本地可读）");
  eq(caps.memory.session, true, "capabilities.session=true");
  eq(caps.memory.recall, false, "capabilities.recall=false（今日无上游）");
  eq(caps.sources.local, true, "capabilities.sources.local=true");
} finally {
  rm(rootA);
}

// R7 G-n3：空目录 → 空态非错误
const rootB = tmpRoot();
try {
  const m = new MemoryApi({ supervisor: NO_SUPERVISOR, socialRuntime: {}, engineRoot: rootB });
  const g = await m.gain();
  eq(g.ok, true, "空目录 gain 仍 ok（空态不是错误）");
  eq(g.has_notes, false, "空目录 has_notes=false");
  eq(typeof g.empty_message_cn, "string", "空态有文案");
  const s = await m.session();
  eq(s.ok, true, "空目录 session 仍 ok");
  eq(typeof s.empty_message_cn, "string", "session 空态有文案");
} finally {
  rm(rootB);
}

// R8 非法写入
const rootC = tmpRoot();
try {
  const m = new MemoryApi({ supervisor: NO_SUPERVISOR, socialRuntime: {}, engineRoot: rootC });
  eq(m.writeEvent({ notes: [] }).code, "invalid_event", "空 notes 被拒");
  eq(m.writeEvent({ schema: "wrong", notes: ["x"] }).code, "invalid_event", "错 schema 被拒");
  const g = await m.gain();
  eq(g.note_count, 0, "非法写入不留痕");
} finally {
  rm(rootC);
}

// R9 relations 不依赖引擎
{
  const m = new MemoryApi({ supervisor: NO_SUPERVISOR, socialRuntime: {}, engineRoot: null });
  const r = m.relations();
  eq(r.ok, true, "relations 无引擎可用");
  eq(r.total, 0, "relations 初始为空");
  eq(typeof r.empty_message_cn, "string", "relations 有空态文案");
}

console.log(failed === 0 ? "[mem] RESULT PASS" : `[mem] RESULT FAIL (${failed})`);
process.exit(failed === 0 ? 0 : 1);