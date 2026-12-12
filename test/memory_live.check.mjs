// 真实引擎联调：起引擎 → MemoryApi 取 session/gain/recall → 断言归一化结果。
// 用法：node test/memory_live.check.mjs
//      PET_ENGINE_DIR=<引擎根> node test/memory_live.check.mjs   # 测发行产物（G-4 干净设备）
import { createRequire } from "node:module";
import path from "node:path";
import net from "node:net";
import http from "node:http";

const require = createRequire(import.meta.url);
const { EngineSupervisor } = require("../apps/pet/engine_supervisor.js");
const { MemoryApi } = require("../apps/pet/memory_api.js");

// 2026-12-12 链路修复 F 节：允许指向发行产物（默认仍是 <产品根>/engine）。
// 干净设备验收必须拿**产物**跑，不能拿开发机上那份（它可能还在转发 8888，测了个假象）。
const ENGINE_DIR = process.env.PET_ENGINE_DIR
  ? path.resolve(process.env.PET_ENGINE_DIR)
  : path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\//, "")), "..", "engine");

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

    // G-4 干净设备观测面：引擎自己就能答 /api/siqqis/observation（不再靠 8888 转发）
    const obs = await new Promise((resolve) => {
      const req = http.request(
        { host: sup.host, port: sup.port, path: "/api/siqqis/observation", method: "GET", timeout: 5000 },
        (res) => {
          let body = "";
          res.on("data", (c) => {
            body += c;
          });
          res.on("end", () => {
            let json = null;
            try {
              json = JSON.parse(body);
            } catch {
              /* 非 JSON */
            }
            resolve({ status: res.statusCode, json });
          });
        }
      );
      req.on("timeout", () => {
        req.destroy();
        resolve({ status: 0, json: null });
      });
      req.on("error", () => resolve({ status: 0, json: null }));
      req.end();
    });
    if (obs.status === 200 && obs.json && obs.json.schema === "siqqis.observation.v1") {
      ok(`observation 原生 200（schema=${obs.json.schema}，观测雨有源）`);
    } else {
      fail(`observation 期望 200 + siqqis.observation.v1，实际 ${obs.status} ${JSON.stringify(obs.json).slice(0, 120)}`);
    }
  }
} catch (err) {
  fail(`异常：${err.message}`);
} finally {
  await sup.stop().catch(() => {});
}

console.log(failed === 0 ? "[live] RESULT PASS" : `[live] RESULT FAIL (${failed})`);
process.exit(failed === 0 ? 0 : 1);