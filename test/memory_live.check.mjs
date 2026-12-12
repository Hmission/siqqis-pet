// 真实引擎联调：起引擎 → MemoryApi 取 session/gain → 断言归一化结果。
// 用法：node test/memory_live.check.mjs
import { createRequire } from "node:module";
import path from "node:path";
import net from "node:net";

const require = createRequire(import.meta.url);
const { EngineSupervisor } = require("../apps/pet/engine_supervisor.js");
const { MemoryApi } = require("../apps/pet/memory_api.js");

const ENGINE_DIR = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\//, "")), "..", "engine");

let failed = 0;
const ok = (m) => console.log(`[live] PASS ${m}`);
const fail = (m) => {
  failed += 1;
  console.log(`[live] FAIL ${m}`);
};

function freePort() {
  return new Promise((resolve) => {
    const s = net.createServer();
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
  });
}

const sup = new EngineSupervisor({ root: ENGINE_DIR, port: await freePort(), python: process.env.PET_PYTHON || "python" });
const api = new MemoryApi({ supervisor: sup, socialRuntime: {} });

try {
  const st = await sup.start();
  if (st.state !== "running") {
    fail(`引擎未 running：${st.state} ${st.error || ""}`);
  } else {
    ok(`引擎 running，pid=${st.pid}`);

    const caps = await api.capabilities();
    if (caps.memory.session) ok("capabilities: session=true（真实上游可达）");
    else fail(`capabilities: session=false，期望 true`);
    if (caps.memory.gain) ok("capabilities: gain=true");
    else fail("capabilities: gain=false");
    if (caps.memory.recall === false) ok("capabilities: recall=false（今日无上游，符合预期）");
    else fail("capabilities: recall 应为 false");
    if (caps.memory.relations === true) ok("capabilities: relations=true（本地）");
    else fail("capabilities: relations 应为 true");

    const s = await api.session();
    if (s.ok === true && Array.isArray(s.entries)) ok(`session 归一化成功（total=${s.total}）`);
    else fail(`session 失败：${JSON.stringify(s).slice(0, 140)}`);
    if (s.ok && s.entries.length === 0 && typeof s.empty_message_cn === "string") {
      ok("session 空态有文案（全新实例预期为空）");
    }

    const g = await api.gain();
    if (g.ok === true && typeof g.note_count === "number") ok(`gain 归一化成功（note_count=${g.note_count}）`);
    else fail(`gain 失败：${JSON.stringify(g).slice(0, 140)}`);

    const r = await api.recall("测试");
    if (r.code === "capability_missing") ok(`recall → capability_missing（hint: ${r.hint}）`);
    else fail(`recall 应返回 capability_missing，实际 ${r.code || r.ok}`);
  }
} catch (err) {
  fail(`异常：${err.message}`);
} finally {
  await sup.stop().catch(() => {});
}

console.log(failed === 0 ? "[live] RESULT PASS" : `[live] RESULT FAIL (${failed})`);
process.exit(failed === 0 ? 0 : 1);