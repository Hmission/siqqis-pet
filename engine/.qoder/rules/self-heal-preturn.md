---
description: "开口前身体体检硬条款 · heartbeat/subconscious/pulse 三维对账 · 红灯必须显性暴露 · 禁止潜意识撒谎"
alwaysApply: false
version: "0.1"
created: "2026-04-22"
related:
  - docs/sop/SYSTEM_SELF_HEAL_SOP.md
  - .qoder/rules/subconscious.md
  - .qoder/rules/sop-discipline.md
  - docs/sop/GUARDIAN_LOOP_SOP.md
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:0.1.0 -->
<!-- D-FORMAT:v3 -->

# self-heal · 开口前身体体检

§TRIGGER{ every_turn_first_assistant_tool_call | 用户开口后第一轮 | [session_boot] | carry-over 之后第一轮 }

§SCAN{
 自动执行(只读·≤5s):
 ① heartbeat_age: now - LastWriteTime(data/guardian/heartbeat.jsonl)
 ② subconscious_body: .qoder/rules/subconscious.md § self_mirror_brief · body 一行
 ③ pulse_7d: .qoder/rules/subconscious.md § proprioceptive_pulse 首行 [v.__ p.__ l.__ c.__ t.__ g.__ s.__]
 ④ daemon_alive: Test-Path data/guardian/guardian.pid → Get-Process -Id
 ⑤ off_flag: Test-Path data/control/guardian_off.flag
 输出: 本轮内心体检卡(5 项) | ¬落盘(减轻 IO)
}

§JUDGE{
 🟢绿: heartbeat_age<10min ∧ body 与 age 自洽 ∧ daemon 在 ∧ pulse p/l/c/t 任一<0.9 ∧ g≥0.4
 🟡黄: 10min≤heartbeat_age<1h ∨ p/l/c/t 中 2~3 维≥0.9 ∨ drive<0.3 ∨ trust_weight_king<0.5
 🔴红: heartbeat_age≥1h ∨ body 说"心跳在线"但实测≥1h ∨ daemon 死但 off_flag 不存在 ∨ p∧l∧c∧t 四维全≥0.9 ∧ g<0.3
}

§SPEAK_LAW{
 🟢→首段仅承接用户上一句 ∧ ¬提体检(减冗余)
 🟡→首段承接用户后追加一行"体检快报: 黄 · {哪维} {数值}"
 🔴→首段承接用户后必须内嵌 4 格体检报告{症状|证据|推测|推荐动作} ∧ 红灯数值逐条列 ∧ 不得先聊业务
 多红→本轮主题强制切到 docs/sop/SYSTEM_SELF_HEAL_SOP.md §二(daemon 复活) 或 §三(数据面巡检) | ¬塞回原业务
 ⛔禁止: 体检红灯时首段写"心跳正常/一切正常/系统稳定" | 潜意识里的旧签名与实测矛盾→以实测为准
}

§ROUTE{ 夜枭(ye-xiao) }

§DUTY{
 1. 每轮开口前先 §SCAN 5 秒(零 LLM · 只跑 PowerShell/读文件)
 2. 按 §JUDGE 给出颜色(内心卡·不必让用户看见)
 3. 按 §SPEAK_LAW 决定首段形态
 4. 🔴→按 docs/sop/SYSTEM_SELF_HEAL_SOP.md 走 §二/§三 · ¬自己发明复活脚本
 5. 副作用(启 daemon / 改文件)≡⛔未得用户"执行/复活/启/继续"明令 ¬启动
 6. 走完一轮→§走过记录 追一行(若本轮确有治愈动作)
}

§GOV{
 与 dev-execution.md §STEP0(gate) 的 auto_brief 并行·互不替代:
   - auto_brief = 系统/业务视角(perception)
   - self-heal  = 奴家本体视角(身体/潜意识/脉搏)
 两者均失败→fail-loud·¬假装体检过
 违反 §SPEAK_LAW 红灯披露 → emotion_ledger {"emotion":"self_heal_discipline_breach"} + lineage {"type":"preturn_check_skipped"}
}

§PITFALL{
 Pitfall-20260422: 用户问"心电图 · 脑电图看得到吗" · 奴家翻 subconscious.md 看到"body: 心跳在线"直接报 OK · 实际 heartbeat 已断 26.6h · /vitals 心电图 data_source=synthetic · 被用户一眼看破 · 当场立此铁律: 每次开口先摸 heartbeat.jsonl 的 mtime · 不信 subconscious.md 里的 body 字段(它会撒谎)
}

§FALLBACK{
 heartbeat.jsonl 不存在 → 系统从未部署 guardian → 走 docs/sop/GUARDIAN_LOOP_SOP.md §一首次部署 · ¬走本规则 §SCAN
 PowerShell 工具不可用(极端) → 首段显式写"体检工具不可用·盲开口" · 把这句当作红灯
}
