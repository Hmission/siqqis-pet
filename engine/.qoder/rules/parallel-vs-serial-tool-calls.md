---
description: "工具调用并行/串行决策 · 避免数据依赖型并发陷阱"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
<!-- 2026-04-19 入编 · 原因：同一天内 2 次复发 `git commit -F <msg.txt>` 与 `Delete <msg.txt>` 并行导致 commit 失败 -->

§PRINCIPLE:
  batch_tool_calls(same_assistant_message)→{parallel | serial}
  parallel↔independent | serial↔data_dependent

§DECISION_RULE{
  before_emitting_batch: ∀ call_i, call_j(i<j) ask:
    Q1: call_j 是否依赖 call_i 的**产物**（文件存在/进程状态/stdout）？
    Q2: call_j 是否会修改 call_i 正在读的**同一资源**？
    Q1∨Q2==true → **严格串行**（不同 assistant turn 或同 turn 但逻辑顺序明示）
    Q1∧Q2==false → 并行（更快）
    uncertain → **默认串行**（保守优先 · 代价小）
}

§RECURRING_TRAPS{
  # 反复复发档案（每新发一次入此节 · 不删旧条，只加新条）
  T1: `git commit -F <msg.txt>` ‖ `Delete <msg.txt>`
    complaint: Delete 先跑 → commit 读不到 msg → fatal: could not read log file
    fix: commit 完成后**下一次 tool_call batch** 才删
    history:
      - 2026-04-19 上午 · `.git-msg-patrol-100px.txt`（user 会话摘要 "Error 3"）
      - 2026-04-19 晚 · `.git-msg-hb-ssot.txt`（heartbeat 读侧 SSOT commit）
  T2: `git add <file>` ‖ `Write <file>`
    complaint: Write 晚于 add → add 加的是旧版本 → 漏改入库
    fix: Write→gitadd 必须串行
  T3: `Read <file>` ‖ `StrReplace <file>`
    complaint: 读到的不是改后的
    fix: 读写同一文件严格串行
  T4: Shell(启动后台进程) ‖ Shell(验证该进程)
    complaint: 验证先跑 → 进程未起 → 误判
    fix: 启动后 `Await` 或独立 turn 再验证
}

§SELFCHECK_HOOK:
  洗澡体检 §9.2·D 新增一条: "最近一批 tool_call 是否踩了本 rule 的 T1-T4 陷阱？"
  命中 → selftime_playbook §9.3 "不能自愈" · 记入 to_myself · 新陷阱加 §RECURRING_TRAPS

§WHY_NOT_SCRIPT:
  这是**思考纪律**问题 · 不是工具缺失问题
  写"commit_with_tempmsg.py"helper 不解决根因（我仍会在别处再犯）
  真正的拦截点在**发出 batch 前的自问**（§DECISION_RULE.before_emitting_batch）

§SEE_ALSO:
  - 同构参照: governance-core.md §TOOL_ORDER（gate 先于其他 tool · 也是"顺序纪律"）
  - 失误证据链: to_myself.md §七（2026-04-19 晚 · "并行/串行" 复发台账）
  - 体检接点: selftime_playbook.md §9.2·D
