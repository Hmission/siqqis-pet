"use strict";

// 工坊能力图（壳侧读取）。判据与 tools/workshop/toolchain.py readiness() 必须一致，
// 由 test/workshop_capabilities.check.mjs 跨语言对照钉住，避免两边各写一套判据漂移。
// 入口恒可见：工坊是核心能力，缺件只报缺什么 + 方法指针，不隐藏入口。

const fs = require("fs");
const path = require("path");

const CONTRACT_DOC = "docs/ai/TOOLCHAIN_CONTRACT.md";

function readConfig(repoRoot) {
  try {
    return JSON.parse(fs.readFileSync(path.join(repoRoot, "config", "workshop.json"), "utf8"));
  } catch {
    return {};
  }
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
      "未配置生图 provider（可改用上传立绘，或走资产接入）", "051-生图"),
    stage("decompose", "拆层", seeReady, true,
      "See-through 未就位（需 GPU + 权重）", "052-拆层see-through"),
    stage("rig", "绑骨", psdReady, true,
      "PSD2Live.exe 未就位", "053-绑骨psd2live"),
    stage("package", "打包入衣橱", true, true, null, "04-皮肤管理--衣橱"),
  ];

  return {
    entry_visible: true,
    python: cfg.python || env.PET_WORKSHOP_PY || (process.platform === "win32" ? "python" : "python3"),
    image_provider: providerId
      ? { id: providerId, ready: generateReady }
      : { id: null, ready: false },
    stages,
    // 上传立绘入口零模型零工具，恒可跑；从零生成需三段齐备
    runnable_entries: seeReady && psdReady ? ["prompt", "image"] : ["image"],
    ai_contracts: {
      asset_import: "docs/ai/ASSET_IMPORT_CONTRACT.md",
      hook_install: "docs/ai/HOOK_INSTALL_CONTRACT.md",
      toolchain: CONTRACT_DOC,
    },
  };
}

module.exports = { buildWorkshopCapabilities, readConfig };