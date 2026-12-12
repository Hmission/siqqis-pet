#!/usr/bin/env node
// V1 源发布包：跑 verify 门后，把独立仓打成 tar.gz（含 Electron 肢件与模型产物）。
// 模型体积大；--no-assets 供 CI 快速验证结构，正式发布默认带资产。
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const noAssets = args.includes("--no-assets");
const skipVerify = args.includes("--skip-verify");
const outIndex = args.indexOf("--out");
const OUT = path.resolve(ROOT, outIndex >= 0 ? args[outIndex + 1] : "package");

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

fs.mkdirSync(OUT, { recursive: true });
const name = `siqqis-pet-${version}${noAssets ? "-no-assets" : ""}`;
const archive = path.join(OUT, `${name}.tar.gz`);

const entries = [
  "apps/pet",
  "tools/workshop",
  "providers",
  "package.json",
  "package-lock.json",
  "README.md",
  "LICENSE",
  "ASSETS_LICENSE",
  "THIRD_PARTY_NOTICES.md",
  "TRADEMARK",
  "scripts/doctor.mjs",
  "scripts/pet_build.py",
  "scripts/sync_assets.mjs",
];
for (const entry of entries) {
  if (!fs.existsSync(path.join(ROOT, entry))) {
    console.error(`[package] missing entry: ${entry}`);
    process.exit(1);
  }
}

const tarArgs = ["-czf", path.relative(ROOT, archive).split(path.sep).join("/")];
if (noAssets) {
  tarArgs.push("--exclude=apps/pet/public/petpacks/*", "--exclude=apps/pet/dist/*");
}
tarArgs.push(...entries);
console.log(`[package] tar ${noAssets ? "(no assets)" : "(with assets)"} -> ${archive}`);
const rc = run("tar", tarArgs);
if (rc !== 0) {
  console.error(`[package] tar failed (rc=${rc})`);
  process.exit(1);
}
const size = fs.statSync(archive).size;
console.log(`[package] RESULT OK ${archive} (${(size / 1024 / 1024).toFixed(1)} MiB)`);
console.log("[package] 安装：解包后 npm install && npm start（Electron 为 devDependency；模型需随包或 PET_MODELS_SRC 同步）");