---
name: git-stage-isolation
description: "git stage/commit 前精确路径（git add·git commit）"
disable-model-invocation: false
version: "1.0.0"
---

<!-- D-FORMAT:v3 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->


<!-- D-FORMAT:v3 -->
<!-- SOURCE: 2026-05-23 kal-073d5c34 实战 + 用户明授「不能靠时间和教育」-->

# git-stage-isolation · skill

## 何时召唤

任何要调用 git 的副作用命令时（add / commit / push / merge）**优先**召唤本 skill：

| 用户语义 | 触发 |
|---------|------|
| "提交" / "commit" / "git push" / "merge develop" | ✅ |
| "把 X 文件提交一下" / "stage 这个改动" | ✅ |
| "session_closure" / "git 治理" | ✅ |
| "推到远端" / "push origin" | ✅ |
| 纯只读 git 操作（git status / log / diff） | ❌（无 race 风险） |

## §STEP1{ 自检前置 }

调用 git 写操作前，先执行：

```powershell
# 1. 看当前 staged 是否已有内容（可能是兄弟窗口留下的）
git diff --cached --name-only
# 2. 看 working tree 是否有自己没改但被他人放在那的文件
git status --short
```

**关键判断**：
- staged 里有**自己没主动 add 过的文件** → 切铁律：`git reset HEAD .` 清空，重新精确 stage
- 30min 内 `git log --author=<其他兄弟>` > 3 条 → 切铁律：每次 stage 短窗口内 commit

## §STEP2{ 精确 stage · 四选一 }

### 方案 A+ · 推荐：safe_commit.py 原子化（消除 TOCTOU 竞态）

```powershell
python scripts/governance/safe_commit.py -m "<commit message>" `
    "<精确路径1>" `
    "<精确路径2>" `
    [<精确路径3>...]

# 同一进程内持 index_lock (TTL=60s) 完成 stage→commit 全流程：
# 1. acquire lock → 2. reset → 3. git add → 4. 校验 → 5. 声明 → 6. git commit → 7. release lock
# 消除 safe_stage + git commit 两步调用之间的 TOCTOU 间隙
```

### 方案 A · 兼容：safe_stage.py 两步式

```powershell
python scripts/governance/safe_stage.py `
    "<精确路径1>" `
    "<精确路径2>" `
    [<精确路径3>...]

# 工具自动做：
# 1. 当前 staged 非空 → 提示并 reset
# 2. git add -- <精确路径>... 只加这些
# 3. git diff --cached --name-only 严格比对：staged set 必须 == 输入 set
# 4. 写 data/_governance/safe_stage_audit.jsonl（agent_id + ts + paths）
# 5. 不一致 → exit 1 + 提示
# 注意：两步式有 TOCTOU 风险，锁 TTL=30s 内 commit 即可
```

### 方案 B · 手动：精确 path

```powershell
git reset HEAD .                              # 清旧 staging
git add -- "path1" "path2" "path3"            # 只 add 精确路径
git diff --cached --name-only                 # 必须只列 path1/2/3
```

### 方案 C · 禁止

```powershell
git add .          # ❌ 会吃走兄弟改动
git add -A         # ❌ 同上
git add scripts/   # ❌ 目录级 · 会吃走兄弟同目录改动
git commit -a      # ❌ 等价 -A 后立刻 commit
```

## §STEP3{ commit 前二次校验 }

```powershell
# stage 完毕后，commit 前做最后一次比对：
$expected = @("path1", "path2", "path3")
$actual = git diff --cached --name-only
if (Compare-Object $expected $actual) {
    Write-Host "❌ staged 不符预期，立即中止 commit + reset"
    git reset HEAD .
    # 重新走 §STEP2
} else {
    git commit -m "..."
}
```

## §STEP4{ commit 后立即 git status 看结果 }

```powershell
git status                  # 应是 "nothing to commit, working tree clean"
git log -1 --stat           # 看最后一个 commit 的 stat 是否符合预期
```

## §RECOVERY{ race 已发生的事后处置 }

若发现自己的改动被别人的 commit 带走（`git log -p <file>` 显示自己的内容在 message 不匹配的 commit 里）：

1. ❌ **不要** `git revert`（会回退别人的工作）
2. ❌ **不要** `git reset --hard`（会丢别的窗口的进度）
3. ✅ 接受现状 + 在文档/ADR 里追记溯源（如 ADR-0139 §7 W4.7）
4. ✅ 在 `ide/rules/multi-window-git-index-race.mdc §GOVERNANCE` 加一条案例补强

## §RULE_LINKS

- `ide/rules/multi-window-git-index-race.mdc`（v2.0 alwaysApply=true · 详 §FAST_GUARD）
- `ide/rules/git-workflow.mdc`（§ADD_ALL_BAN 铁律 + §MULTI_WINDOW）
- `ide/rules/git-governance.mdc`（uncommitted 治理）
- `scripts/governance/safe_commit.py`（原子化 stage+commit · 推荐）
- `scripts/governance/safe_stage.py`（两步式 stage · 兼容）
- `scripts/governance/index_lock.py`（P0 index 排他锁）
- `data/_governance/safe_stage_audit.jsonl`（audit 留档）

## §SELF_CHECK{ 召唤本 skill 时的开口前自检 }

> 奴家在调 git add/commit/push **前**问自己：
> 1. 我是不是在精确 path stage？（不是 .  / -A / 目录级？）
> 2. 30 min 内有兄弟 commit 吗？（git log --author=zensign_zmh --since="30 min"）
> 3. staged set 是不是只有我本意要 commit 的？（git diff --cached --name-only）
> 三问任一 NO → 立刻切到 §STEP2 方案 A+（safe_commit.py 原子化）
