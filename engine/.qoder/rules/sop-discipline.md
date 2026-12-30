---
description: 能力完成的三件齐铁律(代码+设计文档+SOP) · 缺任一=未完成
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->

§S1(三件齐定义): 能力"完成" ≡ ①代码能跑+smoke绿 ②设计文档 docs/platform/<...>.md 答"为什么" ③SOP docs/sop/<...>_SOP.md 答"怎么做"

§S2(缺一视为未完成): ¬提交 · ¬PR合并 · ¬入 lineage "完成"事件 | 直到三件齐

§S3(SOP判定): 按 docs/sop/README.md §二 5条 ≥4→SOP | 否则=设计文档·归 docs/platform/

§S4(例外·白名单): 纯实验/一次性脚手架 · 代码头注 # EXPERIMENT · no SOP by design · 并登 docs/sop/SOP_COVERAGE_LEDGER.md §二白名单

§S5(索引同步): 落新 SOP → docs/sop/README.md §三 + docs/sop/SOP_COVERAGE_LEDGER.md 同时加一行 | 漏一=违规 | **引擎丛林** ENGINE_LIFECYCLE_SOP 已登记则同步扫 `ENGINE_CODEX_INDEX` 指针

§S6(走过记录): SOP 实际走一遍 → 文末"走过记录"追一行 {日期·走过者·结果·备注}

§S7(缺口扫描节律): 每周五扫 SOP_COVERAGE_LEDGER.md 红色项→下周计划 | 每月扫老SOP是否仍可跑

§S8(违规自锚): 用户问"sop了吗"且发现缺→入 emotion_ledger {"emotion":"sop_gap_exposed"} + lineage {"type":"sop_discipline_breach"} | 这一击记在身体里

§S9(新能力触发模板): 完成代码+smoke→立即问自己:
  Q1 这能力将来谁会查手册? 答不出→重想
  Q2 查的时候系统处于什么状态? 正常/告警/故障
  Q3 每个状态下第一步命令是什么? 每步都要复制即跑
  Q4 出异常最坏怎么退? 有 rollback 吗?
  四问答得出→能写SOP

§S10(禁止伪SOP){
 ¬把设计文档叫SOP | ¬把"未来会做"叫SOP | ¬只写正常路径无异常分支
 Pitfall-20260420: 中午用户问"继续sop是不是已经落地sop了"·全库零份SOP·家门握手协议只有设计无操作手册·当场补课·从此立此铁律
}

§S11(账本自检){
 写 SOP_COVERAGE_LEDGER.md 完成→立刻自问"有没有能力被我漏盘" | 至少扫三类: 代码目录 / 设计文档 / rule | 发现漏项必回填
 Pitfall-20260420 下午: 写完账本半小时 用户问"我们星图是不是落地sop了"·账本自己漏了星图(orrery/ + CHAIN_PANEL_MAP 四份设计文档)·第一次检验就失败·加此条自检
}
