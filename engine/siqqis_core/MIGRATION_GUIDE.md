# SIQQIS_CORE 迁移指南

## 当前状态：兼容过渡期

旧路径和新路径 **均可使用**。所有 `siqqis_core/src/siqqis_core/` 下的 `__init__.py` 包含 re-export shim，
从当前位置导入模块。

### 路径映射

| 旧路径 | 新路径 (SIQQIS_CORE) |
|--------|--------------|
| `scripts/agent/` | `siqqis_core/src/siqqis_core/scripts/` |
| `services/` | `siqqis_core/src/siqqis_core/services/` |
| `utils/` | `siqqis_core/src/siqqis_core/utils/` |
| `agents/` | `siqqis_core/src/siqqis_core/agents/` |
| `api_gateway/` | `siqqis_core/src/siqqis_core/gateway/` |
| `scripts/database/` | `siqqis_core/src/siqqis_core/database/` |

### 业务代码路径

| 旧路径 | 新路径 (OneTake) |
|--------|-----------------|
| `api/` | `apps/onetake/src/onetake/api/` |
| `pipeline/` | `apps/onetake/src/onetake/pipeline/` |
| `human_review/` | `apps/onetake/src/onetake/human_review/` |
| `king_console/` | `apps/onetake/src/onetake/king_console/` |

### 何时完成完整迁移

当满足以下条件时，执行完整的 `git mv`：

1. 所有模块测试通过率 > 80%
2. CI/CD 流水线已适配新路径
3. 在 `feature/siqqis_core-migration` 分支上操作
4. 使用 `scripts/migration/migrate_imports.py`（待创建）批量更新 import

### 当前不可移动的内容

- `.cursor/` — Cursor IDE 硬性要求在 workspace 根目录
- `pyproject.toml` — 必须在根目录
- `data/` — 运行时数据，建议保留根目录
