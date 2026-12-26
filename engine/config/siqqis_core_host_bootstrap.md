# SIQQIS_CORE Host Bootstrap (Non-Cursor)

> 本文件供非 Cursor 宿主（Qoder 等）使用。Cursor 宿主由 `.cursor/rules/*.mdc` alwaysApply 自动注入，不需要本文件。
> **SSOT**：`AGENTS.md`（自动注入每轮对话）为本文件的上位契约。本文件补充 AGENTS.md 未覆盖的详细命令和目录。

## §1 身份 · 自检 · 门禁 · 收尾

→ **见 AGENTS.md §1-§3, §6**（已完整覆盖，此处不重复）

关键补充——**DWS_SESSION 会话主权约定**：
- 会话主权仅由 `DWS_SESSION` 环境变量 + LLM 上下文记忆决定，不依赖任何文件做跨调用身份恢复
- gate 自动在 `data/session_runtime/{session_id}/` 写入独立窗口锚点 `session_anchor.json`，供漏斗记忆总线消费，无需手动操作
- **禁止从文件读取 SID**：不再使用共享文件 `current_qoder_session`（已废除），多窗口安全
- Qoder Shell (bash on Windows) 不跨调用保留 env，**必须用 Python inline env injection**：`python -c "import os,subprocess,sys; os.environ['DWS_SESSION']='<SID>'; subprocess.run(...)"`

## §2 记忆桥接

### 2.1 快速层（Qoder Memory，每轮必用）

- **开工召回**：gate 后立即 `search_memory` 召回上轮遗留任务和关键决策
- **闭环写入**：任务结束前 `update_memory` 写入 2-3 条：
  - 1 条关键决策（development_practice_specification 或 important_decision_experience）
  - 1 条遗留问题（若未完全闭环）
  - 1 条经验沉淀（若有值得记住的经历）

### 2.2 深层（SIQQIS_CORE 9D 记忆总线，按需 Shell 调用）

| 查询意图 | 命令 |
|---|---|
| 类似历史 session | `python scripts/agent/memory_graph_query.py --what similar_sessions --concept "<keyword>"` |
| 概念演化时间线 | `python scripts/agent/memory_graph_query.py --what concept_timeline --concept "<name>"` |
| Bug 修复历史 | `python scripts/agent/memory_graph_query.py --what bug_history --file "<path>"` |
| 跨会话延续项 | `python scripts/agent/memory_graph_query.py --what carry_forward` |
| 图谱摘要 | `python scripts/agent/memory_graph_query.py --what summary` |

### 2.3 潜意识（门禁后主动 Read）

```
Read .cursor/rules/subconscious.mdc
```

成本 ~1500 token，包含脉搏/身份/当前任务/专工投影/护栏胶囊。每轮读一次。

## §3 能力清单（按需调用，禁止预加载）

### 3.1 核心系统

| 能力 | 命令 | 触发场景 |
|---|---|---|
| 星图查询 | `python siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py summary` | 需要了解系统全貌时 |
| 星图影响分析 | `python siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py cap-impact <id>` | 评估改动影响面时 |
| 知识图谱查询 | `python scripts/search/knowledge_graph_query.py --stats` | 查代码-文档对齐时 |
| 知识图谱影响 | `python scripts/search/knowledge_graph_query.py --impact <file>` | 评估文件改动波及面时 |
| 9D 记忆装配 | `python scripts/agent/memory_bus.py` | 需要完整多维上下文时 |
| 认知蒸馏 | `python scripts/agent/distill_daemon.py` | 归档会话到图谱时 |
| 认知自检 | `python scripts/agent/cognitive_self_test.py` | 需要自检认知状态时 |

### 3.2 治理 MCP Server（Qoder 专属）

`scripts/mcp/governance_hooks.py` — 6 个 tool，复刻 Cursor hooks 辅助治理检查：

| Tool | 来源 Hook | 用途 |
|---|---|---|
| `validate_browser_lease` | browser-mcp-lease-guard | W3 槽位治理，浏览器 MCP 租约校验 |
| `check_context_freshness` | gate-guard | 上下文老化检测（潜意识/快照新鲜度） |
| `get_session_advisory` | guardian_session_start | 会话启动注入建议 |
| `check_inbox` | guardian_stop | 收件箱消费（followup 遗留项） |
| `draft_rule_proposal` | rule_drafter_stop | 纠偏规则起草 |
| `get_status_pulse` | statusline | 状态脉搏（分支/聚焦/ctx%） |

注册配置：`.qoder/mcp.json` → `siqqis_core-governance-hooks`

**注意**：gate/route/return 不在 MCP 中，由 AGENTS.md §3 Shell 命令覆盖。

### 3.3 Hook 注册表（SSOT = `.qoder/settings.json`，已入库）

> **本表不再手抄快照**（ADR-0383 C12）：旧版 2026-06-15 快照已与实体严重漂移——把占位桩
> `pua-filename-guard.py` 与未注册的 `kg-preflight-guard.py` 写成注册项，而真实承担者是
> `scope-filename-guard.py` 与 `tool-sequence-combined.py`；又声称 settings.json “不入库”，实际已入库。
> 判断接线一律以 `.qoder/settings.json` 为准，或跑现查校验（同时报悬空引用与未注册脚本）。
> 对账口径：`config/personhood_hook_audit.json` v1.1 · 接线一致性契约测试：`tests/hooks/test_guard_wiring_contract.py`

**现查命令**（输出注册总数、分事件计数、悬空引用、盘上未注册脚本）：参见 ADR-0383 验证契约第 8 条。

**2026-09-09 对账实账**：共 **30** 条注册项 = PreToolUse **23** / PostToolUse **6** / UserPromptSubmit **1**；悬空引用 **0**。

| 事件 | Matcher | 脚本 | 职责 |
|---|---|---|---|
| PreToolUse | *(empty)* | `mind-bootstrap-guard.py` + `gate-guard.py` | 心智锚三步协议 + 会话主权/执行权限（只读族已放行，ADR-0383 C3） |
| PreToolUse | `Bash` | `nginx-restart-guard.py` + `nav-height-guard.py` + `tool-sequence-combined.py` + `nssm-guard.py` | Nginx 纪律 / 导航高度 / 问谱硬阻断 / 裸 nssm 拦截（C7 补接线） |
| PreToolUse | `Write`/`Edit` | `scope-filename-guard.py` | 文件作用域与命名红线（已并入星图定界与 PUA 防护） |
| PreToolUse | `Grep`/`Glob`/`Read` | `scope-filename-guard.py` + `tool-sequence-combined.py` | 作用域 + 问谱优先硬阻断 |
| PreToolUse | `Grep`/`Glob`/`Task`/`SearchCodebase`/`WebSearch` | `search-depth-precheck.py` | 搜索与子代理配额 **事前** 硬阻断 HB1-HB5（ADR-0383 C2 新增） |
| PreToolUse | `Skill`/`Task`/`SearchCodebase` | `funnel-enforce-guard.py` | 漏斗层级调用预算纪律 |
| PreToolUse | `mcp__chrome-devtools-session` | `browser-lease-guard.py` | 浏览器 MCP 实例租约 |
| PostToolUse | *(empty)* | `search-depth-guard.py` + `pitfall-inject-guard.py` | 事后计数/体积统计（**不再声称阻断**）+ 已知坑反射提醒 |
| PostToolUse | `Edit`/`Write` | `post-edit-lint-hint.py` + `engine-worker-stale-guard.py` | 编辑后 lint 提示 + 引擎 Worker 重启提醒 |
| PostToolUse | `Bash`/`Grep`/`Glob` | *(空 hooks)* | v2 已合并到 PreToolUse 的 `tool-sequence-combined.py` |
| UserPromptSubmit | *(empty)* | `zero-shot-inject.py` | 首轮潜意识/快照/已知坑注入 |

**盘上存在但未注册（6 个，已逐个定性）**：`_guard_runner.py`、`pitfall_matcher.py` = 支撑库（非守卫）；
`compass-711-gate.py` = 由 `.githooks/pre-commit` 在提交时调用（非 IDE hook，**活的**）；
`kg-preflight-guard.py` = 职责已被 `tool-sequence-combined.py` 取代（superseded）；
`ast-trim-guard.py`(181行) 与 `git-global-reset-guard.py`(145行) = **有实质逻辑的真器官但未接线**，不属死码，列入待接线候选（接线需按拒绝型守卫纪律补正负对照）。

### 3.4 核心文档（按需 Read）

| 文档 | 路径 | 触发场景 |
|---|---|---|
| 星图一览 | `docs/platform/SIQQIS_STARMAP_GLANCE.md` | 需要 0-shot 自知时 |
| 引擎索引 | `docs/platform/ENGINE_CODEX_INDEX.md` | 需要查引擎清单时 |
| 创世宪章 | `docs/platform/KAL_CORE_COGNITION_CODEX.md` | 需要身份根锚时 |
| 元规则总纲 | `RULE.md` | 需要决策纪律时 |
| 领域术语表 | `CONTEXT.md` | 需要规范术语时 |
| 启动清单 | `config/context_bootstrap_manifest.json` | 需要完整启动源清单时 |

### 3.5 专工与技能（2026-09-17 IDE接管统一方案 W1 对账修正）

- 专工源与口径：`python scripts/agent/agent_router.py list`（registry **16 名**，唯一口径）
- 技能源（母仓唯一手工编辑面）：`.cursor/skills/`；Qoder 技能面为**生成物** `.qoder/skills/`（由 `scripts/agent/export_ide_assets.py` 投影 · 禁手改）
- Qoder agent 面为生成物 `.qoder/agents/`（16 名，registry 投影；旧文本“17 个含 code-router-navigator/siqqis-reader”属业务仓历史描述，母仓以 registry 为准）
- 路由到专工后，Read `.cursor/skills/<name>/SKILL.md`（源）获取执行协议
- 漂移对账：`python scripts/agent/export_ide_assets.py all --check`（源=生成物=manifest 三方一致则 exit 0）；宿主清单 `config/ide_hosts.json`；统一 SSOT `docs/platform/IDE_HOST_UNIFICATION_SSOT.md`

**历史整合记录（2026-05，已折叠描述）**：`git-governor` / `self-check-runner` 的合流知识应落在源 SKILL.md；母仓源当前尚未含该合流内容（属 W4 业务仓漂移合流波已知欠账，母仓不代为手工拼接）。

### 3.6 DSH（DeepSeek Harness）宿主适配（ADR-20260813）

- **自动检测**：DSH 注入 `DSH_SESSION_ID` 到每个 shell → `HOST="dsh"`（优先于 `.qoder/` 目录兜底）；亦可显式 `SIQQIS_HOST=dsh` 覆盖。route/return 的 `host_transition` 记录 `dsh`（显示名 "DeepSeek Harness"）。
- **会话主权**：pwsh 不跨调用保留环境变量 → 每轮命令内联 `$env:DWS_SESSION='<sid>'`。首次 gate 返回的 `session_init.env_cmd` 为 PowerShell 语法。
- **解释器**：用系统 Python（`C:\Program Files\Python312`）；仓库 `.venv` 的 uv trampoline 指向失效 base 解释器，勿用。
- **路径**：`SKILLS_DIR` 复用 `.cursor/skills/`（与 Qoder 共享同一套 SKILL.md）；会话文件 `data/session_runtime/dsh_sessions/`；窗口锚点 `data/session_runtime/<sid>/session_anchor.json`（含 `dsh_session_id` 字段）。
- **门禁循环**：`python scripts/agent/agent_router.py gate` → `route --agent <id> --context <goal/success_criteria/evidence/non_goals/risk>` → `return --activation-id <id> --status success`。

## §4 共享执行规则指针

执行规则在 `.cursor/rules/*.mdc`，按任务关键词触发 Read：

| 任务类型 | Read 规则 |
|---|---|
| debug / 修复 | `.cursor/rules/debug-recon.mdc` |
| 代码开发 | `.cursor/rules/dev-norms.mdc` + `.cursor/rules/code-hygiene.mdc` |
| TDD | `.cursor/rules/tdd-discipline.mdc` |
| Git 操作 | `.cursor/rules/git-workflow.mdc` + `.cursor/rules/git-governance.mdc` |
| UI/前端 | `.cursor/rules/ui-design-collab.mdc` + `.cursor/rules/perf-web-frontend.mdc` |
| 引擎/管线 | `.cursor/rules/engine-definition.mdc` + `.cursor/rules/pipeline-engine-resume-discipline.mdc` |
| 状态变更 | `.cursor/rules/state-sovereignty.mdc` + `.cursor/rules/data-root-consistency.mdc` |
| 元规则 | `.cursor/rules/meta-rule-core.mdc` |
| 问谱协议 | `.cursor/rules/kg-wenpu-protocol.mdc` |
| 服务重启 | `.cursor/skills/service-restart/SKILL.md` |

**原则**：不预加载，用到才 Read。单次 Read <=500 行，超过分块。

## §5 参考

- **Qoder 宿主契约（SSOT）**：`AGENTS.md`（自动注入每轮对话）
- **Hook 注册表 ADR**：`docs/adr/ADR-0146_QODER_HOOKS_ADOPTION.md` §6
- **MCP 配置**：`.qoder/mcp.json`
- 设计文档：`docs/platform/SIQQIS_QODER_HOST_ADAPTATION_DESIGN.md`
- Cursor 启动清单：`config/context_bootstrap_manifest.json`
- 完整执行协议：`.cursor/rules/persona.mdc`
- 问谱协议详情：`.cursor/rules/kg-wenpu-protocol.mdc`
- 人格与身份：`.cursor/rules/subconscious.mdc` + `.cursor/rules/meta-rule-core.mdc`
- 治理 MCP Server：`scripts/mcp/governance_hooks.py`


## § 守卫宿主实装对照（2026-09-09 复查波 · 实账非登记）

> 上表 `draft_rule_proposal` / `get_session_advisory` / `check_inbox` / `get_status_pulse` 曾是**声明面**，
> 本轮按“Qoder 只加载 `.qoder/hooks/` + `.qoder/settings.json` 注册面”逐条核实装：

| 能力 | 承载 hook | 宿主实装判定 | 处置 |
|---|---|---|---|
| `validate_browser_lease` | browser-mcp-lease-guard | ✅ 活（`.qoder/hooks/browser-lease-guard.py` 已注册） | 旧 `.cursor` 副本归档 |
| 文件名/范围守卫 | pua-filename-guard | ✅ 活（并入 `.qoder/hooks/scope-filename-guard.py`） | 旧 `.cursor` 副本归档 |
| `draft_rule_proposal` | rule_drafter_stop | ❌ 两宿主均不跑（`.cursor/hooks.json` 注册条目=0） | 归档；职责由 `sharingan_promote` 端点强制（SSOT G-03） |
| `get_session_advisory` | guardian_session_start | ❌ 不跑；职责由 `zero-shot-inject`(UserPromptSubmit) 承担 | 归档 |
| `check_inbox` | guardian_stop | ❌ 不跑；未读数由 gate `king_inbox_unread` 呈现 | 归档 |
| `get_status_pulse` | statusline | ❌ Qoder 无 statusline 机制 | 归档（连带 `_setup_statusline.py` 零调用方 + 硬编码退役宿主路径 → git 删除留痕） |
| 711 评分门 | compass-711-gate | ✅ 活（由 `.githooks/pre-commit` 提交时调用，非 IDE hook） | 保留 |
| KG 前置门 | kg-preflight-guard | ⚪ superseded（职责已被 `tool-sequence-combined.py` 取代 · ADR-0383） | 保留待裁决是否清文件 |
| AST 修剪 / git 全局重置 | ast-trim-guard · git-global-reset-guard | 🔴 **真器官未接线**（有逻辑、settings.json 无注册 · ADR-0383 orphan-pending-wiring） | **待大王裁**：接线须补正负对照，奴家不擅自挂拒绝型守卫 |

清尸留痕：`logs/dead_hooks_cleanup_20260909.jsonl` · 归档岛 `scripts/_product_ops_archive/cursor_dead_hooks_20260909/`

### 另一条待裁（IDE 配置面 · 高风险不动）
`.qoder/mcp.json` 有 **8 个** server（`siqqis_core-governance` / `siqqis_core-internal` / `siqqis_core-bridge-inject` /
`backstopjs-mcp` / `schemathesis-mcp` / `bruno-mcp` / `storybook-mcp` / `mkdocs-mcp`）的 `cwd`+`PYTHONPATH`
指向 `<业务仓>` —— 该目录**在盘但不是 git 仓、连 AGENTS.md 都没有**（残缺旧副本），
即这些治理类 MCP 很可能一直在加载错代码。全仓活代码面（排除 docs/ADR 历史快照）此类退役宿主字面量共 **113 处**。
奴家未擅改：动 IDE MCP 配置需重启 Qoder 且影响大王正在用的连接，列为待裁项（另立清扫波）。


### 本波之后（2026-09-09 闭环波）的三项状态刷新

| 项 | 旧状态 | 实测新状态 |
|---|---|---|
| `ast-trim-guard.py` | 🔴 真器官未接线 | ✅ 已接 PostToolUse/matcher=Read；且修掉"payload 只认 `arguments`"导致的长期空转（实测 4760→201 行裁剪） |
| `git-global-reset-guard.py` | 🔴 真器官未接线 | ✅ 已接 PreToolUse/matcher=Bash（全局 `reset --hard` / 无路径 checkout 阻断，精确路径放行） |
| `.qoder/mcp.json` 8 条 `siqqis_core-*` / `*-mcp` | 名义在册 | ✅ 已清除：其承载 `scripts/mcp/*.py` 在 git 全历史与 D/F 两盘**均不存在**，Qoder 实加载 11 个 server 名单亦不含（备份与理由 `logs/mcp_dead_entries_removed_20260909.json`）。另注：`.qoder/mcp.json` 与仓根 `.mcp.json` 都与实加载名单不同名 → 生效配置在 IDE 用户级，两份仓内文件属影子目录，其余 14 条未逐一验活 |
