---
description: "Debug修复决策与标准(自治理)：根因已定位后，选择修复方式、执行修复、验证。由debug-recon.md导航进入，不独立触发。"
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: 由debug-recon.md自治理导航进入, 不独立触发
§PREMISE: 根因已定位 ∧ 用户已确认修复方案

§DECISION_TREE{
 架构/设计缺陷→修改架构,正确层修复
 实现错误→出错处修改
 数据格式不匹配→源头统一格式 ∧ 禁止消费者兜底 ∧ 上游类型多→统一入参/出参节点
 边界未处理→最靠近数据源处加一次判断 ∧ ¬下游多处重复
}

§PRE_FIX_CHECK{
 根因已明确 ∧ 修复点唯一(一处改) ∧ 最佳实践 ∧ ¬引入新问题(查关联链路) ∧ 逻辑更清晰
}

§PATCH_VS_BEST{
 数据格式不对: ¬每消费者if-else→源头统一格式
 上游类型多: ¬每下游各自适配→统一入参/出参节点
 一个错未修源头: ¬后续每节点补丁→源头修一处
 子工作流输出取错: ¬get_node_input启发猜测→引擎退出时显式解析到顶层
 按钮不响应: ¬setTimeout延迟→找事件绑定/状态更新根因
 API返回空: ¬前端fallback→追后端为什么返回空
}

§TEMP_ONLY{
 紧急线上: 先止血, 24h内规划根因修复
 跨模块大重构: 兼容层过渡, 规划后续
 必须: # TODO(临时方案): 根因XXX,待YYY重构后移除
}

§LOOP_CONTROL{
 3轮→暂停,列已尝试,重新侦察,报用户
 5轮→标记"需根本重审",考虑架构问题
 每轮短记忆: debug第N轮
}

§LOG_REQ{
 关键数据: type/len/前80字符 | 关键判断: 分支/原因 | 错误: 完整+上下文
 用logger.warning|info ∧ ¬debug(生产看不到)
}

§POST_FIX(强制){
 验证三链路 ∧ 清理临时代码 ∧ 检查日志
 画布bug→canvas_health_check.py | 影响→knowledge_graph_query.py --impact <文件>
 画布前端→npx vite build ∧ audit_manifests.py
 用户版小结: 根因→改了哪→怎么验证
}

§CANVAS_FIX(2026-02){
 新代码→src/ TSX/TS ∧ 禁止遗留lab_workflow_studio_*.js
 先读manifest | 禁止window.*/React.createElement/any(bridge.ts除外)
 新文件: manifest+test ∧ ≤400行
}

§NAV: 修复完成→专工STEP3.5写日志+STEP4 return
§REF: debug-recon.md | code-hygiene.md | dev-norms.md
