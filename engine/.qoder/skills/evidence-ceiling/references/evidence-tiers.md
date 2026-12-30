<!-- D-FORMAT:v3 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->

# Evidence Tiers Reference

## Tier Definition

- E0: 几乎无可验证输入，只能输出 `plan_package`。
- E1: 有初步输入但引用不足，建议 `schematic`。
- E2: 契约较完整，可输出 `full` 候选并附验证计划。
- E3: 输入闭环且可复现，可输出 `full` 并走回归。

## Objective Signals

- 引用数量（文档/契约/数据）
- 输入字段覆盖度（required pins）
- 可复现度（是否有测试/样例）
- 约束明确度（边界与验收标准）
