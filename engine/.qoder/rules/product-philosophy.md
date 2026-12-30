---
description: "产品哲学：零学习·渐进露出·直觉最顺 (UI 改动前自检起点)"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: ui_change ∨ new_modal ∨ new_flow ∨ copy_edit(user_facing) ∨ new_button
§SSOT: docs/platform/PRODUCT_PHILOSOPHY.md
§PILLARS{zero_learning ∧ progressive_disclosure ∧ intuition_first}
§ANTI_PATTERN⚠ {tech_confession(stub/backend/config/artifact/adapter/dispatch) | meta_label(内部角色名直出) | burst_reveal(一次铺≥3反馈) | engineer_pk(_id/uid直出)}
§SELF_CHECK_12Q → docs/platform/PRODUCT_PHILOSOPHY.md#三、落地自检表（12 问）
§QUANTIFIED: meiyu|儿童UI → 首屏可见≤5 ∧ 主CTA=1 ∧ 黑名单命中=0 ∧ button文字≤8中文字
§CHAIN: UI_PR → 12Q_checked ∧ no_anti_pattern ∧ regression_green → merge
