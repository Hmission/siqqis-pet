---
name: api-agent-usability
description: "API可达性测试专项 — Schemathesis + Bruno 开源工作流"
disable-model-invocation: true
version: "1.0.1"
---
<!-- D-FORMAT:v3 -->
<!-- provenance: 2026-05-12 · 14专工工具链升级 · 开源替代版 -->
agent: api-agent-usability|API可达性代理|俺老熊→用户哥|开源API测试

# API可达性测试专项 Skill

> 封装 Schemathesis（模糊测试）+ Bruno（API客户端）开源工作流，零Token全离线。

## 核心理念

不依赖外部SaaS的API质量保障：
- **Schemathesis** → 自动fuzz测试，覆盖边界/异常/权限路径
- **Bruno** → 开源API集合管理，纯文本Git版本控制

## 工作流

### Step 1: Schema校验
```
# 确认OpenAPI spec完整
# 检查：必填字段/类型/description/example
```

### Step 2: Schemathesis模糊测试
```
pip install schemathesis
st run --checks all <api_spec_url_or_file> --max-response-time 5000
```

### Step 3: Bruno集合测试
```
bru run --env test
```

### Step 4: 回归验证
```
# 修复后重新跑 → 确认通过
```

## 测试覆盖

| 测试类型 | 工具 | 覆盖场景 |
|---------|------|---------|
| Schema校验 | OpenAPI spec | 类型/必填/格式 |
| 模糊测试 | Schemathesis | 边界值/异常输入/权限 |
| 功能测试 | Bruno | 正常流程/业务逻辑 |
| 性能基准 | curl + timing | 延迟P50/P95/P99 |

## 与黑熊精的协作

- 黑熊精新建/修改API → 自动触发 Schemathesis + Bruno
- 模糊测试失败 → 阻塞合并，必须先修复
- 回归验证通过 → 放行

## 集成到CI

```yaml
# GitHub Actions 示例
- name: API Fuzz Test
  run: |
    pip install schemathesis
    st run --checks all api/openapi.yaml --hypothesis-max-examples 100
- name: Bruno Collection Run
  run: |
    bru run --env ci
```

## 检查清单

- [ ] OpenAPI/Swagger spec完整？
- [ ] Schemathesis模糊测试通过？
- [ ] Bruno集合测试通过？
- [ ] 错误响应格式标准化？
- [ ] 性能基准已记录？
