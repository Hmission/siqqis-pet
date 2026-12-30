---
description: env flag 判真全仓统一 helper · 消复发事故（V12-J-1b / V13-J-?）
globs: ["**/*.py"]
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->


<!-- D-FORMAT:v3 -->/n<!-- RULE_VERSION:1.0.0 -->

# env-flag-truthy-consistency · env 判真口径统一

## §事故链（物理闭合依据）

**V12-J-1b** (2026-04-19)
  PowerShell 空串污染 env_bootstrap → 部分消费端用 `== "true"` 严格匹配失守 → /api/admin/* 403。
  修点：env_bootstrap 过滤空串。

**V13-J-?** (2026-04-20 · 用户原话"怎么又是这样？？？")
  `auth/system_admin.py:89` 用 `== "true"`、`api/system_runtime_info_endpoints.py:94` 用宽容 `_truthy()`
  → 诊断卡绿灯 / 权限红灯口径分裂 → /api/admin/* 又 403。
  修点：抽 `_truthy_env` 对齐。

**V14-J-?（预防性）**
  全仓 5 份 `_truthy` 重复实现 + 9 处 RISKY 散点白名单漂移 → 下一次事故入口已预约。
  本规则收敛为 `utils.env_flags.truthy` / `env_truthy` 唯一入口。

## §RULE · 单一入口

### 必须

凡从 `os.environ` / `os.getenv` 读出的**布尔语义**环境变量，判真必须经由：

```python
from utils.env_flags import truthy, env_truthy

if env_truthy("旧项目_SYSTEM_ADMIN"):
    ...

if truthy(os.environ.get("PIPELINE_STRICT_WRITE_GUARD")):
    ...

if not truthy(os.environ.get("MEDIA_DOWNLOAD_ENABLED"), default=True):
    return _disabled_response()
```

判真口径（已冻结）：

| 规范化后 token | 结果 |
|---|---|
| `1` / `true` / `yes` / `on` | True |
| `0` / `false` / `no` / `off` / 空串 | False |
| 其他无法识别 | `default`（调用方指定） |

规范化规则：`raw.strip().lower()` · `None` 走 `default`。

### 禁止

以下写法一经扫描出现在非测试代码中，**pre-commit 直接拒绝**：

```python
os.getenv("FOO") == "true"              # 禁 · 严格字面量
os.getenv("FOO", "false").lower() == "true"  # 禁 · 缺 strip + 白名单不全
os.environ["FOO"] == "1"                # 禁 · 同上
raw.strip().lower() in {"1", "true", "yes"}   # 禁 · 白名单漂移（缺 "on"）
```

唯一例外（必须加注释 `# env-flag-truthy-consistency:allow 理由`）：

1. **值枚举**（非布尔）：`os.getenv("SIQQIS_GIT_GOV_MODE") == "integrator"` · 语义是枚举匹配。
2. **存在性语义**：`bool(os.environ.get("PYTEST_CURRENT_TEST"))` · 只判变量存不存在。
3. **破坏性确认**：`os.getenv("SMOKE_CLEAN_CONFIRM") == "yes"` · 刻意严格，阻断意外触发。

## §RULE · 唯一实现

`utils/env_flags.py` 是全仓**唯一** truthy 实现。

**新增 env flag 时须保持 truthy 一致性**：不得新增形如 `def _truthy(...)` / `def _truthy_env(...)` / `def _is_enabled(...)` 的本地 helper；如需扩展（如"接受 '2' 表示 verbose"），必须改 `utils/env_flags.py` 并补单测。

已存在的 5 份重复实现（遗留）允许保留为 thin delegate（`def _truthy(v): return truthy(v)`），
但不鼓励新增 delegate —— 新代码直接 `from utils.env_flags import truthy`。

## §RULE · 守卫

1. **单测**：`tests/utils/test_env_flags.py` 覆盖 ≥ 11 truthy 变体 / ≥ 11 falsy 变体 / 3 种 unrecognized。
2. **跨模块一致性守卫**：
   `tests/auth/test_env_flag_truthy_consistency.py::test_truthy_consistency_system_admin_vs_runtime_info`
   + `tests/utils/test_env_flags.py::test_cross_call_consistency_with_existing_helpers`
   强断言 `truthy ≡ _truthy ≡ _truthy_env` 的结果集相等。
3. **pre-commit 扫描**（`scripts/governance/pre_commit_check.py`）：
   非测试代码中出现禁止模式直接拒绝（建议 V14 加入）。
4. **CI 契约门**：`.github/workflows/settings-ux-gate.yml` 的 api-contract job 必跑上述两测。

## §RULE · 迁移 checklist

新增 / 重构一个 env flag 时：

- [ ] 读：`env_truthy("NAME")` 或 `truthy(os.environ.get("NAME"))`
- [ ] 反向关闭语义（`MEDIA_DOWNLOAD_ENABLED == "false"` 反模式）：改成 `not truthy(..., default=True)`
- [ ] 文档：在 `.env.example` / `docs/` 注明"接受 1/true/yes/on（大小写 + 前后空白均可）"
- [ ] 测试：任一业务路径 flag 的开闭分支均有单测
- [ ] 禁止在非测试 .py 文件出现 `== "true"` / `== "1"`（除 §例外）

## §参考

- `utils/env_flags.py` · 单一实现
- `tests/utils/test_env_flags.py` · 单测
- `tests/auth/test_env_flag_truthy_consistency.py` · 跨模块守卫
- ADR-0009 · settings/people contract-and-ux-gate（V13-J-? 事故复盘）
- `.qoder/rules/dynamic-template-lifecycle.md` · 同型治理方法（散点 → 唯一入口）

## §Made-with
Cursor · 2026-04-20
