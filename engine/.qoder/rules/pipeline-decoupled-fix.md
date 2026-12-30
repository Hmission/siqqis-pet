---
description: "流水线低耦合修复原则：debug排查定位根因后，按职责边界修复，不跨层补丁。涉及「数据流断裂」「引脚数据」「节点输出」「端口映射」「流水线修复」时触发。由debug-recon导航进入。"
globs:
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§CORE: 谁的问题谁修 ∧ ¬跨层打补丁 ∧ 输出端保证格式正确 ∧ 输入端只按引脚规范解析

§DUTY{
 数据未按引脚规范传出→修发送端(输出解析/端口映射/复合节点出参) ∧ ¬接收端加兼容
 数据已规范传出∧接收解析失败→修接收端(输入解析/executor) ∧ ¬改上游输出
}
§DIAG: 查日志[get_node_input]端口映射 → transformed type∧value是否符合目标引脚

§BOUNDARY{
 节点执行器: 输出正确data-out-N ∧ ¬猜测下游解析
 复合出参(_resolve_composite_output): 提取语义通道 ∧ ¬索引端口映射
 索引映射(fill_data_output_index_keys): 语义→data-out-N ∧ ¬解析内容
 端口映射(context_port_mapping): 按边取值传目标 ∧ ¬格式转换
 接收执行器: 按引脚类型解析 ∧ ¬兼容上游包装
}

§SYMMETRY: workflow_flatten_execution.py ↔ workflow_flatten_fanout.py 必须对齐
§SYMMETRY_ITEMS{
 复合is_exit: _resolve_composite_output + fill_data_output_index_keys
 FanOut Gather: fill_data_output_index_keys
 数据输入语义: apply_data_inputs_semantic_mapping
}
§RULE: 新增执行路径→检查对称路径同步

§SELF_CHECK{
 方案唯一: 根因修复≡1方案 | 两方案→未找到真根因
 定责清晰: 明确"X层职责 Y层不管"
 ¬增耦合: A节点¬知B内部实现
 用已有: 快照/任务持久化/运行日志 ∧ ¬从头猜
}

§CASE_P9_FanOut{
 现象: node-12收到dict非string→"无任务ID输入"
 错误: node-12 _extract_task_ids加data-out-0兼容 → ⛔跨层补丁
 正确: FanOut is_exit漏调fill_data_output_index_keys→补上 → ✅发送端修复
 原则: agent输出端口未正确映射→修发送端 ∧ node-12无需改
}
