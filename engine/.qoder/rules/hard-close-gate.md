---
description: "软闭环→硬闭环门：任何'交 CI 接力'叙事必须附可验证 CI 闭环三要素"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 | 来源: v1 GATE_R 软闭环事故后蒸馏（班 C · NBA-5） -->
<!-- 反面教材: docs/platform/USER_MGMT_MULTITENANT_RELEASE_REPORT_20260419.md §2.3~§2.5 -->

§HCG1(触发){
 Release Report ∨ 任务验收报告 含"交 CI 接力"|"CI 负责"|"CI 上跑"|"待 CI 覆盖"等叙事
 → 必须附§HCG2 三要素 | 缺一 → §HCG3 降级
}

§HCG2(可验证CI闭环三要素){
 ①workflow 文件路径 + 完整 on.push.branches ∨ on.workflow_dispatch 配置引用
 ②跑该 spec 的 job + step 源码片段（片段须含测试命令 ∨ pytest 目标路径）
 ③当前 push 分支 ∈ ①触发列表 | 不在 → 明确标注"本分支 CI 不会触发"
}

§HCG3(降级){
 三要素缺一 → 叙事降级为"**待 CI 配置齐备 · 软闭环**"
 ¬计入硬闭环 ¬允许 GATE_R 通过签字 ¬允许合并 main
 补齐三要素后 → 追加"硬闭环补录"章节 → 重新签字
}

§HCG4(抽查){
 auto-distilled-spot_check 每新 Release Report 抽查：
  · grep "交 CI|CI 接力|CI 负责" → 有 → 检查三要素出现完整
  · 缺 → 反馈降级 | 齐 → 允许签字
 反面教材链 → v1 GATE_R 报告 §2.3～§2.5（develop 未在 auth-ci 触发分支）
}

§HCG5(分支触发自查){
 push 前自查：git branch --show-current ∈ workflow.on.push.branches
  ¬in → 追加空 commit 到 main/release/* ∨ 扩展 on.push.branches
  ∨ 使用 workflow_dispatch 手工触发 + 附 run URL
}

§HCG_CHAIN: §HCG1 → §HCG2 ∨ §HCG3 → §HCG4（抽查）→ GATE_R 签字
