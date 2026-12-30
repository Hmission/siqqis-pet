# 运维与宿主接线 CLI 契约（0.6.3）

> **消费者：AI / 用户。** 新机部署后的「引导 → 自检 → 修复 → 重置运行态 → 烟测 → 宿主接线」全部走显式命令行，不依赖旧控制台（8888 Admin / 8099 Web UI 均非桌宠必需）。
> 相关：`install.py` · `scripts/siqqis_ops.py` · `scripts/hooks/sync_root_host_pack.py` · `scripts/install_git_hooks.py` · `scripts/git_precommit_gate.py` · `engine/scripts/config/mcp_ssot_sync.py`

## 1. 运维 CLI：`scripts/siqqis_ops.py`

| 子命令 | 用途 | 关键参数 | 退出码 |
|---|---|---|---|
| `verify` | 只读体检：必需文件 + JSON 合法性 + `verify_engine` + 宿主门禁包接线 + core 应用可导入路由数 | `--quick` 跳过子进程检查；`--json`；`--root <dir>` | 0 通过 / 1 失败 / 2 用法错误 |
| `repair` | 安全修复：补建运行期目录；缺 `START_HERE.md` 等引导文件时重生成；**不删除任何用户数据** | `--dry-run`、`--json`、`--root` | 0 通过 / 1 修复后仍有失败 / 2 用法错误 |
| `reset-state` | 清空**运行态**目录（见 §1.1）；保留用户记忆/对话/模型配置/连仓注册表 | 必须 `--yes` 才执行；`--dry-run` 列出将删项；`--json` | 0 成功 / 2 未确认 |
| `smoke-test` | 最小烟测：`verify --quick` + core 应用导入与路由数断言（不监听端口） | `--json`、`--root` | 0 通过 / 1 失败 |

### 1.1 `reset-state` 清理边界

- **清理**（运行态，可重建）：`engine/data/runtime/`、`engine/data/session_runtime/`、`engine/data/session_context/`、`engine/data/context_cache/`、`engine/_hot_data/`、`engine/logs/`、`logs/`。
- **永不清理**（用户数据）：`engine/data/chat/`、`engine/data/agent_memory/`、`engine/data/model_config.json`、`engine/data/firewall/`、`engine/data/*.db*`、`engine/config/`、`AGENTS.md`、`ONBOARDING_PROFILE.json`。

## 2. 安装引导（U-01）

`python install.py --host <qoder|cursor|generic> --target <dir>` 成功后，目标目录根生成：

| 文件 | 说明 |
|---|---|
| `START_HERE.md` | 桌宠 6 步上手清单（依赖 → 启动 → 模型 Key → 接 IDE → 自检 → 连仓/形象） |
| `ONBOARDING_PROMPTS.md` | 4 层初始化问答模板（称呼/口吻 · 专工路由 · 启动策略 · 当前目标） |
| `ONBOARDING_PROFILE.template.json` | 初始化档案模板（已有 `ONBOARDING_PROFILE.json` 永不覆盖） |
| `init_session.ps1` / `init_session.sh` | 生成 `SIQQIS_HOST_SESSION` 并跑 `engine/scripts/agent/agent_router.py gate` 验门禁 |

- 幂等：重复安装/升级会刷新 `START_HERE.md` / `ONBOARDING_PROMPTS.md` / `init_session.*`，**保留**用户 `ONBOARDING_PROFILE.json`。
- 实现：`engine/scripts/siqqis_core_experience_init.py --target-root <dir>`，由 `install.py` 调用；`--json` 输出含 `guided_init` 清单。
- `--dry-run` 只报将生成的引导文件，不写盘。

## 3. 宿主接线（U-04）

### 3.1 根工作区 `.qoder`（一条命令投影）

```bash
python scripts/hooks/sync_root_host_pack.py --root <目标或本仓> [--dry-run] [--json]
```

- 从 `engine/.qoder/{agents,skills,rules,commands}` 复制到 `<root>/.qoder/`；不修改源。
- 生成 `<root>/.qoder/settings.json`：把守卫命令前缀 `python .qoder/hooks/` 改写为 `python engine/.qoder/hooks/`（工作区根为 `<root>` 时可执行）。
- 同步调用 MCP 生成（§3.3）。
- 生成物不入 git（根 `.qoder/` 已 gitignore；仅 `engine/.qoder` 随仓）。

### 3.2 Git 钩子

```bash
python scripts/install_git_hooks.py --root <repo> [--dry-run] [--uninstall] [--json]
```

- 设 `git config --local core.hooksPath .githooks`；`.githooks/pre-commit` 调 `scripts/git_precommit_gate.py`。
- pre-commit 检查：版本一致性（`.version` / `siqqis.plugin.json` / `package.json`）→ `scan_purity.py --include-engine`（含明文凭据 URL）→ 拦截暂存区里的 `.env*`（示例除外）/ `*.db` / `runtime` / `logs` / 密钥文件。
- 逃生口 `SIQQIS_SKIP_PRECOMMIT_GATE=1`（仅紧急，输出警告并留痕）。

### 3.3 MCP 配置生成（SSOT → 宿主文件）

```bash
python engine/scripts/config/mcp_ssot_sync.py generate [--root <dir>]
python engine/scripts/config/mcp_ssot_sync.py check    [--root <dir>]
```

- 唯一真源：`engine/config/mcp_ssot.json#servers`（18 项）。
- 生成 `<root>/.mcp.json` 与 `<root>/.qoder/mcp.json`（`{"mcpServers": {...}}`，保留 `type`/`command`/`args`/`env`，剔除说明字段）。
- `check`：缺失或与 SSOT 不一致即 exit 1（不写盘）。

## 4. 验收命令

```bash
python scripts/siqqis_ops.py verify --json
python scripts/siqqis_ops.py smoke-test --json
python scripts/siqqis_ops.py reset-state --dry-run --json
python scripts/hooks/sync_root_host_pack.py --dry-run --json
python scripts/install_git_hooks.py --dry-run --json
python engine/scripts/config/mcp_ssot_sync.py check
python -m unittest discover -s tests -q
python scripts/release_check.py --json
```

## 5. 边界（不做）

- 不恢复 8888 Admin UI / 天体仪全页 / 8099 控制台 Web UI（桌宠为唯一界面）。
- `repair` 不删除用户数据、不覆盖用户配置；`reset-state` 只清运行态白名单。
- `sync_root_host_pack` 只写 `<root>/.qoder` 与 MCP 生成物，不改 `engine/.qoder` 源。
- `install_git_hooks` 只改 repo-local `core.hooksPath`，不改全局 git config。
