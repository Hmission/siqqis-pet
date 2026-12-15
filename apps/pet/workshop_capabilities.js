"use strict";

// 工坊能力图（壳侧读取）。判据与 tools/workshop/toolchain.py readiness() 必须一致，
// 由 test/workshop_capabilities.check.mjs 跨语言对照钉住，避免两边各写一套判据漂移。
// 入口恒可见：工坊是核心能力，缺件只报缺什么 + 方法指针，不隐藏入口。

const fs = require("fs");
const path = require("path");

const CONTRACT_DOC = "docs/ai/TOOLCHAIN_CONTRACT.md";

function mergeWorkshopConfig(base, local) {
  const out = { ...(base && typeof base === "object" ? base : {}) };
  if (!local || typeof local !== "object") return out;
  for (const [key, value] of Object.entries(local)) {
    if (key === "providers" || key === "toolchain") {
      out[key] = { ...(out[key] && typeof out[key] === "object" ? out[key] : {}), ...(value && typeof value === "object" ? value : {}) };
    } else if (value !== undefined) {
      out[key] = value;
    }
  }
  return out;
}

function localConfigPath(repoRoot) {
  const envPath = process.env.PET_WORKSHOP_LOCAL_CONFIG;
  if (envPath !== undefined) return envPath; // 显式设空 = 禁用本机覆盖（测试/CI 用）
  return path.join(repoRoot, "config", "workshop.local.json");
}

function readConfig(repoRoot) {
  let base = {};
  try {
    base = JSON.parse(fs.readFileSync(path.join(repoRoot, "config", "workshop.json"), "utf8"));
  } catch {
    base = {};
  }
  const lp = localConfigPath(repoRoot);
  if (lp) {
    try {
      const local = JSON.parse(fs.readFileSync(lp, "utf8"));
      return mergeWorkshopConfig(base, local);
    } catch {
      /* 本机覆盖缺失/坏 JSON：回退出厂配置，不假绿 */
    }
  }
  return base;
}

function exists(p) {
  return Boolean(p) && fs.existsSync(p);
}

function stage(id, label, ready, required, missing, section) {
  return {
    id,
    label,
    ready: Boolean(ready),
    required,
    missing: ready ? null : missing,
    method_ref: ready ? null : `${CONTRACT_DOC}#${section}`,
  };
}

function buildWorkshopCapabilities(repoRoot, options = {}) {
  const cfg = options.config || readConfig(repoRoot);
  const tc = cfg.toolchain || {};
  const env = options.env || process.env;
  const pick = (key, envKey) => tc[key] || env[envKey] || null;

  const seeDir = pick("see_through_dir", "PET_SEE_THROUGH_DIR");
  let seePy = pick("see_through_python", "PET_SEE_THROUGH_PY");
  if (seeDir && !seePy) {
    const cand = path.join(seeDir, ".venv3", "Scripts", "python.exe");
    seePy = fs.existsSync(cand) ? cand : null;
  }
  const psd2live = pick("psd2live_exe", "PET_PSD2LIVE_EXE");

  const providerId = cfg.image_provider || null;
  const providerCfg = (cfg.providers || {})[providerId] || {};
  const generateReady = Boolean(providerId && (providerCfg.base_url || providerCfg.monitor_base));

  const seeReady = exists(seeDir) && exists(seePy);
  const psdReady = exists(psd2live);

  const stages = [
    stage("generate", "生成原图", generateReady, false,
      "未配置生图 provider（仅文字生成需要；可改用上传图片）", "051-生图"),
    stage("decompose", "拆层", seeReady, true,
      "See-through 未就位（需 GPU + 权重）", "052-拆层see-through"),
    stage("rig", "绑骨", psdReady, true,
      "PSD2Live.exe 未就位", "053-绑骨psd2live"),
    stage("package", "打包入衣橱", true, true, null, "04-皮肤管理--衣橱"),
  ];

  // 模式就绪：上传图片仍需拆层+绑骨；文字生成再加生图 provider。未就绪不冒充可跑。
  const modes = {
    prompt: { ready: generateReady && seeReady && psdReady },
    image: { ready: seeReady && psdReady },
  };
  const runnable_entries = [];
  if (modes.prompt.ready) runnable_entries.push("prompt");
  if (modes.image.ready) runnable_entries.push("image");

  return {
    entry_visible: true,
    python: cfg.python || env.PET_WORKSHOP_PY || (process.platform === "win32" ? "python" : "python3"),
    image_provider: providerId
      ? { id: providerId, ready: generateReady }
      : { id: null, ready: false },
    stages,
    modes,
    ready: seeReady && psdReady,
    runnable_entries,
    ai_contracts: {
      asset_import: "docs/ai/ASSET_IMPORT_CONTRACT.md",
      hook_install: "docs/ai/HOOK_INSTALL_CONTRACT.md",
      toolchain: CONTRACT_DOC,
    },
  };
}

module.exports = { buildWorkshopCapabilities, readConfig, mergeWorkshopConfig };