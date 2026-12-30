#!/usr/bin/env node
// 源发布包：跑 verify 门后，把「单发行包」（桌宠壳 + 内嵌 siqqis 核心）打成 tar.gz。
//
// 单发行包口径（0.5.0 起）：本仓即全部发行内容 ——
//   apps/ 桌宠壳 · engine/ 硅炁核心（core 8899 + 数据根 engine/data）· ui/ 身体窗口
//   install.py / launch.py / scan_purity.py / tests/ / scripts/ · 设计文档
//
// 三档资产口径：
//   默认        只带 index.json + 默认形象包 + _platforms/_skins/_motions/_expressions
//   --all-assets 带全量形象包（内部/离线分发用）
//   --no-assets  不带任何形象与 dist（CI 快速验结构用）
//
// 文件清单来源 = git ls-files（tracked 文件）+ 未跟踪的形象资产（按口径裁剪）；
// 运行期数据（engine/data 未跟踪部分、日志、密钥、备份）永不入包。
// 打完做包内容自检：必含件在、被裁的包与运行期/密钥文件不在。只看 tar 退出码等于没验。
import fs from "node:fs";
import os from "node:os";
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
const sharedPackDirs = fs
  .readdirSync(PACKS_DIR, { withFileTypes: true })
  .filter((d) => d.isDirectory() && d.name.startsWith("_"))
  .map((d) => d.name);
const distDirs = fs.existsSync(DIST_DIR)
  ? fs.readdirSync(DIST_DIR, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name)
  : [];

const includePackDirs = noAssets
  ? []
  : allAssets
    ? [...sharedPackDirs, ...packDirs]
    : [...sharedPackDirs, ...defaultPacks.filter((id) => packDirs.includes(id))];
const includeDistDirs = noAssets
  ? []
  : allAssets
    ? distDirs
    : distDirs.filter((id) => defaultPacks.includes(id));
const dropPacks = packDirs.filter((id) => !includePackDirs.includes(id));
const dropDist = distDirs.filter((id) => !includeDistDirs.includes(id));

fs.mkdirSync(OUT, { recursive: true });
const name = `siqqis-pet-${version}${noAssets ? "-no-assets" : allAssets ? "-full" : ""}`;
const archive = path.join(OUT, `${name}.tar.gz`);

// ── 单发行包必含顶层（缺一件就是发出去装不上/用不了）──
const requiredTop = [
  "apps/pet",
  "engine",
  "ui",
  "social",
  "adapters",
  "tests",
  "vendor",
  "tools/workshop",
  "tools/launcher",
  "providers",
  "config",
  "docs/design",
  "docs/ai",
  "docs/ui",
  "install.md",
  "install.py",
  "launch.py",
  "scan_purity.py",
  "siqqis.plugin.json",
  "quickstart.json",
  ".version",
  "NOTICE",
  "launcher.env",
  "start_pet.cmd",
  "restart_pet.cmd",
  "硅炁桌宠.exe",
  "package.json",
  "package-lock.json",
  "README.md",
  "CHANGELOG.md",
  "LICENSE",
  "ASSETS_LICENSE",
  "THIRD_PARTY_NOTICES.md",
  "TRADEMARK",
  "scripts/verify.mjs",
  "scripts/hooks",
  "scripts/siqqis_ops.py",
  "AGENTS.md",
  "engine/.qoder/settings.json",
  ".githooks/pre-commit",
];
for (const entry of requiredTop) {
  if (!fs.existsSync(path.join(ROOT, entry))) {
    console.error(`[package] missing entry: ${entry}`);
    process.exit(1);
  }
}

function toPosix(rel) {
  return rel.split(path.sep).join("/");
}

function isSecretLike(rel) {
  const base = rel.split("/").pop();
  if (base === ".env") return true;
  if (base.startsWith(".env.") && !base.endsWith(".example")) return true;
  if (base === "model_config.json") return true;
  return false;
}

function isRuntimeNoise(rel) {
  return (
    rel.startsWith(".github/") ||
    rel === ".gitignore" ||
    rel.includes("/__pycache__/") ||
    rel.endsWith(".pyc") ||
    rel.endsWith(".bak") ||
    rel.includes(".bak-") ||
    rel.includes(".bak.") ||
    rel.startsWith("engine/logs/") ||
    rel.startsWith("engine/_hot_data/") ||
    rel.includes("/.pytest_cache/") ||
    /(^|\/)\.pytest_cache\//.test(rel) ||
    /\.db($|-)/.test(baseOf(rel)) ||
    /\.sqlite3?$/.test(baseOf(rel))
  );
}

function baseOf(rel) {
  return rel.split("/").pop();
}

function walkFiles(absDir, out) {
  if (!fs.existsSync(absDir)) return;
  for (const entry of fs.readdirSync(absDir, { withFileTypes: true })) {
    const abs = path.join(absDir, entry.name);
    if (entry.isDirectory()) {
      walkFiles(abs, out);
    } else if (entry.isFile()) {
      const rel = toPosix(path.relative(ROOT, abs));
      if (isRuntimeNoise(rel) || isSecretLike(rel)) continue;
      out.push(rel);
    }
  }
}

// ── 清单 = git tracked（去掉开发/运行噪声）+ 未跟踪形象资产 ──
const trackedRun = spawnSync("git", ["ls-files", "-z"], {
  cwd: ROOT,
  maxBuffer: 256 * 1024 * 1024,
});
if (trackedRun.status !== 0) {
  console.error(`[package] git ls-files failed: ${(trackedRun.stderr || "").toString().slice(0, 200)}`);
  process.exit(1);
}
const trackedFiles = trackedRun.stdout
  .toString("utf8")
  .split("\0")
  .filter(Boolean)
  .map(toPosix);

const files = new Set();
for (const rel of trackedFiles) {
  if (isRuntimeNoise(rel) || isSecretLike(rel)) continue;
  if (!fs.existsSync(path.join(ROOT, rel))) continue;
  files.add(rel);
}

// 未跟踪形象资产（按资产口径裁剪）
const assetFiles = [];
for (const id of includePackDirs) {
  const dir = path.join(PACKS_DIR, id);
  if (fs.existsSync(dir)) walkFiles(dir, assetFiles);
}
for (const id of includeDistDirs) {
  const dir = path.join(DIST_DIR, id);
  if (fs.existsSync(dir)) walkFiles(dir, assetFiles);
}
for (const rel of assetFiles) files.add(rel);

const fileList = [...files].sort();
const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-pkg-"));
const manifest = path.join(tmpDir, "files.txt");
fs.writeFileSync(manifest, fileList.join("\n") + "\n", "utf8");

const relArchive = toPosix(path.relative(ROOT, archive));
const mode = noAssets ? "no assets" : allAssets ? "all assets" : "default pack only";
console.log(`[package] tar (${mode}) ${fileList.length} files -> ${archive}`);
const tarRc = run("tar", ["-czf", relArchive, "-T", manifest]);
fs.rmSync(tmpDir, { recursive: true, force: true });
if (tarRc !== 0) {
  console.error("[package] tar failed");
  process.exit(1);
}

// ── 包内容自检（退出码 0 不代表包对）──
const listing = spawnSync("tar", ["-tzf", relArchive], {
  cwd: ROOT,
  encoding: "utf8",
  maxBuffer: 512 * 1024 * 1024,
});
if (listing.status !== 0) {
  console.error(`[package] 无法读取包清单: ${(listing.stderr || "").slice(0, 200)}`);
  process.exit(1);
}
const members = listing.stdout || "";
const memberSet = new Set(members.split(/\r?\n/).filter(Boolean));
const hasMember = (rel) => memberSet.has(rel);
const hasPrefix = (prefix) => members.includes(prefix);

const mustHaveFiles = [
  "config/platforms.json",
  "config/status_contract.json",
  "config/petpack_import.json",
  "scripts/hooks/pet_activity_hook.py",
  "scripts/hooks/install_hook.py",
  "docs/ai/ASSET_IMPORT_CONTRACT.md",
  "docs/ai/TOOLCHAIN_CONTRACT.md",
  "docs/ai/HOOK_INSTALL_CONTRACT.md",
  "docs/design/CORE_RUNTIME.md",
  "docs/BRAND_NEUTRALITY_CONTRACT.md",
  "engine/scripts/ops/siqqis_core_supervisor.py",
  "engine/siqqis_core/src/siqqis_core/api/serve.py",
  "engine/siqqis_core/src/siqqis_core/api/siqqis_core_router.py",
  "engine/siqqis_core/src/siqqis_core/api/firewall_router.py",
  "engine/siqqis_core/src/siqqis_core/firewall/mount.py",
  "engine/siqqis_core/src/siqqis_core/firewall/paths.py",
  "engine/siqqis_core/src/siqqis_core/firewall/deception.py",
  "engine/siqqis_core/src/siqqis_core/services/siqqis/knowledge_overview_body.py",
  "docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md",
  "docs/ui/PET_UI_MICROCOPY_AUDIT.md",
  "engine/scripts/firewall/honey_trap_endpoint.py",
  "engine/scripts/firewall/prompt_bomb_middleware.py",
  "engine/scripts/firewall/honey_trap_registry.py",
  "engine/scripts/firewall/deception_banner.py",
  "engine/scripts/firewall/prompt_bomb_templates.py",
  "engine/scripts/firewall/arsenal_toggle.py",
  "engine/scripts/firewall/detector.py",
  "engine/config/firewall/arsenal.yaml",
  "engine/config/firewall/eggshell.yaml",
  "docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md",
  "engine/siqqis_core/src/siqqis_core/model_config.py",
  "engine/config/repo_registry.json",
  "engine/requirements.txt",
  "engine/scripts/governance/repo_pulse.py",
  "engine/database/bridges/memory_bridge.py",
  "engine/scripts/agent/memory_cli.py",
  "engine/siqqis_core/src/siqqis_core/services/siqqis/memory_body.py",
  "docs/ui/EMBODIMENT_MEMORY_CONTRACT.md",
  "engine/scripts/search/build_product_kg.py",
  "engine/scripts/search/kg_confidence.py",
  "engine/scripts/search/kg_preflight.py",
  "engine/siqqis_core/src/siqqis_core/services/siqqis/kg_body.py",
  "docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md",
  "engine/siqqis_core/src/siqqis_core/services/siqqis/projects_body.py",
  "docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md",
  "engine/LICENSE",
  "ui/index.html",
  "ui/body.js",
  "tests/test_core_profile.py",
  "install.py",
  "launch.py",
  "scan_purity.py",
  "siqqis.plugin.json",
  "apps/pet/embodiment/core_lifecycle.js",
  "apps/pet/embodiment/model_config.js",
  "apps/pet/embodiment/panel_bounds.js",
  "apps/pet/main.js",
  "硅炁桌宠.exe",
  "launcher.env",
  "install.md",
];
const missing = mustHaveFiles.filter((m) => !hasMember(m));
if (missing.length) {
  console.error(`[package] 包内缺必含件: ${missing.join(", ")}`);
  process.exit(1);
}
if (!hasPrefix("vendor/mochi2d/")) {
  console.error("[package] 包内缺 vendor/mochi2d");
  process.exit(1);
}
if (!noAssets) {
  for (const id of defaultPacks) {
    if (!hasPrefix(`apps/pet/public/petpacks/${id}/`)) {
      console.error(`[package] 默认包未入包: ${id}`);
      process.exit(1);
    }
  }
}
const leaked = [];
for (const id of dropPacks) {
  if (hasPrefix(`apps/pet/public/petpacks/${id}/`)) leaked.push(`petpacks/${id}`);
  if (hasPrefix(`apps/pet/dist/${id}/`)) leaked.push(`dist/${id}`);
}
for (const id of dropDist) {
  if (hasPrefix(`apps/pet/dist/${id}/`)) leaked.push(`dist/${id}`);
}
if (leaked.length) {
  console.error(`[package] 被裁的包仍在包里: ${[...new Set(leaked)].join(", ")}`);
  process.exit(1);
}

const forbidden = [];
for (const m of memberSet) {
  const base = baseOf(m);
  if (m.includes(".bak")) forbidden.push(m);
  else if (base === ".env" || (base.startsWith(".env.") && !base.endsWith(".example"))) forbidden.push(m);
  else if (base === "model_config.json") forbidden.push(m);
  else if (/\.db($|-)/.test(base) || /\.sqlite3?$/.test(base)) forbidden.push(m);
  else if (m.includes("__pycache__") || m.endsWith(".pyc")) forbidden.push(m);
  else if (m.startsWith("engine/logs/") || m.startsWith("engine/_hot_data/")) forbidden.push(m);
  else if (m.startsWith("node_modules/") || m.startsWith("social/node_modules/")) forbidden.push(m);
}
if (forbidden.length) {
  console.error(`[package] 包内混入运行期/密钥/备份文件: ${forbidden.slice(0, 5).join(", ")}`);
  process.exit(1);
}

const size = fs.statSync(archive).size;
console.log(`[package] RESULT OK ${archive} (${(size / 1024 / 1024).toFixed(1)} MiB, mode=${mode})`);
console.log(`[package] 默认包: ${defaultPacks.join(",") || "(none)"} · 裁掉: ${dropPacks.length} 个形象包`);
console.log("[package] 安装：解包到目标目录（建议 D 盘独立目录，如 D:\\siqqis）→ npm install → npm start（或双击 硅炁桌宠.exe）；模型 Key 在桌宠「对话 → 模型设置」填写；详见 install.md");
