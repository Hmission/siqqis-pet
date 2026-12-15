// 工坊能力图跨语言对照门：Node 壳侧与 Python 工具链侧的就绪判据必须逐项一致。
// 两边各写一套判据必然漂移，所以用同一份 config 喂两边，逐字段对照。
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);
const PY = process.env.PET_WORKSHOP_PY || (process.platform === "win32" ? "python" : "python3");
let fail = 0;
const check = (name, ok, detail) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " — " + detail : ""}`);
  if (!ok) fail++;
};

const { buildWorkshopCapabilities, mergeWorkshopConfig } = require(path.join(ROOT, "apps", "pet", "workshop_capabilities.js"));

// 临时假工具链：能力判据只查存在性（不真跑模型）
const readyDir = fs.mkdtempSync(path.join(os.tmpdir(), "ws-cap-"));
const seeDir = path.join(readyDir, "see");
fs.mkdirSync(seeDir, { recursive: true });
const seePy = path.join(seeDir, "python.exe");
const psdExe = path.join(readyDir, "PSD2Live.exe");
fs.writeFileSync(seePy, "");
fs.writeFileSync(psdExe, "");
const readyToolchain = {
  see_through_dir: seeDir,
  see_through_python: seePy,
  psd2live_exe: psdExe,
  model_cache_dir: readyDir,
};

// 五种配置形态：出厂全空 / 只配生图 / 假路径 / 拆层+绑骨 / 三段全齐
const cases = [
  { name: "出厂全空", cfg: { schema: "siqqis.workshop.v1", image_provider: null, providers: {}, toolchain: {} }, expect: [] },
  { name: "只配生图 provider", cfg: { image_provider: "openai_compatible", providers: { openai_compatible: { base_url: "http://127.0.0.1:9/v1" } }, toolchain: {} }, expect: [] },
  { name: "工具链指向不存在路径", cfg: { image_provider: null, providers: {}, toolchain: { see_through_dir: path.join(ROOT, "__nope__"), psd2live_exe: path.join(ROOT, "__nope__.exe") } }, expect: [] },
  { name: "拆层+绑骨就绪（无生图）", cfg: { schema: "siqqis.workshop.v1", image_provider: null, providers: {}, toolchain: readyToolchain }, expect: ["image"] },
  { name: "拆层+绑骨+生图全就绪", cfg: { schema: "siqqis.workshop.v1", image_provider: "local_monitor", providers: { local_monitor: { monitor_base: "http://127.0.0.1:3400" } }, toolchain: readyToolchain }, expect: ["prompt", "image"] },
];

const merged = mergeWorkshopConfig(
  { image_provider: null, providers: { a: { x: 1 } }, toolchain: { see_through_dir: null, python: null } },
  { image_provider: "local_monitor", providers: { local_monitor: { monitor_base: "http://127.0.0.1:3400" } }, toolchain: { see_through_dir: "D:\\see" } },
);
check("本机配置合并：顶层/对象按键覆盖",
  merged.image_provider === "local_monitor"
  && merged.providers.a?.x === 1
  && merged.providers.local_monitor?.monitor_base === "http://127.0.0.1:3400"
  && merged.toolchain.see_through_dir === "D:\\see"
  && "python" in merged.toolchain,
  JSON.stringify(merged));

for (const c of cases) {
  const node = buildWorkshopCapabilities(ROOT, { config: c.cfg, env: {} });
  const probe = `
import json, sys
sys.path.insert(0, r"${path.join(ROOT, "tools", "workshop").replace(/\\/g, "\\\\")}")
import toolchain
cfg = json.loads(sys.argv[1])
p = toolchain.resolve(cfg, {})
print(json.dumps(toolchain.readiness(p, cfg), ensure_ascii=False))
`;
  const r = spawnSync(PY, ["-c", probe, JSON.stringify(c.cfg)], {
    cwd: ROOT, encoding: "utf8", env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  if (r.status !== 0) {
    check(`${c.name}：Python 侧可跑`, false, (r.stderr || r.stdout || "").slice(0, 200));
    continue;
  }
  const py = JSON.parse(r.stdout.trim().split("\n").pop());
  check(`${c.name}：阶段数一致`, node.stages.length === py.length, `${node.stages.length} vs ${py.length}`);
  for (let i = 0; i < Math.min(node.stages.length, py.length); i++) {
    const a = node.stages[i], b = py[i];
    check(`${c.name}/${a.id}：id·ready·required·missing·method_ref 全等`,
      a.id === b.id && a.ready === b.ready && a.required === b.required
      && a.missing === b.missing && a.method_ref === b.method_ref,
      `node=${JSON.stringify(a)} py=${JSON.stringify(b)}`);
  }
  check(`${c.name}：入口恒可见`, node.entry_visible === true);
  check(`${c.name}：runnable_entries 如实（未就绪不冒充可跑）`,
    JSON.stringify(node.runnable_entries) === JSON.stringify(c.expect),
    `got=${JSON.stringify(node.runnable_entries)} expect=${JSON.stringify(c.expect)}`);
  check(`${c.name}：ready = 有任一可跑模式`, node.ready === (c.expect.length > 0), String(node.ready));
  check(`${c.name}：modes 判据一致`,
    node.modes?.image?.ready === c.expect.includes("image")
    && node.modes?.prompt?.ready === c.expect.includes("prompt"),
    JSON.stringify(node.modes));
}
try { fs.rmSync(readyDir, { recursive: true, force: true }); } catch {}

// 路由必须在 catch-all 之前
const main = fs.readFileSync(path.join(ROOT, "apps", "pet", "main.js"), "utf8");
const at = main.indexOf('urlPath === "/api/pet/capabilities"');
const catchAll = main.indexOf('urlPath.startsWith("/api/")');
check("capabilities 路由存在且排在 catch-all 之前", at > 0 && catchAll > 0 && at < catchAll, `${at} < ${catchAll}`);

console.log(fail === 0 ? "RESULT PASS" : `RESULT FAIL (${fail})`);
process.exit(fail === 0 ? 0 : 1);