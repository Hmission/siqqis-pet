---
name: evidence-ceiling
description: "Evidence Ceiling 工作流：根（证据不足·evidence t）"
disable-model-invocation: true
version: "1.0.0"
---

<!-- D-FORMAT:v3 -->

# Evidence Ceiling Skill

trigger:「证据不足」「evidence tier」「诚实降级」「plan_package」「degraded_output」
purpose:在 SIQQIS 与 旧项目 层统一执行“证据 -> 模式 -> 交付”的约束流程。

## 五步工作流

1. 识别输入证据：抽取 required/optional 引脚与上下文引用。
2. 评估档位：判定 E0/E1/E2/E3，并给出客观理由。
3. 映射交付：计算 allowed_modes + recommended_mode。
4. 生成输出：按 `full|schematic|plan_package` 协议返回。
5. 审计沉淀：记录 unresolved_questions 与 human_review_required。

## 输出协议

```json
{
  "mode": "full|schematic|plan_package",
  "body": "string",
  "unresolved_questions": [],
  "human_review_required": true,
  "evidence_tier": "E0|E1|E2|E3"
}
```

## References

- `docs/platform/EVIDENCE_CEILING_GOVERNANCE_SSOT.md`
- `docs/domain_acceptance/DISPATCH_ACCEPTANCE_9.md`
- `docs/domain_acceptance/MEIYU_ACCEPTANCE_9.md`
- `docs/domain_acceptance/EDITING_BOARD_ACCEPTANCE_9.md`
- `.qoder/skills/evidence-ceiling/references/evidence-tiers.md`
- `.qoder/skills/evidence-ceiling/references/degradation-protocol.md`
