"use strict";
// 守卫：桌宠「模型配置」本机读写（密钥不回显/留空保持/清除/校验）。
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const MC = require("../apps/pet/embodiment/model_config.js");

function tmpHome() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-model-cfg-"));
}

test("resolveConfigPath: core home + env override", () => {
  const home = "X:\\siqqis";
  assert.equal(MC.resolveConfigPath({}, home), path.join(home, "engine", "data", "model_config.json"));
  assert.equal(MC.resolveConfigPath({ SIQQIS_MODEL_CONFIG_FILE: "C:\\tmp\\m.json" }, home), "C:\\tmp\\m.json");
  assert.equal(MC.resolveConfigPath({}, ""), "");
});

test("status not_configured without file and without core home", () => {
  const home = tmpHome();
  const st = MC.statusModelConfig({}, home);
  assert.equal(st.ok, true);
  assert.equal(st.state, "not_configured");
  assert.equal(st.has_api_key, false);
  assert.equal(st.core_home_configured, true);
  const st2 = MC.statusModelConfig({}, "");
  assert.equal(st2.core_home_configured, false);
});

test("save writes config, status never leaks api_key, empty key keeps existing", () => {
  const home = tmpHome();
  const env = { SIQQIS_CORE_HOME: home };
  const file = MC.resolveConfigPath(env, home);
  const saved = MC.saveModelConfig({
    endpoint: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    model: "deepseek-v4.1-flash",
    provider: "dashscope",
    api_key: "sk-secret-123",
  }, env, home);
  assert.equal(saved.ok, true);
  assert.equal(saved.state, "configured");
  assert.equal(saved.model, "deepseek-v4.1-flash");
  assert.equal(saved.provider, "dashscope");
  assert.equal(saved.has_api_key, true);
  assert.equal(JSON.stringify(saved).includes("sk-secret-123"), false, "status must not leak api_key");
  assert.equal(Object.keys(saved).includes("api_key"), false);
  const raw = JSON.parse(fs.readFileSync(file, "utf8"));
  assert.equal(raw.schema, MC.SCHEMA);
  assert.equal(raw.api_key, "sk-secret-123");

  // 留空 api_key：保留已保存的 key
  const saved2 = MC.saveModelConfig({ endpoint: "https://x/v1", model: "m2", provider: "openai_compatible" }, env, home);
  assert.equal(saved2.ok, true);
  assert.equal(JSON.parse(fs.readFileSync(file, "utf8")).api_key, "sk-secret-123");
  assert.equal(saved2.has_api_key, true);
  assert.equal(saved2.model, "m2");

  // 显式清 key（云 provider 清空后无 key 会被校验拒绝；切本机 provider 可无 key）
  const denied = MC.saveModelConfig({ endpoint: "https://x/v1", model: "m2", provider: "openai_compatible", clear_api_key: true }, env, home);
  assert.equal(denied.code, "api_key_required");
  const saved3 = MC.saveModelConfig({ endpoint: "http://127.0.0.1:11434", model: "m2", provider: "ollama", clear_api_key: true }, env, home);
  assert.equal(saved3.ok, true);
  assert.equal(saved3.has_api_key, false);
});

test("local providers allow empty key; cloud provider requires key", () => {
  const home = tmpHome();
  const env = { SIQQIS_CORE_HOME: home };
  const local = MC.saveModelConfig({ endpoint: "http://127.0.0.1:11434", model: "qwen", provider: "ollama" }, env, home);
  assert.equal(local.ok, true);
  assert.equal(local.state, "configured");
  assert.equal(local.has_api_key, false);
  MC.saveModelConfig({ clear: true }, env, home);
  const cloud = MC.saveModelConfig({ endpoint: "https://api.example/v1", model: "m", provider: "dashscope" }, env, home);
  assert.equal(cloud.ok, false);
  assert.equal(cloud.code, "api_key_required");
});

test("validation errors and clear", () => {
  const home = tmpHome();
  const env = { SIQQIS_CORE_HOME: home };
  assert.equal(MC.saveModelConfig({ endpoint: "ftp://x", model: "m", provider: "dashscope", api_key: "k" }, env, home).code, "invalid_endpoint");
  assert.equal(MC.saveModelConfig({ endpoint: "https://x/v1", model: "", provider: "dashscope", api_key: "k" }, env, home).code, "model_required");
  assert.equal(MC.saveModelConfig({ endpoint: "https://x/v1", model: "m", provider: "weird", api_key: "k" }, env, home).code, "invalid_provider");
  const noHome = MC.saveModelConfig({ endpoint: "https://x/v1", model: "m", provider: "dashscope", api_key: "k" }, {}, "");
  assert.equal(noHome.code, "core_home_not_configured");
  const saved = MC.saveModelConfig({ endpoint: "https://x/v1", model: "m", provider: "dashscope", api_key: "k" }, env, home);
  assert.equal(saved.state, "configured");
  const cleared = MC.saveModelConfig({ clear: true }, env, home);
  assert.equal(cleared.state, "not_configured");
  assert.equal(fs.existsSync(MC.resolveConfigPath(env, home)), false);
});
