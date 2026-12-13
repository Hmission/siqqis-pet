// 工坊路径门：仓内路径按布局固定，外部工具未配置必须是 None，不许几何推导出假路径。
// 背景：工坊从 <spike>/workshop/ 迁到 <repo>/tools/workshop/ 后父级深度变了，
// PUBLIC/PACKS/SEE/PSD2LIVE/HF_HOME 五个派生路径曾同时指向不存在的位置却报"可用"。
import { spawnSync } from "node:child_process";
import path from "node:path";
import fs from "node:fs";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PY = process.env.PET_WORKSHOP_PY || (process.platform === "win32" ? "python" : "python3");

const probe = `
import json, sys
sys.path.insert(0, r"${path.join(ROOT, "tools", "workshop").replace(/\\/g, "\\\\")}")
import toolchain
p = toolchain.resolve({})
print(json.dumps({k: (str(v) if v else None) for k, v in p.items()}, ensure_ascii=False))
`;

const r = spawnSync(PY, ["-c", probe], { cwd: ROOT, encoding: "utf8", env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
if (r.status !== 0) {
  console.error("RESULT FAIL 无法解析工具链：", r.stderr || r.stdout);
  process.exit(1);
}
const p = JSON.parse(r.stdout.trim().split("\n").pop());

let fail = 0;
const check = (name, ok, detail) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " — " + detail : ""}`);
  if (!ok) fail++;
};

const expectPublic = path.join(ROOT, "apps", "pet", "public");
check("public_dir 指向 apps/pet/public", p.public_dir === expectPublic, p.public_dir);
check("packs_dir 指向 apps/pet/public/petpacks", p.packs_dir === path.join(expectPublic, "petpacks"), p.packs_dir);
check("packs_dir 真实存在", fs.existsSync(p.packs_dir), p.packs_dir);
check("jobs_dir 真实存在", fs.existsSync(p.jobs_dir), p.jobs_dir);

for (const k of ["see_dir", "see_python", "psd2live_exe", "model_cache_dir"]) {
  check(`空配置时 ${k} 为 None（不几何推导）`, p[k] === null, String(p[k]));
}

console.log(fail === 0 ? "RESULT PASS" : `RESULT FAIL (${fail})`);
process.exit(fail === 0 ? 0 : 1);