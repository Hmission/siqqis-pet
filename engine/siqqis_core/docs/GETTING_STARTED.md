# SIQQIS_CORE 快速入门指南

## 概述

SIQQIS_CORE（硅炁智能体操作系统）是一个可复用的 AI 智能体操作系统内核，提供：
- 智能体路由与编排（agent_router）
- 分层配置管理
- API 网关（限流/熔断/审计）
- 治理引擎（711 成熟度）
- 向量化语义搜索
- Cursor IDE 规则与技能管理

## Quick Start

### 1. 添加 SIQQIS_CORE 依赖

```bash
uv add siqqis_core
```

### 2. 初始化 Cursor 配置

```bash
python siqqis_core/src/siqqis_core/scripts/sync_cursor_config.py init
```

这会将 SIQQIS_CORE 默认的 Cursor 规则和技能复制到 `.cursor/` 目录。

### 3. 创建业务覆盖配置

```bash
mkdir -p apps/your-app/config/overrides
```

在 `overrides/` 中放置你的业务配置：

```yaml
# agents_override.yaml — 启用/禁用/自定义智能体
agents:
  lao-gui:
    enabled: true
  custom-agent:
    enabled: true
    display_name: "自定义专家"
    skill_path: "apps/your-app/.cursor/skills/custom/SKILL.md"
```

### 4. 启动 SIQQIS_CORE 管理面板

```bash
# 安装后的独立模式（广告端口固定 8888 · 2026-09-04 大王定调）
siqqis_core-serve --port 8888 --no-daemon

# 或仓内直跑
python -m siqqis_core.src.siqqis_core.api.serve --port 8888

# 或嵌入到你的 FastAPI 应用
from siqqis_core.api.serve import get_siqqis_core_router
app.include_router(get_siqqis_core_router())
```

### 5. 运行 Gate 检查

```bash
python scripts/agent/agent_router.py gate
```

### 6. 跑发行基线闸口

```bash
python scripts/governance/run_release_gate.py --profile enterprise-private
```

## 配置指南

### 三层配置

1. **SIQQIS_CORE 默认**：`siqqis_core/src/siqqis_core/config/defaults/*.yaml`
2. **业务覆盖**：`apps/your-app/config/overrides/*.yaml`（或 `SIQQIS_CONFIG_OVERRIDE_DIR` 环境变量）
3. **环境变量**：`SIQQIS_SECTION__KEY=value`

### 查看当前配置

```bash
python siqqis_core/src/siqqis_core/config/loader.py show gateway_config
python siqqis_core/src/siqqis_core/config/loader.py validate gateway_config
```

### Cursor 规则管理

```bash
# 检查差异
python siqqis_core/src/siqqis_core/scripts/sync_cursor_config.py diff

# 更新（保留业务覆盖）
python siqqis_core/src/siqqis_core/scripts/sync_cursor_config.py update

# 检查 Skill 完整性（自动恢复）
python siqqis_core/src/siqqis_core/scripts/sync_cursor_config.py check
```

## API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/siqqis/health` | 系统健康状态 |
| GET | `/siqqis/agents` | 智能体列表 |
| GET | `/siqqis/config` | 当前配置（带来源标注） |
| GET | `/siqqis/gateway/routes` | 网关路由列表 |
| GET | `/siqqis/admin` | 管理界面 |

## FAQ

**Q: `.cursor/` 目录能移入 `siqqis_core/` 吗？**
A: 不能。Cursor IDE 硬性要求 `.cursor/` 在 workspace 根目录。用 `sync_cursor_config.py` 管理同步。

**Q: SIQQIS_CORE 更新后业务配置会丢失吗？**
A: 不会。`sync_cursor_config.py update` 只更新 SIQQIS_CORE 默认文件，保留业务覆盖。

**Q: 如何添加自定义智能体？**
A: 在 `agents_override.yaml` 中添加，并创建对应的 `SKILL.md`。
