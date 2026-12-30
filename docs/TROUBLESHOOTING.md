# 排障手册（TROUBLESHOOTING）

> 先跑 `python scripts/siqqis_ops.py verify --json` 与 `python scripts/siqqis_ops.py smoke-test --json`，多数问题能直接定位到检查项。

## 安装 / 启动

| 现象 | 排查 | 处理 |
|---|---|---|
| `npm install` 失败 | Node 版本 < 20 / 网络 | 升级 Node；重试 `npm install` |
| 桌宠起来但角色不显示 | 缺形象包（`apps/pet/public/petpacks/` 只有 `index.json`） | 从 GitHub Release 下载 `siqqis-petpacks-<版本>.tar.gz` 解压到 `apps/pet/public/petpacks/` |
| 对话/后台报 503 `model_not_configured` | 未填模型 Key | 左栏「模型」填写并保存（写本机 `engine/data/model_config.json`） |
| core 起不来 | 看 `engine/data/runtime/siqqis_core_supervisor.log`；端口 8899 是否被占 | 释放 8899 或设 `SIQQIS_CORE_PORT`；`python scripts/siqqis_ops.py smoke-test` 定位导入失败 |

## 运维 CLI / 宿主接线

| 现象 | 排查 | 处理 |
|---|---|---|
| `ops verify` 报缺文件 | `required_files` 明细 | 重新解压发行包或 `python scripts/siqqis_ops.py repair --json`（只补目录/引导，不重建源码） |
| 根 `.qoder` 不存在 | 未同步 | `python scripts/hooks/sync_root_host_pack.py --json`（幂等；重新生成 `.mcp.json`） |
| hook 不触发 | 宿主设置未注册 / 打开的工作区不对 | `python scripts/hooks/install_hook.py --host qoder --guards --json`；Qoder 需打开仓库或安装目录根 |
| git commit 被 pre-commit 拦 | 版本不一致 / purity 命中 / 暂存了受保护路径 | 按报错修正；紧急逃生 `SIQQIS_SKIP_PRECOMMIT_GATE=1`（仅守卫故障） |
| MCP 配置 check 失败 | `.mcp.json` 与 SSOT 不一致 | `python engine/scripts/config/mcp_ssot_sync.py generate --root .` |

## 调度与运行态

| 现象 | 排查 | 处理 |
|---|---|---|
| 周期任务没跑 | `engine/data/runtime/siqqis_core_scheduler_state.json` 的 `cycles` / `last_run.executed` | 确认 core 在跑且 `SIQQIS_CORE_SCHEDULER` 未设 off；首次延迟默认 30s |
| 状态想重置 | — | `python scripts/siqqis_ops.py reset-state --dry-run` 预览；确认后加 `--yes`（保留 chat / agent_memory / model_config / firewall / DB / config） |
| survival 记 `no_lineage` | 尚无 `engine/data/king_evolution/lineage.jsonl` | 正常空态，不报红；产生 lineage 后 24h 内自动快照 |
| self_heal `heartbeat.freshness` false | 守护未跑过 | 等 guardian 周期或手动 `python engine/scripts/guardian/guardian_loop.py --single-tick` |

## 边界与不要做的事

- 不需要 8888 Admin / 身体窗口，也不需要 8099 控制台 Web UI（桌宠为唯一界面；旧 `run-*-admin` 脚本仅历史遗留，已在 0.6.5 清理范围）。
- 不要把 `engine/data/` 运行数据、`.env*`、`model_config.json`、密钥提交进 git。
- 报错一律读取原始信息再动手；不静默兜底、不伪造健康。
