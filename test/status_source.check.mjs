// 行为断言门：对照母仓 22 用例的等价覆盖（T1 已移除）。六条必含断言。
// 真隔离：mkdtemp 临时根 + 注入假 probe，绝不写生产 data 目录、不依赖真机进程表；结束清理。
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { buildStatus } = require("../apps/pet/status/status_projection.js");
const { loadContract, runtimePaths } = require("../apps/pet/status/activity_reader.js");
const registry = require("../config/platforms.json");
const contract = loadContract();

const isoAge = (s) => new Date(Date.now() - s * 1000).toISOString();
const byId = (out) => Object.fromEntries(out.platforms.platforms.map((p) => [p.id, p]));

function writeT0(root, { platform = "qoder", state = "working", age_sec = 2, label = "UserPromptSubmit" }) {
  const p = runtimePaths(root, contract).activityPath;
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, JSON.stringify({ platform, state, label, ts: isoAge(age_sec) }), "utf8");
}

function withRoot(fn) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "petcheck-"));
  try { return fn(root); } finally { fs.rmSync(root, { recursive: true, force: true }); }
}

let failed = 0;
function check(name, fn) {
  try { fn(); console.log(`PASS ${name}`); }
  catch (e) { failed++; console.error(`FAIL ${name}: ${e.message}`); }
}

check("① T0 新鲜→working+measured", () => withRoot((root) => {
  writeT0(root, { platform: "qoder", state: "working", age_sec: 2 });
  const out = buildStatus({ root, registry, probe: () => [] });
  const q = byId(out).qoder;
  console.log(`   qoder.state=${q.state} tier=${q.evidence.tier} platforms.status=${out.platforms.status} activity=${out.activity.state}`);
  assert.strictEqual(q.state, "working");
  assert.strictEqual(q.evidence.tier, "T0_hook");
  assert.strictEqual(out.platforms.status, "measured");
  assert.strictEqual(out.activity.state, "working");
}));

const workingTtl = contract.t0_max_age_sec_by_state && Number.isFinite(contract.t0_max_age_sec_by_state.working)
  ? contract.t0_max_age_sec_by_state.working
  : contract.t0_max_age_sec;

check("② working 超过分状态 TTL→落 T2", () => withRoot((root) => {
  writeT0(root, { platform: "qoder", state: "working", age_sec: workingTtl + 30 });
  const out = buildStatus({ root, registry, probe: () => ["qoder.exe"] });
  const q = byId(out).qoder;
  console.log(`   age=${workingTtl + 30}s workingTtl=${workingTtl}s qoder.state=${q.state} tier=${q.evidence.tier}`);
  assert.strictEqual(q.evidence.tier, "T2_process");
  assert.strictEqual(q.state, "idle");
  assert.notStrictEqual(q.state, "working");
}));

check("②b 短回执态（done）超过基窗口→落 T2", () => withRoot((root) => {
  writeT0(root, { platform: "qoder", state: "done", label: "Stop", age_sec: contract.t0_max_age_sec + 30 });
  const out = buildStatus({ root, registry, probe: () => ["qoder.exe"] });
  const q = byId(out).qoder;
  console.log(`   age=${contract.t0_max_age_sec + 30}s qoder.state=${q.state} tier=${q.evidence.tier}`);
  assert.strictEqual(q.evidence.tier, "T2_process");
}));

check("③ T2 进程在→idle 而非 working", () => withRoot((root) => {
  const out = buildStatus({ root, registry, probe: () => ["qoder.exe", "cursor.exe"] });
  const q = byId(out).qoder;
  console.log(`   qoder.state=${q.state} tier=${q.evidence.tier} detail=${q.evidence.detail} platforms.status=${out.platforms.status}`);
  assert.strictEqual(q.state, "idle");
  assert.strictEqual(q.evidence.tier, "T2_process");
  assert.notStrictEqual(q.state, "working");
  assert.strictEqual(out.platforms.status, "partial");
}));

check("④ 进程不在→offline+missing", () => withRoot((root) => {
  const out = buildStatus({ root, registry, probe: () => [] });
  const states = out.platforms.platforms.map((p) => p.state);
  console.log(`   states=${JSON.stringify(states)} platforms.status=${out.platforms.status} activity=${out.activity.state}`);
  assert.ok(states.every((s) => s === "offline"));
  assert.strictEqual(out.platforms.status, "missing");
  assert.strictEqual(out.activity.state, "unknown");
}));

check("⑤ probe 返回 null→全 unknown+missing", () => withRoot((root) => {
  const out = buildStatus({ root, registry, probe: () => null });
  const states = out.platforms.platforms.map((p) => p.state);
  console.log(`   states=${JSON.stringify(states)} platforms.status=${out.platforms.status}`);
  assert.ok(states.every((s) => s === "unknown"));
  assert.strictEqual(out.platforms.status, "missing");
}));

check("⑥ 注册表顺序与 enabled 过滤正确", () => withRoot((root) => {
  const out = buildStatus({ root, registry, probe: () => [] });
  const ids = out.platforms.platforms.map((p) => p.id);
  const expected = registry.platforms.filter((p) => p.enabled).map((p) => p.id);
  console.log(`   ids=${JSON.stringify(ids)} expected=${JSON.stringify(expected)}`);
  assert.deepStrictEqual(ids, expected);
  assert.deepStrictEqual(ids, ["qoder", "cursor", "deepseek", "doubao"]);
  assert.ok(!ids.includes("workbuddy"));
}));

if (failed) { console.error(`\n${failed} 条断言失败`); process.exit(1); }
console.log("\n六条行为断言全部通过");
process.exit(0);