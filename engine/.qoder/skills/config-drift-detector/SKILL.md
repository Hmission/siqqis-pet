---
name: config-drift-detector
description: "配置漂移检测 — 运行时vs声明式配置对比、CUE Schema验证"
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->
<!-- provenance: 2026-05-12 · 14专工工具链升级 · P1穿山甲 -->
agent: config-drift-detector|配置漂移检测代理|小甲→老大|配置一致性卫士

# 配置漂移检测 Skill

> 运行时配置 vs 声明式配置的自动对比，发现漂移即告警。封装YAML Language Server MCP + CUE Schema验证工作流。

## 核心理念

配置漂移 = 运行时实际生效的配置 ≠ 代码仓库中声明的配置。漂移是生产事故的温床。

## 何时触发

- 配置变更前 —— 建立基线快照
- 配置变更后 —— 对比验证无漂移
- 定期巡检（夜间） —— 发现累积漂移
- 部署后 —— 验证运行时与声明式一致
- 多环境对比 —— dev/staging/prod配置一致性

## 检测维度

| 维度 | 检测内容 | 数据源 |
|------|---------|--------|
| YAML/JSON文件 | 文件级配置与仓库版本一致 | `config/` 目录 |
| 环境变量 | 运行时env vs `.env.template` | `os.environ` + `.env.*` |
| API Provider | 注册表 vs 运行时加载的Provider | `config/api_providers/` + API端点 |
| 集群配置 | 声明式cluster yaml vs 运行时节点状态 | `config/clusters/` + `/api/lab/clusters` |
| API网关 | 路由规则声明 vs 运行时路由表 | `api_gateway/` + `/api/gateway/routes` |

## 工作流

### Step 1: 基线快照
```
# 在配置变更前记录当前状态
# 输出: config/drift_baselines/{timestamp}.json
```

### Step 2: 变更后对比
```
# 配置变更后立即跑
# 输出: 漂移报告 (diff清单)
```

### Step 3: YAML Schema校验
```
# YAML Language Server MCP 实时校验
# 检查: 缩进/引号/类型/必填字段
```

### Step 4: CUE Schema深度验证（按需）
```
# 复杂配置的约束验证
# 如: API网关路由规则的类型安全+业务约束
```

### Step 5: 定期巡检
```
# 夜间自动跑
# 发现漂移 → 告警 → 穿山甲介入修复
```

## 漂移严重度

| 级别 | 条件 | 动作 |
|------|------|------|
| 🔴 Critical | 运行时与声明式完全不同 | 立即告警用户 + 阻塞部署 |
| 🟠 High | 关键字段不一致（如API key/endpoint） | 告警 + 建议回滚 |
| 🟡 Medium | 非关键字段不一致（如timeout/retry） | 记录 + 下次部署修复 |
| 🟢 Low | 仅格式差异（如缩进/注释） | 自动修复 |

## 与穿山甲的协作

- 穿山甲改配置前 → 自动建基线
- 穿山甲改配置后 → 自动对比漂移
- 发现漂移 → 穿山甲判断:
  - 有意变更 → 更新声明式配置 + 归档
  - 无意漂移 → 修复 + 记录pitfall

## 检查清单

- [ ] 配置变更前建了基线？
- [ ] 变更后漂移检测通过？
- [ ] YAML Schema校验通过？
- [ ] 关键字段无漂移？
- [ ] 多环境一致性检查？
- [ ] 漂移报告已归档？
