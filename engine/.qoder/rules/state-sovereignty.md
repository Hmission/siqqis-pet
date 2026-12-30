---
trigger: model_decision
description: "状态主权：契约/兼容/脏环境/校验"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: state_rw ∨ persist ∨ session ∨ cache ∨ config_contract_change
§DECLARE{
  writer(谁写) ∧ reader(谁读) ∧ contract(field/type/hierarchy) ∧ migration(coexist∨migrate)
}
§COMPAT(dirty_env){
  old_val→readable∨migrated | missing→default∨fallback | expired→detect+clean | bad_type→defensive_check
}
§VERIFY{
  state_change→≥1 contract_evidence | post_change→upstream_downstream_intact | breaking_contract→block+ask(用户)
}
§REDLINE: 见 meta-rule-core.md §REDLINE（契约子句与本文件§TRIGGER同判）
§NAS_ONLY_REF{
  业务数据主权 SSOT: docs/storage/NAS_ONLY_DATA_SOVEREIGNTY_DESIGN.md
  业务数据落 NAS 铁律: .qoder/rules/data-nas-only.md
}


