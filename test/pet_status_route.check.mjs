// 状态面接线门：路由必须在 /api/ catch-all 之前，且按契约产出 siqqis.pet.status.v1。
// 不起 Electron（避免抢占共享实例），改为静态顺序断言 + 直接调用投影函数验形状。
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);
let fail = 0;
const check = (name, ok, detail) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " — " + detail : ""}`);
  if (!ok) fail++;
};

const main = fs.readFileSync(path.join(ROOT, "apps", "pet", "main.js"), "utf8");
const routeAt = main.indexOf('urlPath === "/api/pet/status"');
const catchAllAt = main.indexOf('urlPath.startsWith("/api/")');
check("状态路由存在", routeAt > 0, String(routeAt));
check("状态路由排在 /api/ catch-all 之前（否则被引擎代理吞掉）",
  routeAt > 0 && catchAllAt > 0 && routeAt < catchAllAt, `${routeAt} < ${catchAllAt}`);

const syntax = spawnSync(process.execPath, ["--check", path.join(ROOT, "apps", "pet", "main.js")], { encoding: "utf8" });
check("main.js 语法", syntax.status === 0, syntax.stderr || "ok");

const { buildStatus } = require(path.join(ROOT, "apps", "pet", "status", "status_projection.js"));
const { probeProcessNames } = require(path.join(ROOT, "apps", "pet", "status", "process_probe.js"));
const registry = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "platforms.json"), "utf8"));
const out = buildStatus({ root: process.env.SIQQIS_ACTIVITY_ROOT || ROOT, registry, probe: probeProcessNames });
const cacheT0 = Date.now();
probeProcessNames();
const cacheMs = Date.now() - cacheT0;
check("probe 缓存命中不阻塞主进程（重读 <150ms）", cacheMs < 150, `dt=${cacheMs}ms`);
const warmProbe = spawnSync(
  process.execPath,
  ["-e", `const p=require(${JSON.stringify(path.join(ROOT, "apps", "pet", "status", "process_probe.js"))}); const t=Date.now(); p.warmProcessProbe(); const r=p.probeProcessNames(); process.stdout.write(JSON.stringify({ms:Date.now()-t, first:r===null?"null":Array.isArray(r)?"array":typeof r}));`],
  { encoding: "utf8" },
);
let warmInfo = null;
try { warmInfo = JSON.parse(warmProbe.stdout); } catch {}
check("warm 后首次探测立即返回 null（不阻塞等 tasklist）",
  Boolean(warmInfo && warmInfo.first === "null" && warmInfo.ms < 150), JSON.stringify(warmInfo));

check("schema 冻结值", out.schema === "siqqis.pet.status.v1", out.schema);
check("platforms 槽位数 = 注册表 enabled 数",
  out.platforms.platforms.length === registry.platforms.filter((p) => p.enabled).length,
  `${out.platforms.platforms.length}`);
check("activity.state 在冻结枚举内",
  ["idle", "working", "waiting", "alert", "unknown"].includes(out.activity.state), out.activity.state);
check("每条目带 evidence.tier（前端据此过滤占位）",
  out.platforms.platforms.every((p) => p.evidence && p.evidence.tier), "ok");
check("T2 命中只报 idle，绝不报 working",
  out.platforms.platforms.every((p) => !(p.evidence.tier === "T2_process" && p.state === "working")), "ok");
check("1.0 不产已剥离的块",
  ["task", "notification", "patrol", "vitality", "observation", "social", "agent", "session", "body"]
    .every((k) => !(k in out)), "ok");

console.log(fail === 0 ? "RESULT PASS" : `RESULT FAIL (${fail})`);
process.exit(fail === 0 ? 0 : 1);