// 引擎监管器隔离测试：absent / external / running 三态。
// 用法：node test/engine_supervisor.check.mjs
import { createRequire } from "node:module";
import net from "node:net";
import path from "node:path";

const require = createRequire(import.meta.url);
const { EngineSupervisor } = require("../apps/pet/engine_supervisor.js");

const ENGINE_DIR = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\//, "")), "..", "engine");

let failed = 0;
const ok = (m) => console.log(`[sup] PASS ${m}`);
const fail = (m) => {
  failed += 1;
  console.log(`[sup] FAIL ${m}`);
};

function freePort() {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function caseAbsent() {
  const sup = new EngineSupervisor({ root: path.join(ENGINE_DIR, "__nope__"), port: await freePort() });
  const st = await sup.start();
  if (st.state === "absent") ok(`未安装 → state=absent（不抛错，降级）`);
  else fail(`未安装应为 absent，实际 ${st.state}`);
  if (st.installed === false) ok("未安装时 installed=false");
  else fail("installed 应为 false");
}

async function caseExternal() {
  const port = await freePort();
  const blocker = net.createServer();
  await new Promise((r) => blocker.listen(port, "127.0.0.1", r));
  const sup = new EngineSupervisor({ root: ENGINE_DIR, port });
  const st = await sup.start();
  if (st.state === "external") ok(`端口被占 → state=external（复用不抢）`);
  else fail(`端口被占应为 external，实际 ${st.state}`);
  // net.Server 的 close() 会等已建立连接释放；探测连接可能仍在，
  // 这里不阻塞等待，直接放掉（进程退出时由 OS 回收）。
  blocker.close();
}

async function caseRunning() {
  const sup = new EngineSupervisor({
    root: ENGINE_DIR,
    port: await freePort(),
    python: process.env.PET_PYTHON || "python",
  });
  const st = await sup.start();
  if (st.state === "running") ok(`自起 → state=running，pid=${st.pid}`);
  else fail(`自起应为 running，实际 ${st.state} err=${st.error}`);
  if (sup.heartbeat && sup.heartbeat.ok) ok("/api/healthz 通过");
  else fail(`健康检查未过: ${JSON.stringify(sup.heartbeat)?.slice(0, 120)}`);
  const stopped = await sup.stop();
  if (stopped.state === "stopped") ok("stop() → state=stopped");
  else fail(`stop 后应为 stopped，实际 ${stopped.state}`);
}

try {
  await caseAbsent();
  await caseExternal();
  await caseRunning();
} catch (err) {
  fail(`异常: ${err.message}`);
}

console.log(failed === 0 ? "[sup] RESULT PASS" : `[sup] RESULT FAIL (${failed})`);
process.exit(failed === 0 ? 0 : 1);