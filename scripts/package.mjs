#!/usr/bin/env node
// 源发布包：跑 verify 门后，把独立仓打成 tar.gz。
//
// 三档资产口径（2026-12-14 起）：
//   默认        只带 index.json + 默认形象包 + _platforms/_skins/_motions，其余包由 sync-assets 按需拉
//   --all-assets 带全量形象包（内部/离线分发用）
//   --no-assets  不带任何形象与 dist（CI 快速验结构用）
//
// 打完做包内容自检：必含件在、被裁的包不在。只看 tar 退出码等于没验。
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const noAssets = args.includes("--no-assets");
const allAssets = args.includes("--all-assets");
const skipVerify = args.includes("--skip-verify");
const outIndex = args.indexOf("--out");
const OUT = path.resolve(ROOT, outIndex >= 0 ? args[outIndex + 1] : "package");

if (noAssets && allAssets) {
  console.error("[package] --no-assets 与 --all-assets 互斥");
  process.exit(2);
}

function run(command, argv, options = {}) {
  const result = spawnSync(command, argv, { cwd: ROOT, stdio: "inherit", ...options });
  if (result.error) throw result.error;
  return result.status === null ? 1 : result.status;
}

const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, "package.json"), "utf8"));
const version = pkg.version || "0.0.0";

if (!skipVerify) {
  console.log("[package] running verify gate…");
  const rc = run(process.execPath, [path.join(ROOT, "scripts", "verify.mjs")]);
  if (rc !== 0) {
    console.error(`[package] verify failed (rc=${rc}); package aborted`);
    process.exit(1);
  }
}

// ── 资产口径：默认包从 index.json 读，不写死包名 ──
const PACKS_DIR = path.join(ROOT, "apps", "pet", "public", "petpacks");
const DIST_DIR = path.join(ROOT, "apps", "pet", "dist");
const index = JSON.parse(fs.readFileSync(path.join(PACKS_DIR, "index.json"), "utf8"));
const defaultPacks = (index.packs || []).filter((p) => p && p.default).map((p) => p.id);
if (!noAssets && !allAssets && defaultPacks.length === 0) {
  console.error("[package] index.json 无 default 包；默认口径无资产可带（用 --all-assets 或先标 default）");
  process.exit(1);
}

const packDirs = fs
  .readdirSync(PACKS_DIR, { withFileTypes: true })
  .filter((d) => d.isDirectory() && !d.name.startsWith("_"))
  .map((d) => d.name);
const distDirs = fs.existsSync(DIST_DIR)
  ? fs.readdirSync(DIST_DIR, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name)
  : [];

const dropPacks = noAssets ? packDirs : allAssets ? [] : packDirs.filter((id) => !defaultPacks.includes(id));
const dropDist = noAssets ? distDirs : allAssets ? [] : distDirs.filter((id) => !defaultPacks.includes(id));

fs.mkdirSync(OUT, { recursive: true });
const name = `siqqis-pet-${version}${noAssets ? "-no-assets" : allAssets ? "-full" : ""}`;
const archive = path.join(OUT, `${name}.tar.gz`);

// 发行必含件：缺一件就是发出去装不上/用不了
const entries = [
  "apps/pet",
  "vendor",
  "tools/workshop",
  "tools/launcher",
  "tools/brand",
  "tools/gen_brand_icons.py",
  "providers",
  "config",
  "docs/ai",
  "docs/ui",
  "docs/distribution",
  "docs/INDEX.md",
  "docs/APP_INTRO_COPY.md",
  "install.md",
  "launcher.env",
  "start_pet.cmd",
  "restart_pet.cmd",
  "硅炁桌宠.exe",
  "package.json",
  "package-lock.json",
  "README.md",
  "CHANGELOG.md",
  "CONTRIBUTING.md",
  "CODE_OF_CONDUCT.md",
  "SECURITY.md",
  "LICENSE",
  "ASSETS_LICENSE",
  "THIRD_PARTY_NOTICES.md",
  "TRADEMARK",
  "scripts/doctor.mjs",
  "scripts/pet_build.py",
  "scripts/sync_assets.mjs",
  "scripts/moc3_mesh.py",
  "scripts/petpack_import.py",
  "scripts/lint_frontend.mjs",
  "scripts/restart_pet.ps1",
  "scripts/hooks",
];
for (const entry of entries) {
  if (!fs.existsSync(path.join(ROOT, entry))) {
    console.error(`[package] missing entry: ${entry}`);
    process.exit(1);
  }
}

const tarArgs = ["-czf", path.relative(ROOT, archive).split(path.sep).join("/"), "--exclude=*.bak*"];
if (noAssets) {
  tarArgs.push("--exclude=apps/pet/public/petpacks/*", "--exclude=apps/pet/dist/*");
} else {
  for (const id of dropPacks) {
    tarArgs.push(`--exclude=apps/pet/public/petpacks/${id}`);
    tarArgs.push(`--exclude=apps/pet/public/petpacks/${id}/*`);
  }
  for (const id of dropDist) {
    tarArgs.push(`--exclude=apps/pet/dist/${id}`);
    tarArgs.push(`--exclude=apps/pet/dist/${id}/*`);
  }
}
tarArgs.push(...entries);

const mode = noAssets ? "no assets" : allAssets ? "all assets" : "default pack only";
console.log(`[package] tar (${mode}) -> ${archive}`);
if (run("tar", tarArgs) !== 0) {
  console.error("[package] tar failed");
  process.exit(1);
}

// ── 包内容自检（退出码 0 不代表包对）──
const listing = spawnSync("tar", ["-tzf", path.relative(ROOT, archive).split(path.sep).join("/")], {
  cwd: ROOT,
  encoding: "utf8",
  maxBuffer: 256 * 1024 * 1024,
});
if (listing.status !== 0) {
  console.error(`[package] 无法读取包清单: ${(listing.stderr || "").slice(0, 200)}`);
  process.exit(1);
}
const members = listing.stdout || "";
const mustHave = [
  "config/platforms.json",
  "config/status_contract.json",
  "config/petpack_import.json",
  "scripts/hooks/pet_activity_hook.py",
  "scripts/hooks/install_hook.py",
  "docs/ai/ASSET_IMPORT_CONTRACT.md",
  "docs/ai/TOOLCHAIN_CONTRACT.md",
  "docs/ai/HOOK_INSTALL_CONTRACT.md",
  "vendor/mochi2d",
  "硅炁桌宠.exe",
  "launcher.env",
  "install.md",
];
const missing = mustHave.filter((m) => !members.includes(m));
if (missing.length) {
  console.error(`[package] 包内缺必含件: ${missing.join(", ")}`);
  process.exit(1);
}
if (members.includes("petpacks/index.json") && !noAssets) {
  for (const id of defaultPacks) {
    if (!members.includes(`petpacks/${id}/`)) {
      console.error(`[package] 默认包未入包: ${id}`);
      process.exit(1);
    }
  }
}
const leaked = dropPacks.filter((id) => members.includes(`petpacks/${id}/`));
if (leaked.length) {
  console.error(`[package] 被裁的包仍在包里: ${leaked.join(", ")}`);
  process.exit(1);
}
const backups = members.split("\n").filter((m) => m.includes(".bak"));
if (backups.length) {
  console.error(`[package] 包内混入开发期备份: ${backups.slice(0, 5).join(", ")}`);
  process.exit(1);
}

const size = fs.statSync(archive).size;
console.log(`[package] RESULT OK ${archive} (${(size / 1024 / 1024).toFixed(1)} MiB, mode=${mode})`);
console.log(`[package] 默认包: ${defaultPacks.join(",") || "(none)"} · 裁掉: ${dropPacks.length} 个形象包`);
console.log("[package] 安装：解包后 npm install && npm start（Electron 为 devDependency；缺的形象由 sync-assets 或 ASSET_IMPORT_CONTRACT 补）");
