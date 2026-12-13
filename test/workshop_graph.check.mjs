// 工坊能力图门：入口不因缺件消失；缺件必须给方法指针；未配置的 provider 不冒充就绪。
import { spawnSync } from "node:child_process";
import path from "node:path";
import fs from "node:fs";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PY = process.env.PET_WORKSHOP_PY || (process.platform === "win32" ? "python" : "python3");
const WS = path.join(ROOT, "tools", "workshop").replace(/\\/g, "\\\\");

const probe = `
import json, sys
sys.path.insert(0, r"${WS}")
import toolchain, providers
cfg = json.load(open(r"${path.join(ROOT, "config", "workshop.json").replace(/\\/g, "\\\\")}", encoding="utf-8"))
p = toolchain.resolve(cfg)
print(json.dumps({
  "stages": toolchain.readiness(p, cfg),
  "provider": (lambda x: x.id if x else None)(providers.load_provider(cfg, p["jobs_dir"])),
  "ids": providers.available_ids(),
}, ensure_ascii=False))
`;

const r = spawnSync(PY, ["-c", probe], { cwd: ROOT, encoding: "utf8", env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
if (r.status !== 0) {
  console.error("RESULT FAIL 无法读取能力图：", r.stderr || r.stdout);
  process.exit(1);
}
const g = JSON.parse(r.stdout.trim().split("\n").pop());

let fail = 0;
const check = (name, ok, detail) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " — " + detail : ""}`);
  if (!ok) fail++;
};

const stages = g.stages || [];
check("四阶段齐（generate/decompose/rig/package）",
  ["generate", "decompose", "rig", "package"].every((id) => stages.some((s) => s.id === id)),
  stages.map((s) => s.id).join(","));

for (const s of stages.filter((x) => !x.ready)) {
  check(`未就绪阶段 ${s.id} 带 missing 说明`, Boolean(s.missing), s.missing || "(空)");
  check(`未就绪阶段 ${s.id} 带 method_ref`, Boolean(s.method_ref), s.method_ref || "(空)");
  if (s.method_ref) {
    const [doc, anchor] = s.method_ref.split("#");
    check(`method_ref 文档存在 ${s.id}`, fs.existsSync(path.join(ROOT, doc)), doc);
    if (anchor) {
      const text = fs.readFileSync(path.join(ROOT, doc), "utf8");
      const norm = (s) => s.toLowerCase().replace(/[^\w\u4e00-\u9fff]+/g, "");
      const want = norm(anchor);
      const hit = text.split("\n").some((l) => /^#{2,4}\s/.test(l) && norm(l).includes(want));
      check(`method_ref 章节可定位 ${s.id}`, hit, anchor);
    }
  }
}

check("package 阶段恒就绪（零外部依赖）", (stages.find((s) => s.id === "package") || {}).ready === true);
check("出厂配置不预选任何 provider", g.provider === null, String(g.provider));
check("provider 注册表含 openai_compatible 与 local_monitor",
  g.ids.includes("openai_compatible") && g.ids.includes("local_monitor"), g.ids.join(","));

// 租约不得回流：产品不申请 GPU 特权
const runner = fs.readFileSync(path.join(ROOT, "tools", "workshop", "run_job.py"), "utf8");
check("run_job.py 无 GPU 租约残留", !/gpu[-_]lease|acquire_gpu_lease|_lease_heartbeat|king_approval/i.test(runner));

console.log(fail === 0 ? "RESULT PASS" : `RESULT FAIL (${fail})`);
process.exit(fail === 0 ? 0 : 1);