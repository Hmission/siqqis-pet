---
description: "Git治理一键执行：「治理」「git治理」「提交代码」「git收尾」「代码收尾」时触发。自动检查→提交→合并develop→清理→推送。"
alwaysApply: false
version: "2.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.1.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: 治理|git治理|提交代码|git收尾|代码收尾 → 立即执行 ∧ ¬额外确认

§MODE{
 后台(默认): Task(shell) git_governance_async.py --auto-message → 不阻塞 → 收件箱
 前台: 用户说「git治理」→ 下方完整步骤同步
}

§STEP1(侦察): git status; git diff --stat; git branch; git log --oneline -3
§STEP2(提交){
 无修改→跳STEP4
 分析→Conventional Commits | 跨类型→拆多次
 原子首选: git commit --only <pathspec> -m "<message>" (临时index，不吞全局staged)
 新文件: git add <文件>; git commit --only <同路径> -m "<message>" (必须同一条命令串，不跨轮)
 长message: -F <msg文件>；msg文件提交后立即删
 单窗口: 默认只存在本轮改动；共享产物/生成态先移除
 多窗口并发: 见SPECIAL.多窗口
 若意外出现临时分支/worktree改动→先回收，再提交
}
§STEP2_BAN{
 .env*|auth_data*/|config/encryption_key|master_key
 运行态一律⛔: data/**|logs/**|events_data/**|creative_storage/**|.tmp/**|.pytest_cache/**|coverage.json
 return hook投影: docs/_cursor_session/*.md|*_archive.md
 可重建: doc_index.json|hotspot_index.json|call_graph.json
 staged含上述→必须移除∧中止提交
 git add -A|git add .|git commit -a ⛔ (全局暂存吞并会混入别窗口改动)
 git commit --amend ⛔ 除非用户明令 (可能改写其他窗口commit)
}

§STEP3(合并develop){
 已在develop→跳STEP4
 确认提交完成 | git checkout develop; git merge <原分支> -m "merge: 合并<原分支>到develop"
 合并后立即删除临时分支并移除worktree
 冲突→⛔停下报用户
}

§STEP4(清理): git branch --merged develop | 保留main/develop | 删除其余已合并分支；临时worktree一并移除
§STEP5(推送): git push origin develop | 涉main→git push origin main | 失败→报用户 ∧ ¬force
§STEP6(确认): git log --oneline -5; git branch; git status | 汇报: 提交/合并/清理/推送/状态

§SPECIAL{
 main有修改|⚠不应main直接开发→迁回develop处理，¬默认新开hotfix分支
 未追踪_*.py/*.tmp|不提交∧列出
 短记忆/索引变脏|.gitignore + git rm --cached ∧ ¬推main
 临时worker/worktree存在|立即合回develop∧删除，确保最后仅剩main/develop
 develop上直接热修复|允许∧优先
 develop/main分叉|提醒是否同步
 合并冲突|停下∧列文件∧等用户
 有stash|提醒用户
 多窗口|git commit 会吞全局staged(任何窗口commit抢先都带走本窗口 git add 内容)→本窗口一律 git commit --only <pathspec> 隔离 | 不提交别窗口改动 | 每轮完成即提交防覆盖 | 参考: retro_runs W6-1
}

§REF: git-workflow.md | deploy-trigger.md | docs/platform/GIT_MULTIDIMENSIONAL_GOVERNANCE_SOP.md
