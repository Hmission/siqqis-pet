// 工坊能力图跨语言对照门：Node 壳侧与 Python 工具链侧的就绪判据必须逐项一致。
// 两边各写一套判据必然漂移，所以用同一份 config 喂两边，逐字段对照。
import fs from "node:fs";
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

const { buildWorkshopCapabilities } = require(path.join(ROOT, "apps", "pet", "workshop_capabilities.js"));

// 三种配置形态：出厂全空 / 只配生图 / 工具链指向不存在的路径
const cases = [
  { name: "出厂全空", cfg: { schema: "siqqis.workshop.v1", image_provider: null, providers: {}, toolchain: {} } },
  { name: "只配生图 provider", cfg: { image_provider: "openai_compatible", providers: { openai_compatible: { base_url: "http://127.0.0.1:9/v1" } }, toolchain: {} } },
  { name: "工具链指向不存在路径", cfg: { image_provider: null, providers: {}, toolchain: { see_through_dir: path.join(ROOT, "__nope__"), psd2live_exe: path.join(ROOT, "__nope__.exe") } } },
];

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
  check(`${c.name}：runnable_entries 只含 prompt/image`,
    node.runnable_entries.every((e) => e === "prompt" || e === "image"), node.runnable_entries.join(","));
  check(`${c.name}：上传立绘入口恒可跑`, node.runnable_entries.includes("image"));
}

// 路由必须在 catch-all 之前
const main = fs.readFileSync(path.join(ROOT, "apps", "pet", "main.js"), "utf8");
const at = main.indexOf('urlPath === "/api/pet/capabilities"');
const catchAll = main.indexOf('urlPath.startsWith("/api/")');
check("capabilities 路由存在且排在 catch-all 之前", at > 0 && catchAll > 0 && at < catchAll, `${at} < ${catchAll}`);

console.log(fail === 0 ? "RESULT PASS" : `RESULT FAIL (${fail})`);
process.exit(fail === 0 ? 0 : 1);