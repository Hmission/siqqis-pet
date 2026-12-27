# 模型配置契约（对话内嵌「模型设置」· 本机 API Key 输入）

> 状态：0.4.3（2026-12-25）· 适用：`F:\SiqqisPet` 发行产品 · 关联：`docs/design/CORE_RUNTIME.md §2.1`（0.5.0 起单发行包）

## 1. 定位

发行产品**不携带任何 API Key**。用户在桌宠左栏「对话」面板内的「模型设置」区（`#chat-model-settings`）填写 API Key / 模型名 / 接口地址 / Provider，保存到本机产品数据文件；core 的对话（`/api/llm/*`）与后台系统调用（`local_llm_client`，如 RSI 演化分类）共用该配置，保存即生效，无需重启 core。左栏不再提供独立「模型」入口。

## 2. 本机存储

- 文件：`<SIQQIS_CORE_HOME>/engine/data/model_config.json`（可用 `SIQQIS_MODEL_CONFIG_FILE` 覆盖路径）。
- 目录在 `.gitignore`（`data/`），payload / 发行包**不含**；原子写（tmp + rename），尽量 `0600`。
- schema `siqqis.model_config.v1`：

```json
{
  "schema": "siqqis.model_config.v1",
  "updated_at": "2026-12-25T10:00:00.000Z",
  "provider": "dashscope",
  "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1",
  "model": "deepseek-v4.1-flash",
  "api_key": "<user key>"
}
```

- 语义：`api_key` 留空提交 = 保持已保存值；`clear_api_key: true` = 清空（云 provider 清空后无 key 将校验拒绝）；`clear: true` = 删除文件回到未配置。`provider` 取值 `openai_compatible|dashscope|deepseek|doubao|ollama|vllm`；`ollama`/`vllm` 允许无 key。

## 3. 本机 API（`apps/pet/main.js`）

| 方法 | 路径 | 令牌 | 返回 |
|---|---|---|---|
| GET | `/api/pet/model-config` | 无 | 状态（**永不含 api_key 明文**） |
| POST | `/api/pet/model-config` | `x-pet-token` 本机写闸门 + `application/json` + 同源 | 保存/清除后的状态（同 GET） |

状态示例：

```json
{"ok": true, "schema": "siqqis.pet.model_config.v1", "core_home_configured": true,
 "state": "configured", "source": "local_file", "model": "deepseek-v4.1-flash",
 "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1", "provider": "dashscope",
 "has_api_key": true, "updated_at": "..."}
```

错误码：`core_home_not_configured` / `invalid_endpoint` / `model_required` / `invalid_provider` / `api_key_required` / `write_failed` / `delete_failed`（HTTP 400，`{ok:false, code, error}`）。

## 4. 前端面板

- 入口：左栏「对话」面板头部模型状态芯片 `#model-state-chip` +「模型设置」开关 `#chat-model-toggle`；设置区 `#chat-model-settings`（嵌在 `#chat-panel` 内，未配置时打开对话自动展开；配置后折叠可再展开）。
- 字段：API Key（`type=password`，已保存只显示占位「已配置（留空表示不修改）」，不回显明文）、模型名、接口地址（Base URL）、Provider。
- 按钮：保存（`#model-save`）/ 清除配置（`#model-clear`）；状态芯片 `#model-state-chip`（已配置/未配置/未连接）+ `#model-status` 文案。
- 交互：打开面板拉取 GET；保存后清空密钥输入框并刷新状态；外点/Esc/切换其他面板自动收起。

## 5. 验证门

- 单测：`test/model_config.test.js`（路径解析 / 未配置 / 保存 / 留空保持 / 清 key / 本机 provider 免 key / 校验错误 / 清除 / 状态不泄密钥）。
- `npm test`（node --test）与 `npm run verify`（含面板 DOM、接口接线、路由排在 `/api/` catch-all 之前的静态门）。
- 真机：0.4.3 发布证据 `live_pet_model_config_0.4.3.json`（上游运维证据目录 `backups/siqqis_sync_20261225/evidence/`；零 env 经面板写入 → chat + 后台调用通过 → 清除后 `/api/llm/ask` 回到 503）。
