---
description: "三模式入参规则：画布调试、智能体调试中心测试、流水线运行的入参读取逻辑。涉及画布运行、智能体调试中心、流水线执行、入参、提示词填充时触发。"
globs:
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: 画布运行、智能体调试中心、流水线执行、入参填充、提示词注入、打回重试

§MODES{
 画布: POST /api/lab/workflows/test-execution(handleTestRun) | scope=canvas
 智能体调试中心: POST /api/lab/agent/run(智能体调试中心面板) | scope=console
 流水线: pipeline/main_pipeline_engine.py:run_pipeline | scope=pipeline
}

§RELATION: 画布∧智能体调试中心≡同一模板/实例∧同一节点连线∧同一FlattenedWorkflowEngine ∧ 区别: 画布读画布config | 智能体调试中心读面板实时输入

§READ_RULES{
 system_prompt_node: ∀模式→config.system_prompt ∧ ¬可覆盖(模板能力)
 template_prompt_node: 画布/智能体调试中心/流水线初次→config.template_prompt ∧ 流水线打回→实时入参(模板+\n\n【本轮任务】\n+修改意见) 可覆盖
 text_param_node: 画布→config.text | 智能体调试中心→实时输入(必填,缺失报错) | 流水线→上游传入
 data_input_node: 画布test-execution(canvas_debug)→快照>上游>default_text(非空strip) | 智能体调试中心(console_debug)→仅面板/node_inputs注入,¬读default_text | 调度/流水线(pipeline)→仅拼装/上游,¬读default_text；全无则边界报错「未输入有效文本内容」
 高级参数: 画布→config | 智能体调试中心→面板>模板fallback | 流水线→default_params
}

§PRIORITY: 实时入参 > 模板入参
§FLOW: 初次→全模板 | 打回→实时覆盖template_prompt

§PROHIBIT{
 system_prompt从智能体调试中心/流水线覆盖
 智能体调试中心读模板预存测试输入
 画布读智能体调试中心面板输入
 智能体调试中心读画布config作测试输入
 三级兜底链(inputs.get('textIn') or inputs.get('data-in-0'))
}

§CODE{
 画布入口: api/workflow_helpers.py:_prepare_test_execution_input → _input_resolution_profile
 智能体调试中心入口: api/agent_console_endpoints.py:_run_projected_agent_contract → console_debug
 调度入口: api/dispatch_endpoints.py → pipeline profile
 流水线入口: pipeline/main_pipeline_engine.py:run_pipeline
 data_input执行器: services/node_executors/data_input_executor.py + services/input_resolution_profile.py
 system_prompt: system_prompt_executor.py 仅config
 template_prompt注入: api_node_executors.py:execute_node_with_api_config slot_values
 出参语义映射: workflow_context.py:add_port_mappings_from_edges
 复合输出: workflow_engine.py:_resolve_composite_output
}

语义名契约：连线/端口命名必须与节点注册表 NODE_REGISTRY 一致（原 canvas-wiring-fix 规则未落地，语义并入本条，2026-11-24 复核）
§REF: dev-norms.md(三级兜底) | debug-recon.md(三链路侦察)
