---
description: Git工作流规范：分支策略/命名/提交/合并/每日开工。「提交」「commit」「分支」「merge」「合并」「push」「git」或代码提交时触发。
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§SCOPE: 所有代码/文档/配置修改

§DAILY_START(强制){
 git status ∧ git branch→确认分支/状态
 默认直接在develop开发/热修复，¬新开功能分支
 若当前≠develop→优先合并/回收到develop，再继续开发
 未提交→判断是否为本轮改动；运行态/生成态先排除
}
§NOTE: agent_router.py gate 检查分支；非develop仅告警，修复后应尽快回到develop
§REDLINE: ¬默认新开分支 | ¬默认新建worktree | ¬保留临时worker分支

§ENV{
 8000|测试|develop|日常开发基础∧合并目标
 8001|生产|main|生产运行∧紧急修复
}

§BRANCH_POLICY{
 默认: 全部改动直接落develop
 例外: 仅当用户明确要求时才允许临时分支；任务结束前必须合并回develop并删除
}

§COMMIT_MSG: <type>(<scope>): <中文描述>
§V7_WAVE(可选·眼镜长链): `V7 W<NN> <slug> · vc=<n> · <DoD 简句>` 一波一 commit · 禁跨波拼单
§COMMIT_TYPE: feat|fix|docs|style|refactor|perf|test|chore
§COMMIT_SCOPE: workflow_studio|pipeline|api|agents|storage|platform

§MULTI_WINDOW{
 单窗口模式默认生效：当前窗口改动直接视为本轮归属
 提交边界≡本窗口归属 | ¬git add .
 共享产物⛔入库: 运行时/生成/bundle/index/cache/session/log/model_usage
 若意外出现其他分支/worktree改动→先回收并清理，再继续
}
§MULTI_WINDOW_TABLE{
 共享产物/归属不清|从staged移除∧只提交代码/文档/配置
 意外worker分支|合并回develop∧删除分支/移除worktree
}

§MAIN_CLEAN(落develop前,强制){
 直接清主仓develop→保留代码/文档/配置，排除运行态噪音
 自动清理⊆: 本窗运行时噪音 | pre-commit禁止入库 | 无内容bundle/行尾
 若检测到临时worker/worktree→先合并回develop，再删除
 优先级: 保持develop干净可提交 > 清理噪音 > 清空临时分支
}
§MAIN_CLEAN_TABLE{
 主仓仅本窗噪音/禁止入库|清理主仓→直接提交develop
 临时worker/worktree存在|先合develop→删分支/移除worktree
 bundle仅行尾/无差异|视为噪音清理
}

§MERGE(develop→main): git checkout main; git merge develop -m "release: 发布功能到生产"
§MERGE(hotfix){
 1. 默认先在develop修复并验证
 2. 仅用户明确要求发布时，再从develop合main
 3. ¬为hotfix默认新开分支
}
§MERGE_CHECK: 功能完成∧无已知Bug∧修改已提交∧消息清晰

§REDLINE{
 git reset --hard | git branch -D | git push --force | 删main/develop | main直接开发
}

§ADD_ALL_BAN(铁律·2026-04漏洞修复){
 ¬ git add -A | ¬ git add . | ¬ git add --all | ¬ git commit -a | ¬ git commit --all
 唯一允许: git add <明确路径> · 路径由当前 agent/窗口承包
 原因: 并发 agent 场景下 `-A/.` 会吃走其他 agent 的 working tree 产物 · 破坏 commit 作者归属
 例: 2026-04-21 `1ee48ee6 chore(全量)` 事件 · T-α 的 frp 修复被错归到外部 commit
 脚本 ¬ subprocess.run(["git","add","-A"]) | ¬ 暗等同机制(收全 changes 再 add)
 例外: auto_git_commit.py/session_closure.py 已改白名单 hold-back · 仅 OWNED_RUNTIME 自动入
}

§CROSS_LAYER_SALAD_BAN(pre-commit 硬拦){
 staged ≥3 layer(code/rules/config/docs) ∧ commit message 含"全量|session closure|自动治理|snapshot state" → pre_commit_check 拒
 逃生口: SIQQIS_ALLOW_CROSS_LAYER=1 (人手显式 opt-in · 需写明原因)
 正道: 分批 commit · 每批 feat(<scope>) / fix(<scope>) / docs(<scope>) 明确
}

§RUNTIME_BAN(禁提){
 data/** | logs/** | events_data/** | creative_storage/** | .tmp/** | .pytest_cache/** | coverage.json
 staged含上述→git restore --staged <file> 移除后才能提交
}

§CLOSURE{
 git status ∧ git log --oneline -3
 功能完成→确保当前就在develop
 若发现非develop临时分支/worktree→必须回收并删除
 用户说「落develop」→按主仓清理协议执行（单窗口直修）

§UNCOMMITTED_OWNERSHIP_ALARM(H7 fix · 2026-05-11){
 git status 显示 M 或 ?? 条目超过 2h 未提交且无归属 → 触发 workspace_growth_scanner 告警
 判定规则: 变更文件 mtime > 2h 且 git log 近期无对应 commit message 提及该文件
 告警输出: governance_health_check 的 uncommitted_changes 检查 → latest_check.json
 fix_anchor: .qoder/rules/git-workflow.md §UNCOMMITTED_OWNERSHIP_ALARM（本节）
 禁止: 把归属不清的变更默默 `git add .` 提交（见 §ADD_ALL_BAN）
 必须: 先判断归属 → 若本轮产物则提交；若非本轮则询问用户或 restore
}
}

§REF: git-governance.md | docs/platform/GIT_MULTIDIMENSIONAL_GOVERNANCE_SOP.md | docs/platform/VERSION_CONTROL_BEST_PRACTICES.md | docs/platform/GIT_DAILY_USAGE_GUIDE.md
