---
trigger: model_decision
description: "三道门：start/exec/closure检查"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.1.0 -->
<!-- D-FORMAT:v3 -->
§GATE_A(start){
  goal:unique∧repeatable | success_criteria:≥1∧quantifiable | boundary:declared
  | fail_budget:set(attempts/time/stop_loss)
  | ambiguity:≤0.2→proceed | >0.2→clarify_before_exec
  | diff:plan_diff_visible→confirm_before_write
}
§GATE_B(exec){
  action→evidence | change⊆root_cause_scope(ScopeLock) | risk(high)→rollback_trigger | state_change→dirty_env_covered
}
§GATE_C(closure){
  correctness:pass ∧ regression:pass ∧ complexity:¬exploded ∧ decision+evidence:logged
}
§CHAIN: A→VISUAL_GATE→B→STEP3.6@opus-spot-check→C→return | ¬pass→¬return

§VISUAL_GATE{
  goal:plan_diff_visible | before_write:show_diff_summary
  | confirm:await_king_confirmation_before_file_modification
  | diff_template:"files_changed:N | insertions:+M | deletions:-K | key_structure:<3_line_summary>"
}
