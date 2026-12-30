---
description: "多窗口并发 git 操作：共享 index race 防御 · 完整版（§FAST_GUARD 精炼铁律已在 governance-core.md §GIT_OP_GATE 常驻 · 本规则按触发词漏斗加载完整版）"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:2.1.0 -->
<!-- D-FORMAT:v3 -->
<!-- SOURCE: 2026-04-22 kal-22079847 + 2026-05-23 kal-073d5c34 两次实战 -->
<!-- HISTORY: v2.0 (alwaysApply=true 升级实验·103 行 ≈ 930 token/轮过重)
              → v2.1 (alwaysApply=false 漏斗记忆·精炼铁律下沉到 governance-core §GIT_OP_GATE 8 行常驻) -->

# 多窗口 git index race · multi-window-git-index-race · 完整版

> 精炼版（git op 0-shot 守护）：见 `.qoder/rules/governance-core.md §GIT_OP_GATE` (alwaysApply=true · 8 行常驻)
> 本规则（完整版）：含 §SOP_RECOVERY / §PHENOMENON / §TRIAGE / §GOVERNANCE，按触发词漏斗加载

触发词：多窗口 / 并行 / git index race / 带合 / staged 串台 / 视频中心带走了我的改动 / git add / git commit / 提交 / commit / stage

## §FAST_GUARD{ git op 前 3 步铁律 · 任何 stage/commit/push 前必检 }

**ANY** `git add` / `git commit` / `git push` 之前 **必须**：

1. **🔒 NEVER** 用广面 pathspec：
   - ❌ `git add .` / `git add -A` / `git add --all` / `git commit -a`
   - ❌ `git add <directory>/`（目录级 · 会吃走兄弟同目录改动）
   - ✅ `git add -- <精确文件路径> [<精确文件路径>...]`
   - ✅ 或用 `python scripts/governance/safe_stage.py <文件1> <文件2>`（自动 reset+add+校验+audit）

2. **⏱️ 短窗口内 commit**（stage 与 commit 间隔 < 10s）：
   - stage 后立刻 `git diff --cached --name-only` 校验
   - 不符预期立即 `git reset HEAD .` 重来

3. **✅ commit 前二次校验**：
   - `git diff --cached --name-only` 输出**必须等于**自己本意要 commit 的精确文件清单
   - 出现自己没 add 过的文件 → **立即中止 commit** + `git reset HEAD .`

## §PHENOMENON{ 现象 · 共享 index 串台 }

Cursor 同一 workspace 同时开多个窗口（多个 kal 会话）时，`git index`（`.git/index`）是**单例共享**的：

- 窗口 A：`git add fileA.py` → fileA.py 入 index
- 窗口 B：同时 `git add fileB.py` → fileB.py 也入 index
- 窗口 B：`git commit -m "B 的工作"` → **fileA.py 被 B 一起 commit** 了
- 窗口 A：回头看 → "咦我的 fileA.py 已经在 HEAD 里了"（但 message 是 B 的）

**后果**：lineage 污染 · commit message 与实际内容不匹配 · 回滚困难

## §GUARDRAIL{ 防御铁律 · 见 §FAST_GUARD }

完整守则：

1. 只 stage 自己的精确路径（详 §FAST_GUARD #1）
2. 短窗口内 commit · stage 与 commit 间隔 < 10s（详 §FAST_GUARD #2）
3. commit 前二次校验 staged（详 §FAST_GUARD #3）
4. commit 失败/异常 · 立即 `git reset HEAD .` 清空 index · 重新来
5. **优先使用** `scripts/governance/safe_stage.py`（自动化 1-3）

## §TOOL{ 工具化保护 · safe_stage.py }

```powershell
# 取代 raw git add，自动做 §FAST_GUARD 三步：
python scripts/governance/safe_stage.py `
    "scripts/ops/lifecycle_monitor_helper.ps1" `
    "docs/sop/UNIFIED_LAUNCHER_SOP.md"

# 内部行为：
# 1. git diff --cached 校验当前 staged（若非空 → 询问是否 reset）
# 2. git reset HEAD <path>  清旧 staging
# 3. git add -- <path>...   只 add 精确路径
# 4. git diff --cached --name-only 严格等比对
# 5. 写 data/_governance/safe_stage_audit.jsonl 留档（agent_id + ts + paths）
```

## §SOP_RECOVERY{ 已被带合的事后处置 }

若发现自己的改动被别人的 commit 带走：

1. ❌ 不要 `git revert`（会回退别人的工作）
2. ❌ 不要 `git reset --hard`（会丢别的窗口的进度）
3. ✅ **接受现状**：查 `git log -p <file>` 确认内容正确
4. ✅ 在原计划的 commit message 里追记一笔"本改动由 `<other-commit-sha>` 意外带合"
5. ✅ 在 ADR / SOP / rule 里写一条 advisory 记录事件链 · 供后续复盘
6. ✅ 在本规则 §GOVERNANCE 加一条案例补强

## §TRIAGE{ 何时切到铁律模式 · 自动检测 }

- 本会话期间 · `git log --author=zensign_zmh --since="30 min"` > 3 条别人的 commit → 切铁律
- `git status --porcelain | Measure-Object` 行数在自己没动时跳变 > 10 → 切铁律
- `git diff --cached --stat` 出现**自己没 add 过的文件** → 切铁律
- 任一出现 → 切到本规则 §FAST_GUARD 模式

## §GOVERNANCE{ 规则生命管理 }

- 新入规之日: 2026-04-22
- 升级 alwaysApply: 2026-05-23（v1.0 → v2.0 · 用户明授「不能靠时间和教育」）
- 优先级: P1（操作级铁律 + 工具化执法）
- 观察事件:
  - 2026-04-22T06 kal-22079847 会话 · B 批 rule_drafts 被 4e335c1dc（视频中心权限链）意外带合
  - 2026-05-23T21:32 kal-073d5c34 会话 · ADR-0139 v4 修复改动被 zensign_zmh 兄弟 commit `53b81b0ff`（NSSM NAS 修复主题）意外带合 · 兄弟用了 `git add scripts/ops/` 目录级 pathspec · 直接证据：rule alwaysApply=false 时奴家 + 兄弟都不会自动召唤这条规则
  - 2026-05-23T22:30 升级 alwaysApply=true + safe_stage.py 工具 + git-stage-isolation skill · 三层冗余收束

## §RELATED

- `git-workflow.md` · §ADD_ALL_BAN 铁律（升级前唯一 alwaysApply=false）
- `git-governance.md` · uncommitted 治理（警阈 20）
- `conflict-resolution.md` · 冲突解决
- `.qoder/skills/git-stage-isolation/SKILL.md` · skill 化 0-shot 召唤
- `scripts/governance/safe_stage.py` · 工具化精确 stage
- `governance-core.md §GIT_OP_GATE` · 机器执法门禁
