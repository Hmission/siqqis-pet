// 形象包接入器门：正负对照 + 零残留断言。
// 契约真源 docs/ai/ASSET_IMPORT_CONTRACT.md；工具 scripts/petpack_import.py。
// 为什么要有这道门：接入器是"用户把 zip 丢给 AI"的唯一入口，负例漏一个就是
// 路径穿越/zip 炸弹/可执行代码直通衣橱。且"拒绝"必须证明零残留，
// 否则失败重试会污染真实 petpacks 目录。
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import crypto from "node:crypto";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PY = process.env.PET_PYTHON || (process.platform === "win32" ? "python" : "python3");
const TOOL = path.join(ROOT, "scripts", "petpack_import.py");

let fail = 0;
const check = (name, ok, detail) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${detail ? " — " + detail : ""}`);
  if (!ok) fail++;
};

const SANDBOX = fs.mkdtempSync(path.join(os.tmpdir(), "petpack-import-"));
const PACKS = path.join(SANDBOX, "apps", "pet", "public", "petpacks");
fs.mkdirSync(PACKS, { recursive: true });

// ── 夹具（用 Python stdlib 造 zip；Node 没有内置 zip 写入）──
const fx = `
import json, sys, zipfile
from pathlib import Path
base = Path(sys.argv[1])

def write(p, s):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8")

def pack(dst, pid, name=None):
    write(dst / "manifest.json", json.dumps({
        "id": pid, "name": name or pid, "model": "model/model.model3.json",
    }, ensure_ascii=False))
    write(dst / "model" / "model.model3.json", json.dumps({"Version": 3}))

pack(base / "good", "goodpet", "Good Pet")
pack(base / "good2", "goodpet2", "Good Pet 2")
pack(base / "badsameid", "goodpet", "Different Name Same Id")

with zipfile.ZipFile(base / "good.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", (base / "good" / "manifest.json").read_text(encoding="utf-8"))
    z.writestr("model/model.model3.json", '{"Version": 3}')

with zipfile.ZipFile(base / "bad2.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", '{"id":"goodpet2","name":"x","model":"model/model.model3.json"}')
    z.writestr("model/model.model3.json", '{"Version": 3}')

# 1) 路径穿越
with zipfile.ZipFile(base / "bad_traversal.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("../evil.txt", "x")
    z.writestr("manifest.json", '{"id":"travpet","name":"t","model":"model/model.model3.json"}')

# 2) 可执行代码（扩展名）
with zipfile.ZipFile(base / "bad_exe.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", '{"id":"exepet","name":"e","model":"model/model.model3.json"}')
    z.writestr("model/model.model3.json", '{"Version": 3}')
    z.writestr("run.exe", "MZ\\x90\\x00")

# 2b) 可执行代码（伪装扩展名，魔数判定）
with zipfile.ZipFile(base / "bad_magic.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", '{"id":"magicpet","name":"m","model":"model/model.model3.json"}')
    z.writestr("model/model.model3.json", '{"Version": 3}')
    z.writestr("innocent.png", "MZ\\x90\\x00payload")

# 3) zip 炸弹（高压缩比）
with zipfile.ZipFile(base / "bad_bomb.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", '{"id":"bombpet","name":"b","model":"model/model.model3.json"}')
    z.writestr("model/model.model3.json", '{"Version": 3}')
    z.writestr("padding.bin", b"\\x00" * (2 * 1024 * 1024))

# 4) 非法 id
write(base / "bad_id" / "manifest.json", '{"id":"BadPet!","name":"b","model":"model/model.model3.json"}')
write(base / "bad_id" / "model" / "model.model3.json", '{"Version": 3}')

# 5) 缺键（无 model）
write(base / "bad_nokey" / "manifest.json", '{"id":"nokeypet","name":"n"}')

# 6) model 指向不存在的文件
write(base / "bad_modelmissing" / "manifest.json", '{"id":"modelmissing","name":"m","model":"model/model.model3.json"}')
`;
const fxPath = path.join(SANDBOX, "fixtures.py");
fs.writeFileSync(fxPath, fx, "utf8");
const fxA = spawnSync(PY, [fxPath, SANDBOX], { encoding: "utf8", env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
if (fxA.status !== 0) {
  console.log(`FAIL 夹具生成 — ${fxA.stderr || fxA.stdout}`);
  process.exit(1);
}

fs.writeFileSync(
  path.join(PACKS, "index.json"),
  JSON.stringify({ schema: "siqqis.petpacks.v1", packs: [] }, null, 1) + "\n",
  "utf8"
);

const sha256 = (p) => crypto.createHash("sha256").update(fs.readFileSync(p)).digest("hex");
const listPacks = () => fs.readdirSync(PACKS).sort();
const indexText = () => fs.readFileSync(path.join(PACKS, "index.json"), "utf8");
// 临时目录才算残留。`.bak-<id>-<ts>` 是 --overwrite 的合法产物，
// 拒绝场景是否多出备份由 expectReject 的前后全量对账覆盖，不在此处混判。
const residue = () => listPacks().filter((n) => n.startsWith(".import-"));

function run(args) {
  const r = spawnSync(PY, [TOOL, "--packs-root", PACKS, "--json", ...args], {
    encoding: "utf8",
    cwd: ROOT,
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  let json = null;
  try {
    json = JSON.parse((r.stdout || "").trim().split("\n").pop());
  } catch {
    json = null;
  }
  return { code: r.status, json, stderr: r.stderr };
}

function expectReject(name, args, expectedCode) {
  const before = { packs: listPacks(), index: indexText() };
  const { code, json, stderr } = run(args);
  const after = { packs: listPacks(), index: indexText() };
  const clean = JSON.stringify(before) === JSON.stringify(after) && residue().length === 0;
  check(
    `${name} → 拒绝 ${expectedCode}`,
    code === 2 && json && json.ok === false && json.rejected === expectedCode,
    json ? `got ${json.rejected}: ${json.detail}` : `无 JSON（stderr: ${(stderr || "").slice(0, 120)}）`
  );
  check(`${name} → 零残留`, clean, clean ? "" : `packs=${after.packs.join(",")} 残留=${residue().join(",")}`);
}

// ── 正例 1：目录接入 ──
{
  const { code, json } = run(["--src", path.join(SANDBOX, "good")]);
  check("目录接入 → exit 0", code === 0, `code=${code}`);
  check("目录接入 → installed/indexed 真", !!(json && json.states && json.states.installed && json.states.indexed));
  check("目录接入 → 未构建如实报 false", !!(json && json.states && json.states.built === false));
  check("目录接入 → 给下一步构建命令", !!(json && Array.isArray(json.next_step) && json.next_step.length === 3));
  const idx = JSON.parse(indexText());
  check("目录接入 → index 新增条目", idx.packs.some((p) => p.id === "goodpet"));
  check("目录接入 → 目标目录落位", fs.existsSync(path.join(PACKS, "goodpet", "model", "model.model3.json")));
  check("目录接入 → 无临时残留", residue().length === 0);
}

// ── 负例 5：同名覆盖（必须在无 --overwrite 时拒绝）──
expectReject("同名覆盖", ["--src", path.join(SANDBOX, "badsameid")], "NAME_CONFLICT");

// ── 正例 2：--overwrite 覆盖并备份 ──
{
  const { code, json } = run(["--src", path.join(SANDBOX, "badsameid"), "--overwrite"]);
  check("覆盖接入 → exit 0", code === 0, `code=${code}`);
  check("覆盖接入 → 备份存在", !!(json && json.backup && fs.existsSync(json.backup)));
  const idx = JSON.parse(indexText());
  const hit = idx.packs.filter((p) => p.id === "goodpet");
  check("覆盖接入 → index 不重复登记", hit.length === 1, `count=${hit.length}`);
  check("覆盖接入 → index 名称已更新", hit[0] && hit[0].name === "Different Name Same Id", hit[0] && hit[0].name);
}

// ── 正例 3：zip 接入 + sha256 匹配 ──
{
  const digest = sha256(path.join(SANDBOX, "bad2.zip"));
  const { code, json } = run(["--src", path.join(SANDBOX, "bad2.zip"), "--sha256", digest]);
  check("zip 接入(sha256 匹配) → exit 0", code === 0, `code=${code}`);
  check("zip 接入 → 落位数 >0", !!(json && json.files > 0));
}

// ── 负例 1：路径穿越 ──
expectReject("路径穿越", ["--src", path.join(SANDBOX, "bad_traversal.zip")], "PATH_TRAVERSAL");
// ── 负例 2：可执行代码（扩展名 / 魔数）──
expectReject("可执行代码(扩展名)", ["--src", path.join(SANDBOX, "bad_exe.zip")], "EXECUTABLE");
expectReject("可执行代码(魔数伪装)", ["--src", path.join(SANDBOX, "bad_magic.zip")], "EXECUTABLE");
// ── 负例 3：zip 炸弹 ──
expectReject("zip 炸弹", ["--src", path.join(SANDBOX, "bad_bomb.zip")], "ARCHIVE_BOMB");
// ── 负例 4：非法 id ──
expectReject("非法 id", ["--src", path.join(SANDBOX, "bad_id")], "ILLEGAL_ID");
// ── 负例 6：缺键 / model 指向不存在 ──
expectReject("缺必填键", ["--src", path.join(SANDBOX, "bad_nokey")], "MISSING_KEY");
expectReject("model 文件不存在", ["--src", path.join(SANDBOX, "bad_modelmissing")], "MISSING_KEY");
// ── 负例 7：sha256 不匹配 ──
expectReject(
  "sha256 不匹配",
  ["--src", path.join(SANDBOX, "bad2.zip"), "--sha256", "0".repeat(64), "--id", "goodpet3"],
  "SHA256_MISMATCH"
);

// ── 清理 ──
fs.rmSync(SANDBOX, { recursive: true, force: true });

console.log(fail === 0 ? "\n[petpack_import] 全部通过" : `\n[petpack_import] ${fail} 项失败`);
process.exit(fail === 0 ? 0 : 1);
