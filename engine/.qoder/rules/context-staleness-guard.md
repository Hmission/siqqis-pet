---
description: "Context Staleness Guard：Write/StrReplace 前必须 Read 最新磁盘版本，防止 Cursor agent context 失效覆写已提交内容"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
<!-- ROOT_CAUSE: 2026-05-08 W3/W4 billing session — Cursor agent context stale file overwrite (git reflog clean, no daemon/stash) -->

§TRIGGER{
 凡将调用 Write / StrReplace 工具改写代码文件（.py/.ts/.tsx/.js/.json/.html/.css/.md/.md）
 ∧ 当前 session 内未在本轮 Read 过该文件
 → 必须先 Read 该文件，再 Write/StrReplace
}

§STALENESS_PROTOCOL{
 Write/StrReplace 前自检三问：
 1. 奴家这一轮是否 Read 过该文件？ 否→先 Read
 2. 该文件在本 session 内是否被其他工具/commit 改动过？ 是→先 Read
 3. 本次 old_string 是否来自刚才 Read 的结果？ 否→重新 Read

 长链任务额外检查（连续 route/return ≥ 2 次后）：
 - 每次新 route 开始前：git diff HEAD --name-only
 - 若有 modified 或 deleted 文件 ∧ 不该 dirty → git checkout HEAD -- <files> 再操作
}

§LONG_CHAIN_DISCIPLINE{
 长链 = 单 session 内 route/return ≥ 2 次 ∨ 任务耗时 > 30min
 长链时: 每完成一个功能模块立即 commit（不积压到最后一次 commit）
 理由: commit 后下轮 Read 读到的是已提交版本，context 与磁盘对齐，消除覆写窗口
}

§REDLINE{
 ¬Read → Write/StrReplace（同轮未读过的文件）
 ¬git diff HEAD --name-only → 长链首次修改（必须先知道脏文件）
 发现文件被意外删除/回退 → 立即 git checkout HEAD -- <file> ∧ 向用户报告
}

§ROOT_CAUSE_MEMO{
 2026-05-08 W3/W4 billing session root cause:
 - git reflog 无 stash pop / reset / checkout 记录
 - 无 daemon / hook / 外部同步脚本
 - 根因: Cursor agent 在长链多 route 时，context 内文件内容 ≠ 磁盘已提交版本
   → Write/StrReplace 用旧 old_string 写回 → 覆盖 HEAD 已提交内容
 - 受影响文件: external_llm_gate.py / settings_router.py / capability_policy.py
               permission_matrix.json / billing_metering.py 等
 - 缓解: 每轮 route 前 git diff HEAD --name-only + 分模块即时 commit
}
