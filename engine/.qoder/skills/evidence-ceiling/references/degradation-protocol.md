<!-- D-FORMAT:v3 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->

# Degradation Protocol Reference

## Contract

当证据不足时，必须返回降级协议对象，而不是伪造 full 结果。

```json
{
  "mode": "plan_package|schematic",
  "body": "当前可交付内容",
  "unresolved_questions": ["缺失证据问题"],
  "human_review_required": true,
  "evidence_tier": "E0|E1"
}
```

## Required Behavior

1. 明确说明缺失证据，不使用模糊措辞。
2. 给出下一步补证路径。
3. 标记 human review 接管条件。
4. 禁止把降级输出包装成 full 完成态。
