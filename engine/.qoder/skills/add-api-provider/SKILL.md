---
name: add-api-provider
description: "新增API提供商全栈流程（新增API·添加厂商）"
disable-model-invocation: true
version: "1.0.0"
---

<!-- D-FORMAT:v3 | 鏈枃妗ｅ凡涓篋鏍煎紡銆傛湭鏍囪鏂囨。搴旀寜governance_policy.json#doc_format鍘嬬缉鍚庢爣璁?-->

# Skill: 新增 API 提供商（全栈流程）

**触发词**：「新增 API」「添加厂商」「接入新模型」「add provider」「新 API 配置」

## 用途

封装"接入新的 API 提供商/模型"全栈流程，确保适配器→测试策略→前端配置→文档一次到位。

## 前置

- 必须先与用户确认：厂商名、服务类型（LLM/图片/视频/音频）、API 文档 URL
- 必须先读 `api_gateway/adapters/base.py` 了解 BaseAdapter 接口

## 步骤（按顺序执行）

### 1. 确认接入信息

| 属性 | 值 |
|------|-----|
| provider_id | 如 `doubao`、`claude` |
| 服务类型 | `llm` / `image` / `video` / `audio` |
| API 端点 | base_url |
| 认证方式 | API Key / OAuth / 其他 |
| 请求格式 | Chat Completions / 自定义 |
| 响应格式 | 需确认 output 结构以便 `_extract_primary_content` 识别 |

### 2. 创建适配器

- 文件：`api_gateway/adapters/{service_type}/{provider_id}.py`
- 继承 `BaseAdapter`，实现 `execute(request, credentials)` 方法
- 设置 `provider_id` 和 `service_type` 类属性

```python
from api_gateway.adapters.base import BaseAdapter
from api_gateway.models.enums import ServiceType

class XxxAdapter(BaseAdapter):
    provider_id = "xxx"
    service_type = ServiceType.LLM  # 按实际

    async def execute(self, request, credentials):
        # 实现 API 调用逻辑
        pass
```

### 3. 注册适配器

- 文件：`run_gateway_server.py`
- 在适配器导入区域添加 import
- 在适配器列表中添加实例

### 4. 添加测试连接策略

- 文件：`api_gateway/web/app.py`
- 在 `_PROVIDERS_WITH_DEDICATED_TEST` 元组中添加 provider_id
- 在 test_config 函数中添加对应的测试分支
- 测试逻辑：① 验证 API Key 有效 ② 发送最小请求验证连通性 ③ 回填模型列表（若有）

### 5. 确认响应解析

- 文件：`services/api_node_executors.py`
- 检查 `_extract_primary_content()` 是否能正确解析该厂商的响应格式
- 如果格式不同于已有的（Gemini/豆包/OpenAI），新增解析路径
- **禁止**：使用兜底返回原始 dict（坑 6 教训）

### 6. 前端配置表单

- 文件：`api_gateway/web/app.py` 或前端配置页
- 确认配置页面能正确显示该厂商的配置项（endpoint、api_key、model_id 等）
- 如有厂商特有参数（如豆包的 reasoning.effort），确保前端有对应输入框

### 7. 更新文档

- 更新 `docs/platform/SYSTEM_CHAIN_MAP.md` 的 DC-03（API Gateway 调用链）如有链路变更
- 运行 `python scripts/governance/doc_governance_sync.py`

### 8. 验证

```bash
# 在前端 Lab API 管理页面：
# 1. 新建配置，选择新厂商
# 2. 填入 API Key 和端点
# 3. 点测试连接 → 应成功
# 4. 在画布中创建 API 节点，选该配置
# 5. 执行 → 应返回正确结果
```

## 常见坑

1. **响应格式未在 `_extract_primary_content` 注册**：节点执行成功但输出是原始 dict（坑 6）
2. **测试连接走了通用模板路径**：没加入 `_PROVIDERS_WITH_DEDICATED_TEST`，导致测试不准确
3. **超时配置不合理**：推理模型需要更长超时（坑：豆包 reasoning 需 15 分钟）
4. **str(exception) 返回空**：错误信息必须用类名+耗时组装
