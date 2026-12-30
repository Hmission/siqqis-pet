---
description: 引脚定义与 input_data 映射规范，供智能体调试中心运行、画布保存、新增 API 节点类型时读取
globs: ["api/agent_console_endpoints.py", "api/lab_workflow_endpoints.py", "api_gateway/config/service_type_templates.py", "services/api_node_executors.py", "human_review/web_ui/static/js/lab_agent_console.js"]
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->
<!-- RULE_VERSION:1.0.0 -->
# 引脚定义与 input_data 映射

**来源**：`docs/workflow_studio/PIN_DEFINITION_AND_INPUT_DATA_MAPPING_SPEC.md`

---

§CORE{
 Schema驱动 ∧ 单一数据源 ∧ 可扩展
}
§SCHEMA_DRIVEN{
 引脚布局 ∧ paramKey ∧ data-in-* 映射 ∈ service_type_templates
 ⛔ run_agent ∨ 智能体调试中心 按节点类型硬编码 if/elif
}
§SINGLE_SOURCE{
 PinDefinition.id(data-in-0) ∧ param_key(prompt) ≡ 表单↔input_data 桥梁
 新增节点类型 → 仅 templates 定义 ∧ ¬改 run_agent
}
§EXTENSIBLE{
 Video|TTS|Music 新类型 → service_type_templates.py 补充定义
}

---

§FIELDS{
 id: 引脚ID(data-in-0) → input_data[id] ∧ request_template 槽位索引
 param_key: default_params/表单 field key → collectParams∧fillFormFromTemplate∧put_agent_config
 placement: input|advanced → 入参栏|高级参数栏
}

---

§EVIDENCE_PROFILE{
  每个 service template 可声明 evidence_profile
  evidence_profile.required_pins: 形成最小证据集
  evidence_profile.optional_pins: 提升 evidence_tier 的增强证据
  evidence_profile.delivery_modes:
    full -> 需要的 pins
    schematic -> 需要的 pins
    plan_package -> 需要的 pins
  运行时由 evidence_gate 判定 tier ∧ allowed_modes
}

---

§INPUT_DATA_RULES{
 ⛔ if is_image: data-in-0=prompt; elif is_llm: ... 按类型分支
 必须: ∀ pin ∈ get_input_pins(service_type):
   input_data[pin.id] = body.input.get(pin.paramKey) ?? body.input.get(pin.id) ?? pin.defaultValue
 保留: input_data["prompt"], input_data["run_mode"] 等直连 key
}

---

§NEW_SERVICE_CHECKLIST{
 1. service_type_templates.py 添加 XXX_TEMPLATE ∧ input_pins(id,param_key,placement)
 2. request_template 占位符名 ≡ param_key ∨ slot id
 3. doc_governance_sync → ¬改 run_agent ∧ ¬改智能体调试中心表单逻辑
}

---

> 原 PIN_DEFINITION 输入数据映射 spec 与其调试中心规划文档均未落地；本规则为其规则化真源（2026-11-24 复核全仓无此文档）。
