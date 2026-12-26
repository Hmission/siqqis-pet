"use strict";
// 桌宠「模型配置」本机存取（API Key / 模型名 / Base URL / Provider）。
// 写产品数据根 <SIQQIS_CORE_HOME>/engine/data/model_config.json（单发行包默认 <repo>/engine；gitignore / 不进 payload）。
// 状态响应永不含 api_key 明文；api_key 留空表示保持已有值，不回显。
const fs = require("fs");
const path = require("path");

const SCHEMA = "siqqis.model_config.v1";
const STATUS_SCHEMA = "siqqis.pet.model_config.v1";
const PROVIDERS = ["openai_compatible", "dashscope", "deepseek", "doubao", "ollama", "vllm"];
const LOCAL_PROVIDERS = new Set(["ollama", "vllm"]);

function resolveConfigPath(env = process.env, coreHome = "") {
  const raw = String(env.SIQQIS_MODEL_CONFIG_FILE || "").trim();
  if (raw) return raw;
  const home = String(coreHome || env.SIQQIS_CORE_HOME || "").trim();
  if (!home) return "";
  return path.join(home, "engine", "data", "model_config.json");
}

function _readRaw(file) {
  if (!file) return null;
  try {
    const data = JSON.parse(fs.readFileSync(file, "utf8"));
    return data && typeof data === "object" && !Array.isArray(data) ? data : null;
  } catch {
    return null;
  }
}

function _validEndpoint(v) {
  return /^https?:\/\/[^\s]+$/i.test(String(v || "").trim());
}

function readConfig(env = process.env, coreHome = "") {
  const file = resolveConfigPath(env, coreHome);
  const data = _readRaw(file);
  return { file, exists: Boolean(data), data };
}

function statusModelConfig(env = process.env, coreHome = "") {
  const home = String(coreHome || env.SIQQIS_CORE_HOME || "").trim();
  const file = resolveConfigPath(env, coreHome);
  const data = _readRaw(file);
  const base = {
    ok: true,
    schema: STATUS_SCHEMA,
    core_home_configured: Boolean(home || String(env.SIQQIS_MODEL_CONFIG_FILE || "").trim()),
  };
  if (!data || !data.endpoint || !data.model) {
    return { ...base, state: "not_configured", source: "none", model: "", endpoint: "", provider: "", has_api_key: false, updated_at: null };
  }
  return {
    ...base,
    state: "configured",
    source: "local_file",
    model: String(data.model),
    endpoint: String(data.endpoint),
    provider: String(data.provider || "openai_compatible"),
    has_api_key: Boolean(String(data.api_key || "").trim()),
    updated_at: data.updated_at || null,
  };
}

function saveModelConfig(input = {}, env = process.env, coreHome = "") {
  const file = resolveConfigPath(env, coreHome);
  if (!file) {
    return { ok: false, code: "core_home_not_configured", error: "未配置 SIQQIS_CORE_HOME，无法定位产品数据根" };
  }
  if (input && input.clear === true) {
    try {
      if (fs.existsSync(file)) fs.unlinkSync(file);
    } catch (err) {
      return { ok: false, code: "delete_failed", error: String((err && err.message) || err) };
    }
    return statusModelConfig(env, coreHome);
  }
  const existing = _readRaw(file) || {};
  const endpointRaw = input.endpoint !== undefined ? String(input.endpoint || "").trim() : String(existing.endpoint || "").trim();
  const model = input.model !== undefined ? String(input.model || "").trim() : String(existing.model || "").trim();
  let provider = input.provider !== undefined ? String(input.provider || "").trim() : String(existing.provider || "openai_compatible").trim();
  if (!provider) provider = "openai_compatible";
  if (!PROVIDERS.includes(provider)) {
    return { ok: false, code: "invalid_provider", error: `不支持的 provider：${provider}` };
  }
  if (!_validEndpoint(endpointRaw)) {
    return { ok: false, code: "invalid_endpoint", error: "接口地址需以 http:// 或 https:// 开头" };
  }
  if (!model) {
    return { ok: false, code: "model_required", error: "请填写模型名" };
  }
  let apiKey = String(existing.api_key || "").trim();
  const providedKey = input.api_key === undefined || input.api_key === null ? "" : String(input.api_key).trim();
  if (input.clear_api_key === true) apiKey = "";
  else if (providedKey) apiKey = providedKey;
  if (!apiKey && !LOCAL_PROVIDERS.has(provider)) {
    return { ok: false, code: "api_key_required", error: "请填写 API Key（或保留已保存的 Key）" };
  }
  const doc = {
    schema: SCHEMA,
    updated_at: new Date().toISOString(),
    provider,
    endpoint: endpointRaw,
    model,
    api_key: apiKey,
  };
  const tmp = `${file}.${process.pid}.tmp`;
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(tmp, JSON.stringify(doc, null, 2) + "\n", { encoding: "utf8", mode: 0o600 });
    try { fs.chmodSync(tmp, 0o600); } catch { /* Windows 无 chmod 语义，忽略 */ }
    fs.renameSync(tmp, file);
  } catch (err) {
    try { fs.rmSync(tmp, { force: true }); } catch { /* ignore */ }
    return { ok: false, code: "write_failed", error: String((err && err.message) || err) };
  }
  return statusModelConfig(env, coreHome);
}

module.exports = {
  SCHEMA,
  STATUS_SCHEMA,
  PROVIDERS,
  resolveConfigPath,
  readConfig,
  statusModelConfig,
  saveModelConfig,
};
