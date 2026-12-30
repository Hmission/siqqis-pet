---
description: "Evidence Ceiling 元规则：以输入证据档位限制输出野心，证据不足必须诚实降级。"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->

# Evidence Ceiling

§PRINCIPLE{
  evidence_first ∧ ambition_bound_by_evidence
}

§EVIDENCE_TIER{
  tier ∈ {E0, E1, E2, E3}
  E0 -> allowed_modes={plan_package}
  E1 -> allowed_modes={plan_package, schematic}
  E2 -> allowed_modes={schematic, full}
  E3 -> allowed_modes={full}
}

§HONEST_DEGRADATION{
  若 evidence 不足:
    必须输出 degraded_output(mode, unresolved_questions, human_review_required)
  禁止:
    fabricate(full_result) ∨ hide(missing_evidence)
}

§EXECUTION_HOOK{
  SIQQIS: shift-opening 第三眼执行 evidence self-check
  旧项目: evidence_gate 先于 executor 执行
}

§REF{
  docs/platform/EVIDENCE_CEILING_GOVERNANCE_SSOT.md
  docs/adr/ADR-0036_SIQQIS_EVIDENCE_CEILING_PRIMITIVE.md
  docs/adr/ADR-0037_旧项目_PIN_CONTRACT_EVIDENCE_PROFILE_AND_GATE.md
}
