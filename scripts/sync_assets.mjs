#!/usr/bin/env node
// 把角色模型资产从模型部署仓同步到本仓的运行时目录。
//
// 为什么需要它：模型是外部资源，不进 git（.gitignore 已挡）。但运行时只认
// apps/pet/public/petpacks 这一个路径（唯一资产真源），所以中间必须有一步
// 显式同步 —— 不靠符号链接（跨盘/权限脆弱），也不靠改 main.js 加第二条路径
// （那会造出"两套真相"）。
//
// 用法：
//   $env:PET_MODELS_SRC="D:\models\petpacks"; npm run sync-assets
//   node scripts/sync_assets.mjs --src <dir> [--dry-run]
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DEST = path.join(ROOT, "apps", "pet", "public", "petpacks");

const args = process.argv.slice(2);
const opt = (name) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : undefined;
};
const dryRun = args.includes("--dry-run");
const srcRaw = opt("--src") || process.env.PET_MODELS_SRC;
if (!srcRaw) {
  console.error("✗ 必须显式设置 PET_MODELS_SRC（或传 --src）指向模型源目录。");
  console.error("  模型不进 git，不能依赖旧仓默认路径。");
  process.exit(2);
}
const src = path.resolve(srcRaw);

function sha256(file) {
  return createHash("sha256").update(fs.readFileSync(file)).digest("hex");
}

function copyTree(from, to) {
  fs.mkdirSync(to, { recursive: true });
  let n = 0;
  for (const entry of fs.readdirSync(from, { withFileTypes: true })) {
    const s = path.join(from, entry.name);
    const d = path.join(to, entry.name);
    if (entry.isDirectory()) n += copyTree(s, d);
    else {
      if (!dryRun) fs.copyFileSync(s, d);
      n++;
    }
  }
  return n;
}

console.log(`源: ${src}`);
console.log(`目标: ${DEST}`);
if (!fs.existsSync(src)) {
  console.error(`\n✗ 模型源不存在：${src}`);
  console.error("  请设置 PET_MODELS_SRC 指向模型部署仓的 petpacks 目录。");
  process.exit(2);
}
const indexFile = path.join(src, "index.json");
if (!fs.existsSync(indexFile)) {
  console.error(`\n✗ 模型源缺少 index.json：${src}`);
  process.exit(3);
}

const index = JSON.parse(fs.readFileSync(indexFile, "utf8"));
const packs = (index.packs || []).filter((p) => p && p.id);
if (!packs.length) {
  console.error("\n✗ index.json 里没有任何 packs");
  process.exit(4);
}

console.log(`包数: ${packs.length}`);
let total = 0;
const report = [];
for (const pack of packs) {
  const from = path.join(src, pack.id);
  if (!fs.existsSync(from)) {
    console.warn(`  [跳过] ${pack.id}：源目录不存在`);
    continue;
  }
  const to = path.join(DEST, pack.id);
  if (dryRun) {
    console.log(`  [dry-run] ${pack.id}`);
    continue;
  }
  const n = copyTree(from, to);
  total += n;
  // 用 manifest 作为该包的指纹（比整目录哈希便宜，也足够发现"换了包"）
  const manifest = path.join(to, "manifest.json");
  const digest = fs.existsSync(manifest) ? sha256(manifest).slice(0, 16) : "(no manifest)";
  report.push({ pack: pack.id, files: n, manifest: digest });
  console.log(`  [同步] ${pack.id}: ${n} 文件, manifest ${digest}`);
}

if (!dryRun) {
  fs.copyFileSync(indexFile, path.join(DEST, "index.json"));
  console.log(`\n✓ 完成，共 ${total} 个文件`);
  console.log("  清单已更新；模型目录被 .gitignore 排除，不会进 git。");
  if (report.length) {
    console.log("\n核对用指纹：");
    for (const r of report) console.log(`  ${r.pack}\t${r.manifest}\t${r.files} files`);
  }
}