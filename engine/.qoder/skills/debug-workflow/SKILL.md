---
name: debug-workflow
description: "Debug工作流 — 排查工作流/画布问题（排查工作流·画布bug）"
disable-model-invocation: true
version: "1.0.0"
---

<!-- D-FORMAT:v3 | 鏈枃妗ｅ凡涓篋鏍煎紡銆傛湭鏍囪鏂囨。搴旀寜governance_policy.json#doc_format鍘嬬缉鍚庢爣璁?-->

# Debug工作流 — 排查工作流/画布问题

trigger:「排查工作流」「画布bug」「节点不显示」「连线问题」「debug workflow」「画布排查」
purpose:封装画布/工作流bug标准排查流程,避免6轮循环。

## 前置
必读`ide/rules/debug-recon.mdc`(debug唯一入口规则)

## 排查流程

### 第0步:侦察(用project_search+诊断工具,×直接读索引)
1. 查链路:`project_search.py --chain <链路ID>`→确定bug涉及哪条链路
2. 查代码块:`project_search.py --block <文件名> [关键词]`→精确定位函数
3. 查代码:`project_search.py --code <关键词>`→定位相关函数/模块
4. 查坑记录:`project_search.py --pitfall <领域>`→已知同类问题
5. 查热区:`project_search.py --hotspot <领域>`→优先看高风险文件
6. 查调用链:`project_search.py --caller <函数名>` / `--callee <函数名>`→快速列所有调用点
7. 查扩散:`project_search.py --impact-code <函数名>`→先看 1~2 hop 影响范围
8. 执行追踪:`execution_trace_inspector.py --latest`→失败节点/耗时/数据断裂
9. 画布健康:`canvas_health_check.py`→孤立节点/断线/循环/语义名缺失
10. 节点步进:`node_step_debugger.py <exec_id> --data-flow`→数据流还原
11. Grep补盲:仅在动态调用/字符串常量/索引未覆盖时使用

### 第1步:三链路分析
- **功能链路**:触发→完成经过哪些步骤
- **数据链路**:输入→输出经过哪些变换
- **关联链路**:先用`project_search.py --impact-code <函数名>`看扩散,再确认涉及函数/模块还被谁依赖

### 第2步:定位根因
能一句话说清"因为X导致Y"=定位成功。×"可能X也可能Y"

### 第3步:全局修复
发现重复逻辑→先用`--impact-code`/`--caller`缩范围,再全局搜同类代码一次全改。×只改报错一处

### 第4步:验证
- `check_node_fullstack.py`→一致性
- `check_code_norms.py`→代码规范
- `canvas_health_check.py`→画布健康
- `execution_trace_inspector.py --latest`→执行追踪
- `knowledge_graph_query.py --impact <改动文件>`→影响分析
- `build_all_indexes.py`→刷新索引

### 第5步:沉淀
短记忆记录根因+修复。新类型坑→追加`data/agent_memory/pitfalls.json`

## 循环控制
- **3轮告警**:同bug修3次没好→暂停全面侦察
- **5轮升级**:考虑架构问题而非实现bug

## 常见bug速查

|模式|症状|根因|速查|
|---|---|---|---|
|过滤器遗漏|节点保存/加载后消失|nodeCategory不在过滤器|搜`isMainCanvasNode`+`SUB_CANVAS_ONLY_CATEGORIES`|
|引脚类型错|无法连线|executionIn.type不是'input'|检查引脚data的type字段|
|nodeCategory不匹配|节点在错误画布层级|createControlNode没传categoryOverride|搜该节点创建逻辑|
|菜单不显示|右键菜单看不到|getMenuConfigForLevel没加|搜`getMenuConfigForLevel`|
|引脚不渲染|节点没引脚|React组件读错data字段|检查data.executionIn(×data.executionInputs)|
|语义名不通|执行时inputs拿不到数据|NODE_PORT_SEMANTIC_NAMES缺映射|搜`NODE_PORT_SEMANTIC_NAMES`|
